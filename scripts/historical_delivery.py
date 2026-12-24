"""Build, verify and atomically promote the Chinese historical-statistics extension."""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from audit_results import audit_results, verify_source_receipts
from backfill import CHECK_COLUMNS, COVERAGE_COLUMNS, METRIC_COLUMNS, write_csv
from chinese_mapping import UEFA_ZH, baseline_data, build_localized, collect_name_evidence, sina_sample
from delivery_layout import AUDIT, active_batch, batch_revision, complete_batch, copy_batch, publish
from final_review import prepare_baseline
from historical_controls import (COMPARISON_FIELDS, GREEN, WY_KEY, compare_fpl_backups, compare_wyscout,
                                 comparison_totals, metric_dictionary, note_early_alternatives)
from historical_sources import OPEN_DOC, OPTA, PL_SCOPE
from historical_stats import BURNLEY, FAB, FOOTY_PENALTIES, MADDISON, METRICS, name_key
from localized_tables import LEGACY_NAMES, NAME_TABLES, columns_for, embedded_name_records, inline_names
from metrics import CHINESE
from query import ask
from sources import (CACHE, ROOT, ITALIAN_ATTACHMENTS, ITALIAN_REVIEW, ITALIAN_ROSTER, SPANISH_ATTACHMENTS, SPANISH_BROAD_ARCHIVE, SPANISH_INTAKE_EVIDENCE,
                     SPANISH_INTAKE_REVIEW, SPANISH_INTAKE_SCOPE, SPANISH_ROSTER, csv_rows, digest as checksum, now)
from verify_delivery import acceptance, verify

GOAL_FILES = {"team": "球队统计榜.csv", "player": "球员统计榜.csv"}
FIXED_BASE = ("逐场赛果复核汇总.csv", "同分名次复核.csv")


def rows_by_key(rows, columns):
    index = {tuple(row[column] for column in columns): row for row in rows}
    if len(index) != len(rows):
        raise ValueError(f"duplicate keys: {columns}")
    return index


def save_rows(folder, name, rows):
    if not rows:
        raise ValueError(f"empty evidence output: {name}")
    write_csv(folder / name, list(rows[0]), rows)


def original_rows(path, field_names):
    return [{key: row[key] for key in field_names} for row in csv_rows(path)]


def verify_embedded_names(folder, expected, residual):
    keys = ("league", "season", "subject", "entity_id")
    recovered = embedded_name_records(folder, residual)
    assert rows_by_key(recovered, keys) == rows_by_key(expected, keys), "Name evidence lost when embedding"
    clubs = {(r["league"], r["season"], r["team_id"]): r for r in csv_rows(folder / "球队积分榜.csv")}
    for filename in ("球队统计榜.csv", "待复核球队统计榜.csv"):
        for row in csv_rows(folder / filename):
            club = clubs[row["league"], row["season"], row["entity_id"]]
            assert all(row[field] == club[field] for field in ("league_name_zh", *columns_for("team").values())), row


def seal_delivery(stage, manifest):
    manifest["outputs"] = {path.name: checksum(path) for path in sorted(stage.iterdir()) if path.name != "批次清单.json"}
    (stage / "批次清单.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def organize_current():
    current = active_batch()
    revision = batch_revision(current)
    manifest, _ = verify(current)
    if current == ROOT / AUDIT and not (ROOT / AUDIT).is_symlink() and not (ROOT / "当前交付").is_symlink():
        print(f"Already organized: {manifest['batch']}")
        return
    stage = Path(tempfile.mkdtemp(prefix=".正在整理-", dir=ROOT))
    try:
        copy_batch(current, stage)
        verify(stage)
        verify_source_receipts(stage)
        audit_results(stage)
        assert all(row["result"] == "通过" for row in test_questions(stage))
        acceptance(stage, manifest)
        publish(stage, revision)
        print(f"Split teacher attachments and audit materials: {manifest['batch']}")
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def merge_current_names():
    current = active_batch()
    revision = batch_revision(current)
    previous, _ = verify(current)
    mapping = current / LEGACY_NAMES
    if not mapping.is_file():
        if "name_lookup" not in previous:
            raise ValueError("Current delivery has no verified names to embed")
        print(f"Names already embedded in {current}")
        return
    names = csv_rows(mapping)
    stamp = "zh-history-inline-" + now().strftime("%Y%m%dT%H%M%S%f")
    stage = Path(tempfile.mkdtemp(prefix=".name-merge-", dir=ROOT))
    try:
        copy_batch(current, stage)
        (stage / LEGACY_NAMES).unlink()
        residual = inline_names(stage, names)
        manifest = {**previous, "batch":stamp, "preceding_batch":previous["batch"], "updated_at":now().isoformat(),
                    "name_lookup":residual}
        seal_delivery(stage, manifest)
        reports = test_questions(stage)
        assert reports and all(r["result"] == "通过" for r in reports), [r for r in reports if r["result"] != "通过"]
        save_rows(stage, "中文问句验收.csv", reports)
        save_rows(stage, "问答验收.csv", acceptance(stage, manifest))
        report_file = stage / "验收报告.md"
        text = report_file.read_text(encoding="utf-8").replace(previous["batch"], stamp, 1)
        text = text.replace("[中文实体映射](中文实体映射.csv) · ",
                            "[含中文名的球队积分榜](球队积分榜.csv) · [含中文名的球队统计榜](球队统计榜.csv) · ")
        text = text.replace("## 交付范围\n", "## 交付范围\n\n球队中文名和别名随积分榜、统计榜逐行交付，分别见 `team_name_zh` 和 `team_aliases`。\n", 1)
        report_file.write_text(text, encoding="utf-8")
        for filename in NAME_TABLES:
            before = csv_rows(current / filename)
            assert before == original_rows(stage / filename, list(before[0])), filename
        verify_embedded_names(stage, names, residual)
        seal_delivery(stage, manifest)
        verify(stage)
        verify_source_receipts(stage)
        audit_results(stage)
        publish(stage, revision)
        print(f"Embedded names in {stamp}. Passed {len(reports)} Chinese cases.")
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def record_cross_checks(localized, sources, history):
    indexed = {}
    for r in localized.records:
        indexed.setdefault(r["entity_id"], r)
    result = []
    for eid, entry in sorted(sources.items()):
        if entry.get("stratum") == "中文名补查":
            continue
        r = indexed.get(eid)
        if not r:
            continue
        baseline = history.players[eid]
        same = bool(baseline["birth"] and baseline["birth"] == entry.get("birth") and
                    name_key(baseline["name"]) == name_key(entry.get("raw", "")))
        candidates = [r["chinese_name"], *r["aliases"].split("|")]
        match = same and bool(entry.get("name")) and entry["name"] in candidates
        state = "中文及身份匹配" if match else "身份匹配，译名差异" if same and r["chinese_name"] else "待核或缺对照"
        result.append(dict(entity_id=eid, subject="player", original_name=r["original_name"], chinese_name=r["chinese_name"],
                           reference_name=entry.get("name", ""), cohort=entry.get("stratum", "样本下载未成"),
                           identity_checked=str(same), result=state, evidence=entry["url"]))
    team_anchors = {
        "Manchester City":"曼城", "Manchester United":"曼联", "Tottenham Hotspur":"托特纳姆热刺",
        "Bayern München":"拜仁慕尼黑", "PSG":"巴黎圣日耳曼", "Internazionale":"国际米兰", "Milan":"AC米兰",
        "Barcelona":"巴塞罗那", "Real Madrid":"皇家马德里", "Liverpool":"利物浦", "Arsenal":"阿森纳",
        "Swansea City":"斯旺西城", "Bournemouth":"伯恩茅斯", "Leicester City":"莱斯特城", "Roma":"罗马",
    }
    for r in sorted(indexed.values(), key=lambda x: x["entity_id"]):
        if r["subject"] != "team" or r["original_name"] not in team_anchors:
            continue
        label = team_anchors[r["original_name"]]
        candidates = [r["chinese_name"], *r["aliases"].split("|")]
        result.append(dict(entity_id=r["entity_id"], subject="team", original_name=r["original_name"], chinese_name=r["chinese_name"],
                           reference_name=label, cohort="欧足联官方中文报告", identity_checked="True",
                           result="中文及身份匹配" if label in candidates else "身份匹配，译名差异", evidence=UEFA_ZH))
    return result


def shared_aliases(rows):
    groups = defaultdict(set)
    for r in rows:
        alias = unicodedata.normalize("NFKC", r["alias"]).strip().casefold()
        groups[r["league"], r["season"], r["subject"], alias].add(r["project_entity_id"])
    return [dict(league=l, season=s, subject=subject, alias=alias, candidates="|".join(sorted(ids)),
                 resolution="结合当季球队或全名定位，多个候选时提示歧义")
            for (l, s, subject, alias), ids in sorted(groups.items()) if len(ids) > 1]


def register_reference_snapshots(sources):
    bindings = {"pl-coverage":PL_SCOPE,"opta-definitions":OPTA,"openplay-dictionary":OPEN_DOC,
                "pl-fabianski":FAB,"pl-burnley":BURNLEY,"pl-maddison":MADDISON,
                "pl-penalties":FOOTY_PENALTIES,"wyscout-key-pass":WY_KEY,"squawka-green":GREEN}
    for key, url in bindings.items():
        path = f"扩展/references/{key}.html"
        if (CACHE / path).is_file():
            sources.fetch(path, url)


def test_questions(folder):
    folder = complete_batch(folder)
    teams = {(r["league"], r["season"], r["team"]): r for r in csv_rows(folder / "球队积分榜.csv")}
    quality = {(r["league"], r["season"], r["metric"]): r["status"] for r in csv_rows(folder / "覆盖矩阵.csv")}
    answers = []

    def test(question, status, ids=(), values=(), review=False, case="真实赛季", candidates=(), resolved=""):
        got = ask(folder, question, review)
        rows = got.get("rows", [])
        actual = tuple(r.get("entity_id", r.get("team_id")) for r in rows)
        actual_values = tuple(r.get("value", r.get("points")) for r in rows)
        passed = got["status"] == status and actual == tuple(ids) and actual_values == tuple(map(str, values))
        found_candidates = sorted(item["id"] for item in got.get("candidates", []))
        if candidates:
            passed = passed and found_candidates == sorted(candidates)
        if resolved:
            passed = passed and got.get("resolved_entity_id") == resolved
        answers.append(dict(question=question, mode="复核" if review else "默认", case=case, expected=status,
                            actual=got["status"], expected_ids="|".join(ids), actual_ids="|".join(actual),
                            values="|".join(actual_values), candidates="|".join(found_candidates),
                            result="通过" if passed else "失败", debug="" if passed else json.dumps(got, ensure_ascii=False)))

    def table(question, league, season, team):
        record = teams[league, season, team]
        test(question, "ok", [record["team_id"]], [record["points"]])

    for question in ("英超2018/19曼城积分", "英超2018/2019曼彻斯特城积分", "英超18-19 Manchester City积分"):
        table(question, "EPL", "2018/2019", "Manchester City")
    table("英超2018/19曼联积分", "EPL", "2018/2019", "Manchester United")
    table("英超2018/19托特纳姆热刺积分", "EPL", "2018/2019", "Tottenham Hotspur")
    table("英超1992/93谢菲联积分", "EPL", "1992/1993", "Sheffield United")
    table("英超1992/93谢周三积分", "EPL", "1992/1993", "Sheffield Wednesday")
    table("英超1992/93温布尔登积分", "EPL", "1992/1993", "Wimbledon")
    test("英超1992/93AFC温布尔登积分", "entity_missing")
    test("英超1992/93米尔顿凯恩斯积分", "entity_missing")
    table("西甲2017/18巴萨积分", "ESP", "2017/2018", "Barcelona")
    table("意甲2017/18国米积分", "ITA", "2017/2018", "Internazionale")
    table("德甲2017/18拜仁积分", "GER", "2017/2018", "Bayern München")
    table("德甲2017/18汉诺威积分", "GER", "2017/2018", "Hannover 96")
    table("法甲2017/18巴黎圣日耳曼积分", "FRA", "2017/2018", "PSG")
    table("西甲2017/18西班牙人积分", "ESP", "2017/2018", "Espanyol")
    table("意甲2017/18热那亚积分", "ITA", "2017/2018", "Genoa")
    table("德甲2017/18美因茨积分", "GER", "2017/2018", "Mainz 05")
    table("意甲2017/18萨索洛积分", "ITA", "2017/2018", "Sassuolo")
    table("意甲2017/18斯帕尔积分", "ITA", "2017/2018", "SPAL")
    test("英超2018/19西汉姆联门将法比安斯基扑救多少次", "ok", ["opta:37096"], [148])
    test("英超2018/19门将扑救前2", "ok", ["opta:37096", "opta:88734"], [148, 141])
    test("英超2018/19球员萨拉赫射正多少次", "review_only", ["opta:118748"], [64], True)
    key_passes_approved = quality["EPL", "2018/2019", "player_key_passes"] == "已通过"
    test("英超2018/19球员麦迪逊关键传球多少次", "ok" if key_passes_approved else "review_only", ["opta:172780"], [93], True)
    west_ham = teams["EPL", "2018/2019", "West Ham United"]["team_id"]
    test("英超2018/19西汉姆联球队扑救多少次", "ok", [west_ham], [148])
    test("英超1992/93球队扑救榜", "unverified")
    test("英超2018/19球员陌生姓名射正多少次", "needs_clarification")
    test("英超2018/19陌生球队积分", "needs_clarification")
    if key_passes_approved:
        test("英超2018/19球员关键传球榜", "ok", ["opta:172780"], [93])
    else:
        test("英超2018/19球员关键传球榜", "unverified")
    if quality["EPL", "2017/2018", "team_saves"] == "已通过":
        stoke = teams["EPL", "2017/2018", "Stoke City"]["team_id"]
        test("英超2017/18球队扑救榜第一", "ok", [stoke], [152], True)
    else:
        test("英超2017/18球队扑救榜第一", "unverified", review=True)
    test("英超2018/19第3轮积分榜", "unsupported_scope")
    test("英超2019/20积分榜第一", "out_of_coverage")
    test("英超2018/19曼城和曼联积分", "ambiguous_entity")
    test("英超2018/19席尔瓦射正多少次", "ambiguous_entity", review=True,
         candidates=("opta:209925", "wikidata:Q15521306", "wikidata:Q161069", "wikidata:Q2724855"))
    test("英超2018/19曼城球员席尔瓦射正多少次", "ambiguous_entity", review=True,
         candidates=("wikidata:Q15521306", "wikidata:Q161069"))
    test("英超2018/19西汉姆联球员席尔瓦射正多少次", "entity_missing", review=True, resolved="opta:209925")
    test("英超2018/19曼城球员大卫·席尔瓦射正多少次", "review_only", ["opta:20664"], [20], True)
    test("英超2018/19阿森纳门将法比安斯基扑救多少次", "entity_missing")
    assists_approved = quality["EPL", "2018/2019", "player_assists"] == "已通过"
    assist_file = "球员统计榜.csv" if assists_approved else "待复核球员统计榜.csv"
    player_rows = [r for r in csv_rows(folder / assist_file)
                   if r["entity"] == "Nathaniel Clyne" and r["metric"] == "player_assists" and r["season"] == "2018/2019"]
    if len(player_rows) != 1 or len(player_rows[0]["team_ids"].split(";")) != 2:
        raise ValueError("missing seasonal transfer test evidence")
    row = player_rows[0]
    test("英超2018/19伯恩茅斯球员克莱恩助攻多少次", "ok" if assists_approved else "review_only", [row["entity_id"]], [row["value"]], True)
    test("英超2018/19利物浦球员克莱恩助攻多少次", "ok" if assists_approved else "review_only", [row["entity_id"]], [row["value"]], True)
    ranked = [r for r in csv_rows(folder / "球队统计榜.csv") if (r["league"],r["season"],r["metric"]) == ("EPL","2018/2019","team_goals") and int(r["rank"]) <= 9]
    assert len(ranked) == 10 and {x["entity"] for x in ranked[-2:]} == {"West Ham United", "Watford"}
    test("英超2018/19球队进球榜前9名", "ok", [r["entity_id"] for r in ranked], [r["value"] for r in ranked])
    if quality["EPL", "2018/2019", "team_successful_interceptions"] == "存在冲突":
        test("英超2018/19西汉姆联拦截多少次", "unverified", review=True)
    else:
        test("英超2018/19西汉姆联拦截多少次", "review_only", [west_ham], [456], True)
    test("英超2018/19球队解围前五名", "unverified", review=True)
    test("西甲2017/18梅西射正多少次", "review_only", ["openplay:11119"], [95], True)
    test("西甲2017/18C罗射正多少次", "review_only", ["openplay:5583"], [76], True)
    test("德甲2017/18莱万多夫斯基射正多少次", "review_only", ["openplay:29400"], [54], True)
    test("法甲2017/18马赛球员帕耶特关键传球多少次", "review_only", ["openplay:14058"], [108], True)
    return answers


def report(folder, manifest, scope, localized, external, queries, originals, history):
    states = Counter(r["status"] for r in scope)
    entities = defaultdict(set)
    confirmed = defaultdict(set)
    for r in localized.records:
        entities[r["subject"]].add(r["entity_id"])
        if r["status"] == "已确认":
            confirmed[r["subject"]].add(r["entity_id"])
    checked = [r for r in external if r["identity_checked"] == "True" and r["chinese_name"] and r["reference_name"]]
    good = [r for r in checked if r["result"] == "中文及身份匹配"]
    matches = sum(int(r["fixtures_compared"]) for r in originals)
    fpl = []
    for (league, season, metric), counts in sorted(comparison_totals(history).items()):
        compared = counts["historical_fpl_saves_checked"]
        if compared:
            fpl.append(f"{season} {compared - counts['historical_fpl_saves_matched']}/{compared} 人")
    readme = ["# 咪咕体育历史榜单补充验收", "", f"批次 **{manifest['batch']}**。基础批次 **{manifest['base_batch']}**。", "",
              "## 交付范围", "",
              "球队中文名和别名随积分榜、统计榜逐行交付，分别见 `team_name_zh` 和 `team_aliases`。", "",
              "本次复核修正了两张球队表的 5 个中文显示名，采用西班牙人、热那亚、美因茨、萨索洛、斯帕尔。",
              f"基础榜单覆盖 31 个联赛赛季、62 张榜单。比分基准共 {matches:,} 场，球队积分和球队进球记录各 624 条，逐条回归一致。",
              f"本次 124 个技术统计核查项中，" + "、".join(f"{states[k]} 项{k}" for k in states) + "。",
              "中文实体按来源 ID 计数。同一实体从不同供应商取得时，只有具备身份依据的记录才归入同一项目实体。", "",
              "| 实体 | 已确认中文名 / 应映射 |", "|---|---:|",
              *[f"| {label} | {len(confirmed[k]):,}/{len(entities[k]):,} |" for k,label in (("league","联赛"),("team","球队"),("player","球员"))],
              "", f"- 独立中文资料的译名交叉抽核，在修订别名前 **{len(good)}/{len(checked)}** 条译名或简称一致。其余逐条保留双源名称。该比例仅适用于实际可比较样本。",
              f"- 本地中文问句实跑 **{sum(r['result']=='通过' for r in queries)}/{len(queries)}**。内部 ID 暂留待匹配。",
              "", "## 英超 2018/2019 优先样板", "", "| 指标 | 状态 | 取到 / 预期 | 已核 / 取到 | 匹配 / 已核 |", "|---|---|---:|---:|---:|"]
    for r in scope:
        if (r["league"],r["season"]) == ("EPL","2018/2019"):
            readme.append(f"| {r['metric_zh']} | {r['status']} | {r['actual_entities']}/{r['expected_entities'] or '未知'} | {r['checked_entities']}/{r['actual_entities']} | {r['matched_entities']}/{r['checked_entities']} |")
    readme += ["", "- 法比安斯基 148 次扑救，西汉姆联 148、富勒姆 147、卡迪夫城 141、伯恩利 140，和英超当时的公开文章一致。"
               " [球员报道](https://www.premierleague.com/en/news/1250127) · [球队报道](https://www.premierleague.com/en/news/1258529)",
               "- 球员射正取得赛季榜，官方球员合计 3,310 与球队合计 3,311 相差 1 次。20 队分组对账将差异定位到利物浦，球员合计 225 次，球队直榜 226 次。按待核数据保留。关键传球保留赛季候选值和逐人推导，麦迪逊 100 次创造机会减 7 次助攻得到 93 次。"
               " [英超创造机会说明](https://www.premierleague.com/en/news/1224239)",
               "", "## 历史范围及差异", "",
               "- 英超 2006/2007 至 2018/2019 的球员扑救及球队扑救逐年按球队筛选复算。2006/2007 至 2012/2013 的球队直榜缺失或总数偏低，采用全量球队筛选回算，逐人汇总与官方赛季球员榜一致。", 
               "- 扑救采用留存的英超官方赛季统计快照。复查 FPL 历史快照，扑救为正的球员中数值有差异的为 " + "、".join(fpl) + "。例如 2016/2017 希顿的赛季快照为 141 次，当时的 FPL 报道为 142 次。保留两组原值，差异成因待查。"
               " [FPL 历史快照](https://github.com/vaastav/Fantasy-Premier-League/tree/master/data) · [希顿的早期报道](https://www.premierleague.com/en/news/402408)",
               "- 英超 2017/2018 现行赛季榜与早期联赛报道分别给出巴特兰德 144 和 145 次、德赫亚 115 和 116 次。两组原值保留，球员及关联球队扑救标记存在冲突。"
               " [巴特兰德的早期报道](https://www.premierleague.com/en/news/694830) · [德赫亚的早期报道](https://www.premierleague.com/en/news/1220124)",
               "- 英超 1992/1993 至 2005/2006 的季表有缺口。官方的详细统计公开说明以 2006/2007 为起点。早期接口残片及点球专题不足以重建四项全季榜，FBref 部分索引可见但直接历史数据页访问返回 403。"
               f" [英超统计说明]({PL_SCOPE})",
               "- 西甲、意甲、德甲、法甲 2017/2018 逐场取得待核样本，比赛比分与独立基准核对。各技术指标仍需核对可比较的外部口径，Wyscout 与 WhoScored 有字段定义和事件标注差异。",
               "- 缺少符合条件的球员分母时留空。来源排名含已发布的显式零值，缺席条目保留未知。核验覆盖与命中率可查原始状态。", "",
               "## 复查文件", "",
               "- [四项统计覆盖矩阵](../审核资料/历史技术统计覆盖矩阵.csv) · [取数记录](../审核资料/四项统计查找记录.csv) · [指标口径](../审核资料/历史字段与口径.csv) · [核验和差异](../审核资料/历史统计差异明细.csv)",
               "- [球队积分榜](球队积分榜.csv) · [球队统计榜](球队统计榜.csv) · [球员统计榜](球员统计榜.csv) · [映射明细](../审核资料/中文映射核验明细.csv) · [公开中文资料抽核](../审核资料/中文独立抽核.csv) · [别名冲突](../审核资料/中文别名消歧.csv) · [中文问句测试](../审核资料/中文问句验收.csv)",
               "- [赛季总数对账](../审核资料/英超技术统计总数对账.csv) · [关键传球推导](../审核资料/关键传球推导.csv) · [早期源字段残片](../审核资料/早期原始字段残片.csv) · [批次清单](../审核资料/批次清单.json)", ""]
    (folder / "验收报告.md").write_text("\n".join(readme), encoding="utf-8")
    summary = ("老师您好，本轮查了 31 个联赛赛季的四项技术统计，共 124 项。"
               f"目前 {states['已通过']} 项通过，{states['部分核验']} 项有数据待核，{states['存在冲突']} 项有来源冲突，"
               f"{states['部分取得']} 项仅查到历史残片，{states['查过的公开来源未找到']} 项在已查来源中未取得。"
               f"已确认 {len(confirmed['team'])}/{len(entities['team'])} 支球队、{len(confirmed['player'])}/{len(entities['player'])} 个球员来源实体的中文名。"
               f"中文问句实测 {sum(r['result']=='通过' for r in queries)}/{len(queries)}。"
               "英超 2018/2019 的球员和球队扑救已对账，射正合计有 1 次差异，关键传球已按创造机会扣除助攻后列为待核。"
               "扑救以留存的英超赛季统计快照为准，FPL 历史快照的差异已列入验收报告。"
               "英超早期逐季缺口及其他四联赛样板的来源差异，都列在覆盖表和验收报告里。")
    (folder / "给老师的汇报.md").write_text(summary + "\n", encoding="utf-8")


def write_delivery(base, groups, history, localized, external):
    baseline, _ = verify(base)
    results, teams, _, _ = audit_results(base)
    if len(results) != 31 or teams != 624 or sum(r[3] for r in results) != 11952:
        raise ValueError("foundation baseline differs from expectations")
    stamp = "zh-history-" + now().strftime("%Y%m%dT%H%M%S%f")
    revision = batch_revision(active_batch())
    stage = Path(tempfile.mkdtemp(prefix=".zh-history-", dir=ROOT))
    try:
        copy_batch(complete_batch(base), stage)
        audit = history.audit
        targets = set(audit.coverage)
        assert targets == {(*key, metric) for key in groups for metric in METRICS}
        coverage = csv_rows(base / "覆盖矩阵.csv")
        amended = [audit.coverage.get((r["league"],r["season"],r["metric"]),r) for r in coverage]
        write_csv(stage / "覆盖矩阵.csv", COVERAGE_COLUMNS, amended)
        for subject, filename in GOAL_FILES.items():
            for approved, prefix in ((True, ""), (False, "待复核")):
                path = base / (prefix + filename)
                kept = [r for r in csv_rows(path) if (r["league"],r["season"],r["metric"]) not in targets]
                fresh = [r for r in audit.ranks if r["metric"].startswith(f"{subject}_") and (r["status"] == "已通过") == approved]
                write_csv(stage / path.name, METRIC_COLUMNS, kept + fresh)
        old_checks = csv_rows(base / "核验明细.csv")
        write_csv(stage / "核验明细.csv", CHECK_COLUMNS, old_checks + audit.checks)
        write_csv(stage / "差异报告.csv", CHECK_COLUMNS, [r for r in old_checks + audit.checks if r["status"] != "匹配"])
        write_csv(stage / "历史统计差异明细.csv", CHECK_COLUMNS, [r for r in audit.checks if r["status"] != "匹配"])
        scope = list(audit.coverage.values())
        details = comparison_totals(history)
        extra_fields = [f"{field}_{check}" for field in COMPARISON_FIELDS
                        for check in ("checked", "matched")]
        write_csv(stage / "历史技术统计覆盖矩阵.csv", COVERAGE_COLUMNS + extra_fields,
                  ({**r, **{field: details[r["league"],r["season"],r["metric"]][field] for field in extra_fields}} for r in scope))
        old_sample = csv_rows(base / "英超样板核验范围.csv")
        fields = list(old_sample[0])
        write_csv(stage / "英超样板核验范围.csv", fields, ({name: row[name] for name in fields} for row in amended
                  if (row["league"], row["season"]) == ("EPL", "2018/2019")))
        for filename, rows in (("四项统计查找记录.csv", history.attempts), ("历史字段与口径.csv", metric_dictionary()),
                               ("英超技术统计总数对账.csv", history.aggregate), ("关键传球推导.csv", history.formula),
                               ("早期原始字段残片.csv", history.fragments),
                               ("中文映射核验明细.csv", localized.checks), ("中文独立抽核.csv", external),
                               ("中文别名消歧.csv", shared_aliases(localized.aliases))):
            save_rows(stage, filename, rows)
        public_files = csv_rows(base / "来源取数记录.csv")
        for name, row in sorted((history.sources.receipts | localized.receipts).items()):
            if name not in {r["file"] for r in public_files}:
                public_files.append(row)
        save_rows(stage, "来源取数记录.csv", public_files)
        residual = inline_names(stage, localized.records)
        manifest = dict(batch=stamp, base_batch=baseline["batch"], timezone="Asia/Shanghai", created_at=now().isoformat(),
                        base_outputs=baseline["outputs"], production_imported=False, name_lookup=residual)
        seal_delivery(stage, manifest)
        queries = test_questions(stage)
        save_rows(stage, "中文问句验收.csv", queries)
        save_rows(stage, "问答验收.csv", acceptance(stage, manifest))
        originals = csv_rows(stage / "逐场赛果复核汇总.csv")
        report(stage, manifest, scope, localized, external, queries, originals, history)
        seal_delivery(stage, manifest)
        verify(stage)
        verify_source_receipts(stage)
        for path in FIXED_BASE:
            assert checksum(stage / path) == baseline["outputs"][path], path
        old_goals = csv_rows(base / "球队统计榜.csv")
        assert [r for r in original_rows(stage / "球队统计榜.csv", list(old_goals[0])) if r["metric"] == "team_goals"] == old_goals
        old_standings = csv_rows(base / "球队积分榜.csv")
        assert original_rows(stage / "球队积分榜.csv", list(old_standings[0])) == old_standings
        checked_map = localized.records
        verify_embedded_names(stage, checked_map, residual)
        rows_by_key(checked_map, ("league", "season", "subject", "entity_id"))
        assert all(r["evidence"] and r["chinese_name"] for r in checked_map if r["status"] == "已确认")
        assert all(not r["internal_id"] for r in checked_map)
        mapped_teams = {(r["league"],r["season"],r["entity_id"]) for r in checked_map if r["subject"] == "team"}
        assert mapped_teams == {(r["league"],r["season"],r["team_id"]) for r in csv_rows(stage / "球队积分榜.csv")}
        for r in checked_map:
            assert all((r["league"],r["season"],entity) in mapped_teams for entity in r["team_ids"].split(";") if entity), r
        if any(r["result"] != "通过" for r in queries):
            raise ValueError(f"Chinese query checks failed: {[r for r in queries if r['result'] != '通过']}")
        publish(stage, revision)
        print(stamp, Counter(r["status"] for r in scope), len(queries), flush=True)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def rebuild(base):
    groups, history = baseline_data(base)
    register_reference_snapshots(history.sources)
    print("Historical rankings prepared", flush=True)
    compare_wyscout(history, groups)
    compare_fpl_backups(history)
    print("Independent Wyscout comparisons prepared", flush=True)
    evidence = collect_name_evidence(groups, history, offline=True)
    editorial, receipts = sina_sample(history, offline=True)
    note_early_alternatives(history, groups)
    localized = build_localized(groups, history, evidence, editorial)
    raw_localized = build_localized(groups, history, evidence, {})
    external = record_cross_checks(raw_localized, editorial, history)
    localized.receipts.update(receipts)
    write_delivery(base, groups, history, localized, external)


ES_CLUBS = dict(line.split('|',1) for line in """13|马德里竞技|马竞
131|巴塞罗那|巴萨
134|赫雷斯
142|皇家萨拉戈萨|萨拉戈萨
150|皇家贝蒂斯|贝蒂斯
171|皇家穆尔西亚|穆尔西亚
236|洛格罗涅斯
237|皇家马略卡|马略卡
331|奥萨苏纳
366|巴拉多利德|皇家巴拉多利德
367|巴列卡诺
368|塞维利亚
418|皇家马德里|皇马
472|拉斯帕尔马斯
621|毕尔巴鄂竞技|毕包
630|桑坦德竞技|桑坦德
648|特内里费
666|皇家哈恩|哈恩
681|皇家社会|皇社
714|西班牙人|西班牙人队
811|埃斯特雷马杜拉
897|拉科鲁尼亚|拉科
940|塞尔塔|维戈塞尔塔
993|科尔多瓦
1049|瓦伦西亚|巴伦西亚
1050|比利亚雷亚尔|维拉利尔|黄潜
1084|马拉加|马拉加足球俱乐部
1087|萨拉曼卡
1108|阿拉维斯
1244|莱加内斯|莱加尼斯
1531|埃尔切
1532|阿尔瓦塞特
1533|埃瓦尔
2296|努曼西亚
2448|希洪竞技
2497|皇家奥维耶多|奥维耶多
2502|卡斯特利翁
2687|加的斯
2855|孔波斯特拉
2867|韦尔瓦|韦尔瓦维尔瓦
3239|莱里达
3302|阿尔梅里亚|阿尔梅里亚足球俱乐部
3368|莱万特
3709|赫塔费|赫塔菲
4542|莱昂文化体育|莱昂内萨
5358|韦斯卡
5648|塔拉戈纳体操|塔拉戈纳
5650|庞特韦德拉
7971|埃尔库莱斯|赫库斯
11259|阿尔科亚诺
11422|萨瓦德尔
12321|赫罗纳|吉罗纳
12405|皇家联合|皇家伊伦联
16122|格乔竞技
16795|格拉纳达
20528|欧罗巴
38011|梅里达
42811|阿尔梅里亚体育协会|AD阿尔梅里亚
42848|得土安竞技
42849|孔达尔
57429|皇家布尔戈斯
118067|马拉加体育俱乐部|CD马拉加
118265|布尔戈斯""".splitlines())
ES_FOCUS = {
    '28003':('利昂内尔·梅西','梅西','https://www.fcbarcelona.com/en/card/648267/lionel-messi'),
    '8198':('克里斯蒂亚诺·罗纳尔多','C罗|C 罗|小小罗|罗纳尔多','https://www.realmadrid.com/en-US/the-club/history/football-legends/cristiano-ronaldo-dos-santos-aveiro'),
    '3140':('罗纳尔多·纳扎里奥','罗纳尔多|大罗|罗纳尔多·纳萨里奥','https://www.realmadrid.com/en-US/the-club/history/football-legends/ronaldo-luis-nazario-de-lima'),
    '3373':('罗纳尔迪尼奥','小罗|罗纳尔迪尼奥','https://www.fcbarcelona.com/en/card/648010/ronaldinho'),
    '120669':('武磊','武球王','https://www.sport.gov.cn/n20001280/n20067662/n20067613/c22735967/content.html'),
    '18922':('卡里姆·本泽马','本泽马','https://www.realmadrid.com/en-US/the-club/history/football-legends/karim-benzema'),
    '44352':('路易斯·苏亚雷斯','苏亚雷斯|苏牙','https://www.fcbarcelona.cn/news/561'),
    '7349':('劳尔·冈萨雷斯','劳尔','https://www.realmadrid.com/en-US/the-club/history/football-legends/raul-gonzalez-blanco'),
    '3979':('伊克尔·卡西利亚斯','卡西利亚斯|卡西','https://www.realmadrid.com/en-US/the-club/history/football-legends/iker-casillas-fernandez'),
    '7607':('哈维·埃尔南德斯','哈维','https://www.fcbarcelona.com/en/card/648026/xavi-hernandez'),
    '7600':('安德烈斯·伊涅斯塔','伊涅斯塔|小白','https://www.fcbarcelona.com/en/card/648018/andres-iniesta'),
    '3111':('齐内丁·齐达内','齐达内','https://www.realmadrid.com/en-US/the-club/history/football-legends/zinedine-zidane'),
    '74857':('马克-安德烈·特尔施特根','特尔施特根|小狮子','https://www.fcbarcelona.com/en/football/first-team/players/11063/marc-andre-ter-stegen'),
    '342229':('姆巴佩','基利安·姆巴佩|Kylian Mbappé|K. Mbappé','https://shop.realmadrid.com/zh-cn/collections/players-mbappe-merch'),
    '581678':('祖德·贝林厄姆','贝林厄姆|Jude Bellingham|J. Bellingham','https://www.news.cn/sports/20250121/e72f4b724beb4ffa93e573a564a0ebb4/c.html'),
    '38253':('罗伯特·莱万多夫斯基','莱万多夫斯基|莱万','https://www.fcbarcelona.cn/news/1927'),
    '937958':('亚马尔','拉明·亚马尔|拉明·雅马尔','https://www.fcbarcelona.cn/players'),
    '125781':('安托万·格列兹曼','格列兹曼|格里兹曼|格里兹文','https://www.news.cn/sports/20240930/b6aed9ed5a514a628a7cea980d920d4a/c.html'),
    '8117':('苏比萨雷塔','安东尼·苏比萨雷塔|苏维萨雷塔','https://www.fcbarcelona.cn/news/264?sf=club'),
    '135104':('雷克萨奇','卡莱斯·雷克萨奇|雷克萨赫','https://sports.cntv.cn/2015/01/12/ARTI1421019284879289.shtml'),
    '8021':('克鲁伊夫','约翰·克鲁伊夫|克鲁伊弗','https://fcbarcelona.cn/news/1348'),
    '8024':('迭戈·马拉多纳','马拉多纳|球王马拉多纳','https://www.fcbarcelona.com/en/card/648088/diego-armando-maradona'),
    '68290':('内马尔','内马尔·儒尼奥尔','https://www.fcbarcelona.com/en/card/648455/neymar-jr'),
    '27992':('卢卡·莫德里奇','莫德里奇|魔笛','https://www.realmadrid.com/en-US/the-club/history/football-legends/luka-modric'),
    '371998':('维尼修斯·儒尼奥尔','维尼修斯|维尼修斯·朱尼尔|小熊','https://shop.realmadrid.com/zh-cn/collections/players-vinicius-jr-merch'),
    '39381':('加雷思·贝尔','贝尔|大圣','https://www.realmadrid.com/en-US/the-club/history/football-legends/gareth-bale'),
    '135778':('阿尔弗雷多·迪斯蒂法诺','迪斯蒂法诺|迪·斯蒂法诺|迪·斯特凡诺','https://www.realmadrid.com/en-US/the-club/history/football-legends/alfredo-di-stefano-laulhe'),
    '135777':('特尔莫·萨拉','萨拉|特尔莫·扎拉|扎拉','https://www.athletic-club.eus/jugadores/telmo-zarraonandia-montoya/'),
    '103092':('普斯卡什·费伦茨','普斯卡什|费伦茨·普斯卡什','https://www.realmadrid.com/es-ES/el-club/historia/leyendas-futbol/ferenc-puskas-biro/'),
    '172315':('路易斯·苏亚雷斯·米拉蒙特斯','路易斯·苏亚雷斯|苏亚雷斯|米拉蒙特斯','https://www.inter.it/zh/news/%E8%8B%8F%E4%BA%9A%E9%9B%B7%E6%96%AF-%E5%9B%BD%E9%99%85%E7%B1%B3%E5%85%B0'),
}
ES_FOCUS_SPELLINGS = {
    'lionelmessi':'28003','cristianoronaldo':'8198','ronaldonazario':'3140',
    'ronaldoluiznazariodelima':'3140','ronaldodelima':'3140','ronaldinho':'3373',
    'ronaldinhogaucho':'3373','wulei':'120669','karimbenzema':'18922','iker casillas':'3979',
    'ikercasillas':'3979','xavihernandez':'7607','andresiniesta':'7600','zinedinezidane':'3111',
    'marcandre terstegen':'74857','marcandreterstegen':'74857',
}
ES_FOCUS_EQUIVALENTS = {
    'statsbomb-la:397775':'135104',
    'opta-la:5e9ilgrz3tzg9kd1gk3yvrahh':'342229',
    'opta-la:e83ula4wockmc2xid7185kcq2':'581678',
}
ES_LINKED_IDENTITY = {
    '135104': ('1947-01-13','https://www.transfermarkt.com/fc-barcelona/startseite/verein/131/saison_id/1975'),
    '342229': ('1998-12-20','https://www.realmadrid.com/en-US/football/first-team/players/kylian-mbappe'),
    '581678': ('2003-06-29','https://www.realmadrid.com/en-US/football/squad/jude-bellingham'),
}
ES_OFFICIAL_NAMES = {
    '8117': ES_FOCUS['8117'][2],
    '120669': ES_FOCUS['120669'][2],
    '44352': ES_FOCUS['44352'][2],
    '8021': ES_FOCUS['8021'][2],
    '3373': 'https://www.fcbarcelona.cn/news/1654',
    '7600': 'https://www.fcbarcelona.cn/news/1654',
    '342229': ES_FOCUS['342229'][2],
    '38253': ES_FOCUS['38253'][2],
    '937958': ES_FOCUS['937958'][2],
    '172315': ES_FOCUS['172315'][2],
}
ES_HISTORICAL = 'https://rfef.es/es/noticias/historia-de-la-liga-espanola-los-primeros-anos-1929-1936'
ES_TABLE = 'https://www.transfermarkt.us/laliga/tabelle/wettbewerb/ES1/saison_id/'
ES_1986_TABLE = 'https://assets.laliga.com/assets/2019/12/17/originals/9a0f7782c1b200e81776eeb7be0ee540.pdf#page=73'


def spanish_previous_comparison(standings, teams, players):
    from decimal import Decimal
    from name_transliteration import latin

    previous=ROOT/'英超'/AUDIT
    if not previous.is_dir():
        previous=ROOT/AUDIT
    wanted='2017/2018'
    keys=defaultdict(dict)
    for r in [*standings,*teams,*players]:
        if r['season']!=wanted:
            continue
        kind='player' if r.get('metric','').startswith('player_') else 'team'
        ident=r.get('entity_id',r.get('team_id'))
        candidates={r.get('entity',r.get('team','')),r.get(f'{kind}_name_zh','')}
        candidates.update(r.get(f'{kind}_aliases','').split('|'))
        for name in candidates-{'',None}:
            keys[r.get('metric','standings'),latin(name)][ident]=r
    comparisons=[]
    fields=('played','wins','draws','losses','goals_for','goals_against','goal_difference','points','position')
    for filename in ('球队积分榜.csv','球队统计榜.csv','待复核球队统计榜.csv','待复核球员统计榜.csv','球员统计榜.csv'):
        path=previous/filename
        if not path.is_file():
            continue
        for r in csv_rows(path):
            if r['league']!='ESP' or r['season']!=wanted:
                continue
            k=r.get('metric','standings');name=r.get('entity',r.get('team',''))
            candidates=keys[k,latin(name)]
            n=next(iter(candidates.values())) if len(candidates)==1 else {}
            for field in fields if k=='standings' else ('value',):
                actual=n.get(field,'')
                result=('一致' if Decimal(actual)==Decimal(r[field]) else '有差异，需按口径核对') if actual!='' else '缺少唯一的同名匹配'
                comparisons.append({'赛季':wanted,'指标':CHINESE[k],'字段':field,'旧实体':name,
                    '旧编号':r.get('entity_id',r.get('team_id')),'旧值':r[field],'新编号':next(iter(candidates)) if n else '',
                    '新值':actual,'结论':result,'旧来源':r.get('source',''),'新来源':n.get('source','')})
    return comparisons


def spanish_name_labels(players, used):
    from urllib.parse import quote
    from name_transliteration import Transliterator, simplify, latin
    from sources import Sources

    convert = simplify()
    words = Transliterator([players[i]['name'] for i in used], Sources(offline=True), convert)
    cup_file = ROOT / '世界杯/当前交付/世界杯球员统计榜.csv'
    published = defaultdict(set)
    if cup_file.is_file():
        for row in csv_rows(cup_file, canonical=False):
            if row.get('球员名称状态') in ('官方中文译名','公开中文译名'):
                published[latin(row['球员原文名']),row.get('球员出生日期','')].add(
                    (row['球员中文名'],row['球员名称状态'],row['球员译名依据']))
    result = {}
    for i in used:
        r = players[i]
        spelling = ''.join(c for c in latin(r['name']) if c.isalnum())
        focus = i.split(':')[-1] if i.startswith('tm-player:') else ES_FOCUS_EQUIVALENTS.get(i, ES_FOCUS_SPELLINGS.get(spelling,''))
        name = r['name']
        aliases = set(r['alternatives']) | {name}
        sources = [i, *r.get('source_ids',[])]
        project_id = i
        birth = r.get('birth','')
        verified = published[latin(name),r.get('birth','')] if r.get('birth') else set()
        if focus in ES_FOCUS:
            zh, extras, reference = ES_FOCUS[focus]
            aliases.update(extras.split('|'))
            category = '官方中文译名' if focus in ES_OFFICIAL_NAMES else '公开中文译名'
            if category=='官方中文译名':
                reference = ' | '.join(dict.fromkeys((ES_OFFICIAL_NAMES[focus],reference)))
            else:
                reference += ' | https://zh.wikipedia.org/wiki/' + quote(zh)
            linked = {source for source,person in ES_FOCUS_EQUIVALENTS.items() if person==focus}
            if linked:
                project_id = f'tm-player:{focus}'
                sources.extend((project_id, *sorted(linked)))
                birth, identity_reference = ES_LINKED_IDENTITY[focus]
                assert not players[project_id].get('birth') or players[project_id]['birth']==birth
                reference += ' | '+identity_reference
                aliases.add(players[project_id]['name'])
        elif len(verified)==1:
            zh,category,reference = next(iter(verified))
        else:
            zh,reference = words.label(name,r.get('nationality',''))
            category = '音译补充'
            reference = f'按原文 {name} 音译' + (' | '+reference if reference else '')
        result[i] = {'player_name_zh':zh,'player_aliases':'|'.join(sorted(aliases-{'',zh})),
                     'english_name':name,
                     'name_status':category,'name_evidence':reference,'name_project_id':project_id,
                     'name_source_ids':';'.join(dict.fromkeys(sources)),
                     'name_internal_status':'待匹配','birth_date':birth,
                     'focus':focus if focus in ES_FOCUS else ''}
    return result


SPANISH_SCORER_REVIEW = '头部射手专项复核.csv'
SPANISH_SCORER_COVERAGE = '头部射手名单覆盖.csv'
SPANISH_SCORER_SNAPSHOT = '头部射手来源快照.zip'


def apply_spanish_scorer_review(prepared, players, coverage, focus, identities):
    from metrics import competition_ranks

    path = prepared / SPANISH_SCORER_REVIEW
    if not path.is_file():
        return
    details = csv_rows(path, canonical=False)
    seasons = csv_rows(prepared / SPANISH_SCORER_COVERAGE, canonical=False)
    assert (prepared / SPANISH_SCORER_SNAPSHOT).is_file()
    boards = {r['season']:r for r in coverage if r['metric']=='player_goals'}
    prefixes = {r['赛季']:int(r['已核连续名次截止']) for r in seasons}
    assert prefixes.keys() == boards.keys()
    goals = {(r['season'],r['entity_id']):r for r in players if r['metric']=='player_goals'}
    templates = {r['entity_id']:r for r in players}
    for proof in details:
        if not proof['采用值']:
            continue
        season, identity = proof['赛季'], proof['球员编号']
        value = int(proof['采用值'])
        rank = int(proof['确认名次']) if proof['确认名次'] else ''
        record = goals.get((season,identity))
        if record is None:
            assert identity in templates or identity in identities
            if identity in templates:
                record = dict(templates[identity])
            else:
                label = spanish_name_labels(identities, {identity})[identity]
                label.pop('focus', None)
                record = {'entity':identities[identity]['name'], **label}
            record.update(league='ESP',league_name_zh='西甲',season=season,metric='player_goals',
                          metric_name=CHINESE['player_goals'],entity_id=identity,unit='count',
                          team_ids=proof['球队编号'],name_team_ids=proof['球队编号'])
            players.append(record)
            goals[season,identity] = record
            boards[season]['actual_entities'] += 1
        assert value >= 0 and proof['采用来源'].startswith('https://')
        record.update(value=value,status='已通过',source=proof['采用来源'],reference=proof['对照来源'],
                      method=proof['数值核验方式'],match_count=proof['逐场证据场次'],
                      scope='个人西甲整季进球已核。' + proof['名次说明'])
        if boards[season]['status']!='已通过':
            record['rank'] = rank
    for proof in details:
        key = proof['赛季'], proof['球员编号']
        if proof['采用值'] or key not in goals or goals[key]['status']=='已通过':
            continue
        record = goals[key]
        record.update(method='头部射手专项待核。',scope=proof['剩余疑点'])
        if str(record['match_count']) and int(record['match_count']) < int(boards[key[0]]['expected_games']):
            record.update(value='',method='头部射手专项待核。整季进球数留空。',
                          scope=proof['剩余疑点'] + ' 已核场次累计值见专项明细。')
    goal_ranks = defaultdict(list)
    for (season, _), row in goals.items():
        if boards[season]['status']=='已通过':
            goal_ranks[season].append(row)
    for season, rows in goal_ranks.items():
        ranks = competition_ranks(int(row['value']) for row in rows if int(row['value'])>0)
        for row in rows:
            row['rank'] = ranks.get(int(row['value']), '')
    for season, through in prefixes.items():
        boards[season]['verified_through_rank'] = through
    for row in focus:
        if row['指标代码']=='player_goals':
            record = goals[row['赛季'],row['球员编号']]
            row.update({'采用值':record['value'],'名次':record['rank'],'状态':record['status'],'采用来源':record['source']})


SPANISH_SAVE_SUPPLEMENT = '本轮复核/球队整季扑救.json'
SPANISH_STATMUSE_TEAM = '本轮复核/StatMuse球队/整季统计.json'
SPANISH_SUPPLEMENT_SUMMARY = '本轮复核/摘要.json'


def spanish_understat_team_saves(audit, clubs):
    from zipfile import ZipFile

    from metrics import competition_ranks

    with ZipFile(audit/SPANISH_INTAKE_EVIDENCE) as evidence:
        if SPANISH_SAVE_SUPPLEMENT not in evidence.namelist():
            return []
        supplement = json.loads(evidence.read(SPANISH_SAVE_SUPPLEMENT))
    approved = {r['season'] for r in clubs if r['metric']=='team_saves' and r['status']=='已通过'}
    records = []
    for year, proof in sorted(supplement.items()):
        season = f'{year}/{int(year)+1}'
        if season in approved:
            continue
        sides = {r['entity_id'].removeprefix('tm-club:'):r for r in clubs
                 if r['season']==season and r['metric']=='team_goals'}
        assert set(sides)==proof['球队'].keys() and len(sides)==20
        totals = {team:sum(len(game['扑救事件编号']) for game in fixtures)
                  for team,fixtures in proof['球队'].items()}
        ranks = competition_ranks(list(totals.values()))
        for team,value in sorted(totals.items(),key=lambda entry:(-entry[1],entry[0])):
            records.append(dict(sides[team],metric='team_saves',metric_name=CHINESE['team_saves'],
                                value=value,rank=ranks[value],source=proof['来源'],match_count=38,
                                method='Understat 对手射门结果 SavedShot 的事件计数',
                                scope='当季每队 38 场。按 Understat 扑救事件口径统计。'))
    return records


def spanish_statmuse_team_stats(audit, clubs):
    from decimal import Decimal
    from zipfile import ZipFile

    from metrics import competition_ranks

    with ZipFile(audit/SPANISH_INTAKE_EVIDENCE) as evidence:
        if SPANISH_STATMUSE_TEAM not in evidence.namelist():
            return []
        supplement = json.loads(evidence.read(SPANISH_STATMUSE_TEAM))
    approved = {(r['season'],r['metric']) for r in clubs if r['status']=='已通过'}
    records = []
    for block in supplement:
        year,metric = block['赛季'],block['指标代码']
        assert (year,metric) not in approved
        names = {r['entity_id'].removeprefix('tm-club:'):r for r in clubs
                 if r['season']==year and r['metric']=='team_goals'}
        assert names.keys()==block['球队'].keys() and len(names)==20
        unit = 'percent' if metric=='team_possession' else 'count'
        column = block['原字段']
        values = {cid:Decimal(row[column].replace(',','')) for cid,row in block['球队'].items()}
        ranks = competition_ranks(list(values.values()))
        for cid,value in sorted(values.items(),key=lambda entry:(-entry[1],entry[0])):
            records.append(dict(names[cid],metric=metric,metric_name=CHINESE[metric],unit=unit,
                                value=value,rank=ranks[value],source=block['来源'],match_count=38,
                                method=f'StatMuse 赛季球队榜 {column} 字段，逐队对照赛季战绩',
                                scope='西甲整季统计，20 支球队各 38 场。'))
    return records


def filter_spanish_intake(audit, clubs, players, coverage):
    """Publish the reviewed person-season values and retain their league-wide rank evidence."""
    from decimal import Decimal

    roster = {r['球员编号']:r for r in csv_rows(audit/SPANISH_ROSTER, canonical=False)}
    review = csv_rows(audit/SPANISH_INTAKE_REVIEW, canonical=False)
    scopes = {(r['season'],r['metric']):r for r in coverage}
    archive = defaultdict(list)
    for r in clubs + players:
        archive[r['season'],r['metric']].append(r)
    supplemental_clubs = spanish_understat_team_saves(audit,clubs)+spanish_statmuse_team_stats(audit,clubs)
    supplemental_boards = {(r['season'],r['metric']) for r in supplemental_clubs}
    approved_clubs = [r for r in clubs if r['status']=='已通过']+supplemental_clubs
    approved_players = []
    for proof in review:
        if proof['核验状态']!='已通过':
            continue
        identity = proof['球员编号']
        name = roster[identity]
        metric,season = proof['指标代码'],proof['赛季']
        approved_players.append(dict(
            league='ESP',league_name_zh='西甲',season=season,metric=metric,
            metric_name=CHINESE[metric],entity_id=identity,entity=name['球员原文名'],
            value=int(proof['采用值']),unit='count',rank=proof['联赛名次'],
            team_ids=proof['球队编号'],name_team_ids=proof['球队编号'],status='已通过',
            source=proof['数据来源'],reference=proof['对照来源'],method=proof['核验方式'],
            scope='个人西甲整季值已核实。'+('联赛名次已核实。' if proof['联赛名次'] else '联赛名次待核。'),
            match_count=proof['逐场核实出场'],player_name_zh=name['球员中文名'],
            player_aliases=name['球员别名'],english_name=name['球员原文名'],
            name_status=name['译名状态'],name_evidence=name['译名来源'],
            name_project_id=identity,name_source_ids=name['全部来源编号'],
            name_internal_status='待匹配',birth_date=name['出生日期'],
        ))
    approved_players.sort(key=lambda r: (r['season'],r['metric'],
                                         int(r['rank']) if r['rank'] else float('inf'),-r['value'],r['entity_id']))
    submitted = defaultdict(dict)
    for row in approved_clubs + approved_players:
        submitted[row['season'],row['metric']][row['name_project_id']] = row
    by_scope = []
    for (season,metric),source_scope in scopes.items():
        if metric=='standings':
            entries = source_scope['actual_entities']
            through = entries
        else:
            rows = submitted[season,metric]
            entries = len(rows)
            old = archive[season,metric]
            certified = max((int(r['rank']) for r in old if r['rank']),default=0) if source_scope['status']=='已通过' else int(
                source_scope.get('verified_through_rank') or 0)
            missing = []
            for reference in old:
                if not reference['rank'] or int(reference['rank'])>certified:
                    continue
                adopted = rows.get(reference['name_project_id'])
                if (not adopted or str(reference['rank'])!=str(adopted['rank'])
                        or Decimal(reference['value'])!=Decimal(adopted['value'])):
                    missing.append(int(reference['rank']))
            through = min(missing)-1 if missing else certified
            if (season,metric) in supplemental_boards:
                through = entries
        by_scope.append({'season':season,'metric':metric,'入库记录数':entries,
                         '可答全联赛连续名次截止':through})
    return approved_clubs, approved_players, by_scope


def export_spanish_history(source_dir, *, check_only=False):
    """Publish the independent Spanish delivery from archived, identified observations."""
    import csv
    import gzip
    from decimal import Decimal
    from itertools import permutations
    from os import link

    from delivery_layout import publication_lock, replace_delivery_views, verify_files
    from metrics import competition_ranks
    from standings import replay
    from sources import write_compact_csv, leaderboard_columns
    from verify_delivery import spanish_acceptance, spanish_intake_acceptance, verify_spanish_intake, verify_spanish_rows

    root = ROOT / '西甲'
    root.mkdir(exist_ok=True)
    target = root / AUDIT
    revision = batch_revision(target)
    prepared = source_dir or target
    with gzip.open(prepared/'赛季实体与最终表.json.gz','rt',encoding='utf-8') as f:
        raw = json.load(f)
    years = raw['years']
    expected = set(range(1928,2026))-{1936,1937,1938}
    assert set(years)==expected and len(years)==95
    corrections = csv_rows(prepared/'赛果更正.csv', canonical=False)
    for correction in corrections:
        year = int(correction['赛季'].split('/')[0])
        season_teams = raw['teams'][str(year)]
        assert correction['主队编号'] in season_teams
        assert not correction['客队编号'] or correction['客队编号'] in season_teams
        assert correction['原比分'] != correction['采用比分'] and correction['来源'].startswith('https://')
    matches = csv_rows(prepared/'逐场赛果与对照.csv',canonical=False)
    game_index = {}
    fixtures = defaultdict(list)
    for game in matches:
        y = int(game['赛季'])
        mid = game['比赛编号']
        assert mid not in game_index and y in expected
        assert all(game[f'{side}队编号'] in raw['teams'][str(y)] for side in ('主','客'))
        game_index[mid] = game
        fixtures[y].append(game)
    data = defaultdict(dict)
    obs = defaultdict(list)
    provenance = defaultdict(set)
    with gzip.open(prepared/'技术指标原始汇总.csv.gz','rt',encoding='utf-8',newline='') as f:
        for row in csv.DictReader(f):
            y,k,i = int(row['赛季']),row['指标代码'],row['实体编号']
            assert i not in data[y,k], (y,k,i)
            data[y,k][i] = (Decimal(row['数值']),row['球队编号'])
    with gzip.open(prepared/'逐场技术贡献.csv.gz','rt',encoding='utf-8',newline='') as f:
        seen = set()
        for r in csv.DictReader(f):
            y,k,i = int(r['赛季']),r['指标代码'],r['实体编号']
            mid = r['比赛编号']
            key = y,k,i,mid
            assert key not in seen, key
            seen.add(key)
            if mid:
                g=game_index[mid]
                assert int(g['赛季'])==y and r['球队编号'] in (g['主队编号'],g['客队编号']),r
            val=Decimal(r['原始值'])
            assert val>=0 and (val<=100 if k=='team_possession' else val==int(val))
            obs[y,k,i].append(r)
            if mid: provenance[y,k].add(mid)
    assert set(obs)=={(y,k,i) for (y,k),rows in data.items() for i in rows}
    for (y,k),values in data.items():
        for i,(value,ids) in values.items():
            rows=obs[y,k,i]
            s=sum(Decimal(r['原始值']) for r in rows)
            if k=='team_possession':s=(s/len(rows)).quantize(Decimal('.01'))
            assert s==value and set(ids.split(';')) <= raw['teams'][str(y)].keys(), (y,k,i,value,s)
    key_pass_evidence = '关键传球逐场口径复算.csv.gz'
    key_pass_path = prepared/key_pass_evidence
    key_pass_deductions = Counter()
    key_pass_checks = 0
    if key_pass_path.is_file():
        source_rows = {(y,i,r['比赛编号']):r for (y,k,i),rows in obs.items() if k=='player_key_passes'
                       for r in rows if r['来源']=='Opta／Pannadata'}
        with gzip.open(key_pass_path,'rt',encoding='utf-8',newline='') as handle:
            for record in csv.DictReader(handle):
                y,i,mid = int(record['赛季']),record['实体编号'],record['比赛编号']
                original = source_rows.pop((y,i,mid))
                gross,assist,net = (int(record[k]) for k in ('来源创造机会','同场同源助攻','不含助攻的关键传球'))
                assert gross==int(original['原始值']) and gross-assist==net>=0
                assert record['来源球员编号']==original['来源实体编号'] and record['来源比赛编号']
                key_pass_deductions[y,i] += assist
                key_pass_checks += 1
        assert not source_rows
    used = {i for (y,k),rr in data.items() if k.startswith('player_') for i in rr}
    labels = spanish_name_labels(raw['players'],used)
    player_teams = defaultdict(set)
    for (year,metric),values in data.items():
        if metric.startswith('player_'):
            for ident,(_,clubs_seen) in values.items():
                player_teams[year,labels[ident]['name_project_id']].update(clubs_seen.split(';'))
    affiliation_evidence = '赛季球员出场球队复核.csv'
    affiliation_path = prepared/affiliation_evidence
    added_affiliations = 0
    if affiliation_path.is_file():
        for affiliation in csv_rows(affiliation_path,canonical=False):
            year,ident,team = int(affiliation['赛季']),affiliation['球员编号'],affiliation['球队编号']
            label = labels[ident]
            assert f"opta-la:{affiliation['来源球员编号']}" in label['name_source_ids'].split(';')
            for mid in affiliation['出场比赛编号'].split(';'):
                game = game_index[mid]
                assert int(game['赛季'])==year and team in (game['主队编号'],game['客队编号'])
            assert team not in player_teams[year,label['name_project_id']]
            player_teams[year,label['name_project_id']].add(team)
            added_affiliations += 1
    status = {(y,k):row for y,k,row in raw['statuses']}
    scopes = {(y,k):row for y,k,row in raw['scope']}
    source_evidence = '名将赛季总值证据.csv'
    controls = {}
    control_path = prepared/source_evidence
    if control_path.is_file():
        for control in csv_rows(control_path,canonical=False):
            season,metric,ident = (control[key] for key in ('赛季','指标代码','球员编号'))
            year = int(season[:4])
            key = year, metric, ident
            assert key not in controls and season==f'{year}/{year+1}' and ident in data[year,metric]
            assert control['证据类型'] in ('赛事官网','俱乐部官网','独立第三方对照')
            assert control['证据链接'].startswith('https://') and control['证据说明']
            value = Decimal(control['完整赛季值'])
            assert value==int(value) and value>=0 and metric.startswith('player_')
            controls[key] = control
    control_results = []
    standings,clubs,players,coverage,focus,ties,base_checks = [],[],[],[],[],[],[]
    phases = {'league':'常规联赛','phase2-A':'第二阶段 A 组','phase2-B':'第二阶段 B 组','phase2-C':'第二阶段 C 组'}
    team_ids = lambda text: ';'.join('tm-club:'+i for i in text.split(';') if i)
    metrics = tuple(CHINESE)
    for y in years:
        ss=f'{y}/{y+1}'
        current=raw['teams'][str(y)]
        table_source=ES_TABLE+str(y)
        expected_games=sum(t[3] for t in current.values())//2
        teams_size=len(current)
        win_points=2 if y<1995 else 3
        matches_for_y=fixtures[y]
        administrative = [game for game in matches_for_y if game.get('比赛状态')=='行政判负未举行']
        actual_games = len(matches_for_y)-len(administrative)
        administrative_teams = Counter(game[f'{side}队编号'] for game in administrative for side in ('主','客'))
        if administrative:
            table_source = raw['table_overrides'][f"{y}:{administrative[0]['主队编号']}"]
        buckets=defaultdict(Counter)
        by_points=defaultdict(list)
        for game in matches_for_y:
            h,a=game['主队编号'],game['客队编号']
            gf,ga=int(game['主队进球']),int(game['客队进球'])
            assert min(gf,ga)>=0 and h!=a
            played = game.get('比赛状态')!='行政判负未举行'
            assert played or gf!=ga
            for tid,x,z in ((h,gf,ga),(a,ga,gf)):
                buckets[tid].update({'played':int(played),'wins':x>z,'draws':x==z,'losses':x<z,
                    'goals_for':x if played else 0,'goals_against':z if played else 0,'goal_difference':x-z if played else 0})
        games={(r['主队编号'],r['客队编号'],r['阶段']) for r in matches_for_y}
        regular={(h,a) for h,a,phase in games if phase=='league'}
        complete_fixtures=len(games)==len(matches_for_y)==expected_games+len(administrative) and regular==set(permutations(current,2))
        if y!=1986 and complete_fixtures and not administrative:
            direct=replay({(r['主队编号'],r['客队编号']):(int(r['主队进球']),int(r['客队进球'])) for r in matches_for_y},current)
            assert direct==buckets
        if y==1986:
            for phase in tuple(phases)[1:]:
                stage_pairs={(h,a) for h,a,p in games if p==phase}
                stage_teams={t for pair in stage_pairs for t in pair}
                assert len(stage_teams)==6 and stage_pairs==set(permutations(stage_teams,2))
        assert sum(t['goals_for'] for t in buckets.values())==sum(t['goals_against'] for t in buckets.values())
        assert sum(t['wins'] for t in buckets.values())==sum(t['losses'] for t in buckets.values())
        assert sum(t['played'] for t in buckets.values())==2*actual_games
        fields=('played','wins','draws','losses','goals_for','goals_against','goal_difference')
        exact=sum(list(rawrow[3:10])==[buckets[i][k] for k in fields] for i,rawrow in current.items())
        base_state='已通过' if complete_fixtures and exact==teams_size else '部分核验'
        alias_book={}
        for tid,(pos,n,full,p,w,d,l,gf,ga,gd,pts,url) in sorted(current.items(),key=lambda t:t[1][0]):
            assert tid in ES_CLUBS and p+administrative_teams[tid]==w+d+l and gd==gf-ga
            zh,*aliases=ES_CLUBS[tid].split('|')
            names = {'team_name_zh':zh,'team_aliases':'|'.join(dict.fromkeys([*aliases,full,n])),
                     'english_name':full,'name_project_id':'tm-club:'+tid,'name_source_ids':'tm-club:'+tid,
                     'name_status':'已确认','name_evidence':'https://www.transfermarkt.us'+url,'name_internal_status':'待匹配'}
            alias_book[tid] = names
            scores = dict(zip(fields,(p,w,d,l,gf,ga,gd)))
            adopted=raw.get('table_overrides',{}).get(f'{y}:{tid}',table_source)
            adjustment=pts-w*win_points-d
            outcome = '冠军' if pos==1 else raw.get('relegation',{}).get(f'{y}:{tid}','')
            outcome_evidence = adopted if outcome=='冠军' else ''
            if outcome=='降级':
                assert tid not in raw['teams'][str(y+1)]
                outcome_evidence = f'{table_source} | {ES_TABLE}{y+1}'
            by_points[pts].append(tid)
            base_checks.append({'赛季':ss,'球队编号':'tm-club:'+tid,'球队':zh,'实际复算场次':buckets[tid]['played'],
               '最终表场次':p,'采用积分':pts,'积分调整值':adjustment,'最终表进球':gf,'逐场复算进球':buckets[tid]['goals_for'],
               '全部赛果字段一致':int(list(scores.values())==[buckets[tid][k] for k in fields]),
               '积分榜名次':pos,'最终表出处':adopted,'赛季结果':outcome,'赛季结果核对来源':outcome_evidence})
            standings.append({'league':'ESP','season':ss,'team_id':'tm-club:'+tid,'team':n,'position':pos,**scores,
               'points':pts,'point_adjustment':adjustment,'source':adopted,'reference':ES_1986_TABLE if y==1986 else '',
               'league_name_zh':'西甲','status':base_state,'stage':'两阶段最终表' if y==1986 else '赛季最终表',
               'outcome':outcome,'scope':'年报场次和进失球按实赛计，胜负含弃赛裁定' if administrative_teams[tid] else '',
               **names})
        assert sorted(t[0] for t in current.values())==list(range(1,teams_size+1))
        for points,group in by_points.items():
            if len(group)<2:continue
            h2h=defaultdict(Counter)
            for game in matches_for_y:
                h,a=game['主队编号'],game['客队编号']
                if h not in group or a not in group:continue
                gf,ga=int(game['主队进球']),int(game['客队进球'])
                for tid,x,z in ((h,gf,ga),(a,ga,gf)):
                    played = game.get('比赛状态')!='行政判负未举行'
                    h2h[tid].update({'场次':int(played),'直接对阵积分':win_points if x>z else int(x==z),
                                    '直接对阵净胜球':x-z if played else 0})
            ties.extend({'赛季':ss,'同分积分':points,'球队编号':'tm-club:'+tid,'球队中文名':alias_book[tid]['team_name_zh'],
                '采纳的终榜名次':current[tid][0],**h2h[tid],'最终表依据':table_source} for tid in group)
        for k in ('standings','team_goals'):
            coverage.append({'league':'ESP','season':ss,'metric':k,'status':base_state,'actual_entities':teams_size,
             'expected_entities':teams_size,'checked_entities':teams_size,'comparable_entities':teams_size,'matched_entities':exact,
             'matched_games':actual_games,'expected_games':expected_games,
             'reason':'赛果重算与所取得最终表逐队比对'+('；行政判负另计赛季积分和胜负' if administrative else ''),
             'source':table_source})
        nums=competition_ranks(t[7] for t in current.values())
        for tid in sorted(current,key=lambda i:(-current[i][7],i)):
            gf=current[tid][7]
            clubs.append({'league':'ESP','season':ss,'metric':'team_goals','metric_name':CHINESE['team_goals'],
                'entity_id':'tm-club:'+tid,'entity':current[tid][1],'value':gf,'unit':'count',
                'rank':nums[gf] if base_state=='已通过' else '', 'status':base_state,
                'source':raw.get('table_overrides',{}).get(f'{y}:{tid}',table_source),
                'method':'最终表进球逐队和赛果复算对账',
                'scope':('整季最终表；逐场复算差异见审核' if base_state!='已通过' else
                         '按官方终表统计实际进行比赛的进球' if administrative else '全季逐场'),
                'match_count':actual_games,'league_name_zh':'西甲',**alias_book[tid]})
        for k in metrics:
            if k in ('standings','team_goals'):continue
            e=status.get((y,k),{})
            universe=data[y,k]
            assert len(universe)==e.get('actual',0) and len(provenance[y,k])<=e.get('games',0), (y,k,e,len(universe))
            if 'game_keys' in e:
                assert len(set(e['game_keys']))==e['games'] and provenance[y,k]<=set(e['game_keys'])
                assert all(int(game_index[mid]['赛季'])==y for mid in e['game_keys'])
            verdict=e.get('status','未取得')
            reason=e.get('reason','已查入口无可采用正值或同口径赛季记录；来源入口见取数明细')
            if verdict=='已通过' and e['equal'] < e['compared']:
                verdict='部分核验'
                reason=(f"{reason}；两来源同场对照有 {e['compared']-e['equal']} 个实体的值不同。"
                        "主来源值保留，榜单名次待口径复核")
            normalized_values = {i: value-key_pass_deductions[y,i] if k=='player_key_passes' else value
                                 for i,(value,_) in universe.items()}
            adopted_values = {i:Decimal(controls[y,k,i]['完整赛季值']) if (y,k,i) in controls else value
                              for i,value in normalized_values.items()}
            rank=competition_ranks(adopted_values.values()) if verdict=='已通过' else {}
            coverage.append({'league':'ESP','season':ss,'metric':k,'status':verdict,'actual_entities':len(universe),
              'expected_entities':e.get('expected_entities',teams_size if k.startswith('team_') else ''),
              'checked_entities':e.get('checked',0),'comparable_entities':e.get('compared',0),'matched_entities':e.get('equal',0),
              'matched_games':e.get('games',0),'expected_games':expected_games,
              'reason':reason,
              'source':e.get('source','')})
            for i in sorted(universe,key=lambda ident:(-adopted_values[ident],ident)):
                _,teamset = universe[i]
                original_value = normalized_values[i]
                value = adopted_values[i]
                p=k.startswith('player_')
                lab=dict(labels[i] if p else alias_book[i])
                marker=lab.pop('focus','')
                if p:
                    lab['name_team_ids'] = team_ids(';'.join(sorted(player_teams[y,lab['name_project_id']])))
                entry={'league':'ESP','season':ss,'metric':k,'metric_name':CHINESE[k],'entity_id':i if p else 'tm-club:'+i,
                       'entity':raw['players'][i]['name'] if p else current[i][1],
                       'value':value,'unit':'percent' if k=='team_possession' else 'count','rank':rank.get(value,''),
                       'team_ids':team_ids(teamset),'status':verdict,'method':e['method'],'source':e['source'],
                       'scope':reason+(f'；该队 {scopes[y,k][i]}' if i in scopes.get((y,k),{}) else ''),
                       'match_count':e.get('entity_games',{}).get(i, e['games'] or ''), 'league_name_zh':'西甲',**lab}
                if i in e.get('entity_sources',{}):
                    entry['source'] = e['entity_sources'][i]
                if k=='player_key_passes' and key_pass_checks and e.get('provider')=='Opta／Pannadata':
                    entry.update(method='创造机会 totalAttAssist 减同一球员同一场的助攻 goalAssist',
                                 reference='https://www.statsperform.com/opta-event-definitions/')
                if control := controls.get((y,k,i)):
                    entry.update(status='已通过',source=control['证据链接'],
                        reference=e['source'],method=f"{entry['method']}；{control['证据类型']}整季对照",
                        scope='该球员整季总值已核。'+('整榜覆盖仍为部分核验。' if verdict!='已通过' else ''),
                        match_count='')
                    control_results.append({**control,'球员中文名':lab['player_name_zh'],'原始覆盖范围':e['reason'],
                        '原始记录值':original_value,'原始记录来源':e['source'],'最终采用值':value,'名次':entry['rank'],
                        '对照结果':'一致' if original_value==value else '采用整季证据'})
                (players if p else clubs).append(entry)
                if marker:
                    records=obs[y,k,i]
                    focus.append({'赛季':ss,'指标':CHINESE[k],'指标代码':k,'球员编号':i,'球员中文名':lab['player_name_zh'],
                     '项目球员编号':lab['name_project_id'],'归属球队编号':entry['team_ids'],'采用值':value,
                     '名次':entry['rank'],'状态':entry['status'],'名称依据':lab['name_evidence'],
                     '逐场贡献记录数':sum(bool(r['比赛编号']) for r in records),'身份依据':raw['players'][i]['source'],
                     '采用来源':entry['source'],'同榜可比来源核验数':e['compared']})
    apply_spanish_scorer_review(prepared, players, coverage, focus, raw['players'])
    assert len(coverage)==95*11
    versions = [p for p in prepared.iterdir() if p.is_file() and p.name in {
        '赛季实体与最终表.json.gz','逐场赛果与对照.csv','赛果更正.csv','技术指标原始汇总.csv.gz',
        '技术来源对照.csv.gz','逐场技术贡献.csv.gz','原始来源与快照.zip','来源取数记录.csv',
        '赛前资料哈希.csv',source_evidence,'名将官网快照.zip',key_pass_evidence,
        '1979-1980终表复核.csv','西甲官方1979-1980终表页.pdf',affiliation_evidence,
        '终审积分榜来源对照.csv','终审终表来源快照.zip','本轮缺口补查结果.csv','缺口补查原始证据.zip',
        'StatsBomb比赛对照.csv','StatsBomb指标事件复算.csv.gz','补查来源与边界.md',
        SPANISH_SCORER_REVIEW, SPANISH_SCORER_COVERAGE, SPANISH_SCORER_SNAPSHOT,
        SPANISH_ROSTER, SPANISH_INTAKE_REVIEW, SPANISH_INTAKE_EVIDENCE}]
    seasons = [{'赛季':f'{y}/{y+1}','状态':'正式赛季' if y in expected else '未举办' if y<2026 else '已有赛季边界',
       '比赛数':sum(game.get('比赛状态')!='行政判负未举行' for game in fixtures[y]),
       '赛制依据':raw.get('table_overrides',{}).get(f'{y}:118067',ES_TABLE+str(y)) if y==1979 else
                    ES_1986_TABLE if y==1986 else ES_HISTORICAL if y<1939 else ES_TABLE+str(y)}
       for y in range(1928,2027)]
    has_gap_supplement = (prepared/'补查来源与边界.md').is_file()
    gaps=[{'赛季':r['season'],'指标':CHINESE[r['metric']],'指标代码':r['metric'],
           '已查入口':('Transfermarkt 赛季榜和助攻合计榜；11footy 历史比赛与球员赛季表；Opta／Pannadata；LaLiga；BDFutbol；西班牙语历史档案'),
           '原因':r['reason'],
           '本轮补查记录':'见《补查来源与边界.md》' if has_gap_supplement else ''} for r in coverage if r['status']=='未取得']
    with tempfile.TemporaryDirectory(prefix='.正在整理西甲-',dir=root) as temp:
        temp=Path(temp)
        teacher=temp/'当前交付';audit=temp/AUDIT
        teacher.mkdir();audit.mkdir()
        for p in versions:
            try:link(p,audit/p.name)
            except OSError:shutil.copy2(p,audit/p.name)
        for filename,rows in zip(('球队积分榜.csv','球队统计榜.csv','球员统计榜.csv'),(standings,clubs,players)):
            headings=leaderboard_columns(filename)
            formatted=[{headings[k]:v for k,v in r.items()} for r in rows]
            write_compact_csv(teacher/SPANISH_ATTACHMENTS[filename],formatted,('联赛代码','联赛中文名','赛季'))
        for name,rows in [('赛季清单.csv',seasons),('覆盖矩阵.csv',coverage),('完全未取得的项目.csv',gaps),
                          ('积分和比分复算.csv',base_checks),('同分名次复核.csv',ties),('重点球员三轮核验.csv',focus)]:
            write_compact_csv(audit/name,rows)
        if control_results:
            write_compact_csv(audit/'名将赛季总值复核.csv',control_results)
        previous=spanish_previous_comparison(standings,clubs,players)
        if previous:
            write_compact_csv(audit/'旧西甲样板比对.csv',previous)
        elif (prepared/'旧西甲样板比对.csv').is_file():
            shutil.copy2(prepared/'旧西甲样板比对.csv',audit/'旧西甲样板比对.csv')
        verify_spanish_rows(teacher,audit)
        if (audit/SPANISH_ROSTER).is_file():
            from zipfile import ZIP_DEFLATED, ZipFile

            with ZipFile(audit/SPANISH_BROAD_ARCHIVE,'w',ZIP_DEFLATED) as archive_file:
                for filename in ('球队统计榜.csv','球员统计榜.csv'):
                    path = teacher/SPANISH_ATTACHMENTS[filename]
                    archive_file.write(path,path.name)
            final_clubs, final_players, intake_scope = filter_spanish_intake(audit,clubs,players,coverage)
            for filename,rows in (('球队统计榜.csv',final_clubs),('球员统计榜.csv',final_players)):
                headings = leaderboard_columns(filename)
                write_compact_csv(teacher/SPANISH_ATTACHMENTS[filename],
                                  [{headings[k]:v for k,v in r.items()} for r in rows],
                                  ('联赛代码','联赛中文名','赛季'))
            write_compact_csv(audit/SPANISH_INTAKE_SCOPE,intake_scope)
            verify_spanish_intake(teacher,audit)
            tests=spanish_intake_acceptance(teacher,audit)
            summary=spanish_intake_report(teacher,audit,standings,final_clubs,final_players,tests)
        else:
            tests=spanish_acceptance(teacher,audit)
            summary=spanish_report(teacher,coverage,standings,clubs,players,matches,focus,labels,tests,corrections,
                                   control_results,key_pass_checks,sum(bool(v) for v in key_pass_deductions.values()),
                                   added_affiliations,audit)
        write_compact_csv(audit/'中文问句实测.csv',tests)
        teacher_hashes={p.name:checksum(p) for p in teacher.iterdir()}
        audit_hashes={p.name:checksum(p) for p in audit.iterdir()}
        (audit/'批次清单.json').write_text(json.dumps({'league':'ESP','batch':now().isoformat(),
           'teacher_outputs':teacher_hashes,'outputs':audit_hashes},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if not check_only:
            def validate():
                verify_files(root/'当前交付',teacher_hashes)
                verify_files(root/AUDIT,audit_hashes)
            with publication_lock(ROOT):
                if batch_revision(target)!=revision:raise ValueError('西甲交付生成期间批次已更新')
                replace_delivery_views(root,teacher,audit,validate)
        print(json.dumps(summary,ensure_ascii=False),flush=True)


def spanish_intake_report(teacher, audit, standings, clubs, players, tests):
    review = csv_rows(audit/SPANISH_INTAKE_REVIEW, canonical=False)
    roster = csv_rows(audit/SPANISH_ROSTER, canonical=False)
    scopes = csv_rows(audit/SPANISH_INTAKE_SCOPE, canonical=False)
    names = len({r['entity_id'] for r in players})
    expected_seasons = len({(r['赛季'],r['球员编号']) for r in review})
    included_seasons = len({(r['season'],r['entity_id']) for r in players})
    rank_count = sum(bool(r['rank']) for r in players)
    changes = [r for r in review if r['核验状态']=='已通过' and r['旧值'] not in ('',r['采用值'])]
    team_counts = Counter(r['metric'] for r in clubs)
    team_seasons = Counter(metric for _,metric in {(r['season'],r['metric']) for r in clubs})
    result = dict(名单=len(roster),入库人数=names,入库球员赛季=included_seasons,
                  应核球员赛季=expected_seasons,球员统计=len(players),已有名次=rank_count,
                  球队积分=len(standings),球队统计=len(clubs),中文问句=len(tests))
    lines = [
        '# 咪咕体育西甲入库验收',
        '',
        '范围为 1928/1929 至 2025/2026 的 95 个正式赛季。球队积分和球队进球覆盖全部赛季。',
        f'50 人优先名单中，{names} 人有可入库的整季数据，覆盖 {included_seasons}/{expected_seasons} 个球员赛季。'
        f'球员统计共 {len(players)} 条，其中 {rank_count} 条有全联赛名次。',
        '名单依据为公开中国球迷调查、中文媒体报道和赛事或俱乐部档案。检查了本地 2026-10-28 的 10 条去重脱敏样本，明确西甲问句为 0 条。名单是本项目的优先收录名单。',
        f'[选人依据](../审核资料/{SPANISH_ROSTER}) · [逐人逐季复核](../审核资料/{SPANISH_INTAKE_REVIEW})',
        '',
        '| 球员指标 | 应核 | 通过 | 待核或未取得 | 不适用 | 名次已核 |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    from zipfile import ZipFile

    with ZipFile(audit/SPANISH_INTAKE_EVIDENCE) as evidence:
        if SPANISH_SUPPLEMENT_SUMMARY in evidence.namelist():
            summary = json.loads(evidence.read(SPANISH_SUPPLEMENT_SUMMARY))
            added = summary['本轮新增']
            lines[5:5] = [
                '本轮补齐此前缺失的 '+str(added.get('player_goals',0))+' 条整季进球。'
                '球员进球与其余统计的新增及证据见逐人逐季复核表。',
                '新增球队扑救按 Understat 逐场扑救事件统计。来源之间有差异时保留此前已通过的整季球队值。'
            ]
            if added_boards := summary.get('球队StatMuse新增'):
                lines.insert(7,f'另以 StatMuse 补齐 {len(added_boards)} 张整季球队统计榜。控球率按源站公布精度并列。')
    for metric,label in CHINESE.items():
        if not metric.startswith('player_'):
            continue
        status = Counter(r['核验状态'] for r in review if r['指标代码']==metric)
        applicable = sum(status.values())-status['不适用']
        ranks = sum(bool(r['rank']) for r in players if r['metric']==metric)
        lines.append(f"| {label} | {applicable} | {status['已通过']} | "
                     f"{applicable-status['已通过']} | {status['不适用']} | {ranks} |")
    lines.extend(['','应核分母按实际参赛赛季计算，扑救采用门将统计口径。',
                  f'有 {len(changes)} 条本次采用值与旧表原值不同。明细保留旧值、原统计状态、采用值与依据。旧值可能来自部分场次。',
                  '来源缺口集中在早期扑救、助攻、射正及关键传球。逐条复核表保留已查来源、正值、真实零值和未解决差异。',
                  '', '## 球队与查询验收', '',
                  f'球队积分 {len(standings)} 条。球队统计 {len(clubs)} 条，其中球队进球 {sum(r["metric"]=="team_goals" for r in clubs)} 条。',
                  '技术统计通过情况为'+'、'.join(f'{CHINESE[m]} {team_seasons[m]} 季 {team_counts[m]} 条' for m in ('team_saves','team_possession','team_successful_interceptions','team_successful_clearances'))+'。',
                  '原全量覆盖矩阵记录历史核验范围，入库榜单范围表记录当前可回答的全联赛名次区间。',
                  f'中文问句实跑通过 {len(tests)}/{len(tests)}。个人进球与名次独立核实，只有正式表覆盖完整的联赛名次区间才可回答前 N 名。',
                  f'[入库榜单范围](../审核资料/{SPANISH_INTAKE_SCOPE}) · [来源快照](../审核资料/{SPANISH_INTAKE_EVIDENCE}) · [中文问句实测](../审核资料/中文问句实测.csv)',
                  '', '## 可发给老师的汇报', '',
                  f'老师，西甲已按 50 位常问球员收口，{names} 位有可入库的数据，共核实 {len(players)} 条整季统计，'
                  f'其中 {rank_count} 条同时确认了联赛名次。待核记录都放在审核资料里。球队积分和球队进球仍覆盖全部 95 个赛季。',
                  ''])
    (teacher/SPANISH_ATTACHMENTS['验收报告.md']).write_text('\n'.join(lines),encoding='utf-8')
    return result


def spanish_report(teacher,coverage,standings,clubs,players,matches,focus,labels,tests,corrections,
                   control_results,key_pass_checks,key_pass_changes,added_affiliations,audit):
    buckets=Counter(r['status'] for r in coverage)
    name_types=Counter(r['name_status'] for r in labels.values())
    focus_ids={r['项目球员编号'] for r in focus}
    focus_replayed=sum(r['逐场贡献记录数']>0 for r in focus)
    relegated=sum(r['outcome']=='降级' for r in standings)
    played = [match for match in matches if match.get('比赛状态')!='行政判负未举行']
    counts={'season_count':95,'match_count':len(played),'administrative_count':len(matches)-len(played),
            'comparison_games':sum(bool(m['辅助来源']) for m in played),
            'rows':(len(standings),len(clubs),len(players)),'status':dict(buckets),'focus_rows':len(focus),
            'focus_players':len(focus_ids),'test_count':len(tests),'name_identities':len(labels),'names':dict(name_types)}
    body=['# 咪咕体育西甲历史榜单验收','',
          f"核查 1928/1929 至 2025/2026 的 95 个正式赛季，入账 {len(played):,} 场实赛，"
          f"另有 {counts['administrative_count']} 场未举行但有赛果裁定。实赛中 {counts['comparison_games']:,} 场有第二入口的同比分证据。"
          "共享上游或上游不明的对照单列。",
          f"积分榜 {len(standings):,} 条，球队统计榜 {len(clubs):,} 条，球员统计榜 {len(players):,} 条。"
          f"1,045 个赛季指标中，{buckets['已通过']} 项通过，{buckets['部分核验']} 项部分核验，{buckets['未取得']} 项未取得。", '',
          ]
    final_table_checks = audit/'终审积分榜来源对照.csv'
    if final_table_checks.is_file():
        reviewed = csv_rows(final_table_checks,canonical=False)
        updated = sum(r['是否更新']=='1' for r in reviewed)
        ranks_changed = sum(r['原数据'].split(';')[0]!=r['采用数据'].split(';')[0] for r in reviewed)
        repaired_games = sum('恢复比赛原比分' in r['原因'] for r in corrections)
        body.extend(['## 终审结论','',
            f'对照 RSSSF 历史终表的全部 {len(reviewed):,} 条球队记录，再以西甲年报和逐场证据复查差异。'
            f'更新 {updated} 条积分榜记录，其中 {ranks_changed} 条涉及名次。复查采用比分并恢复 {repaired_games} 场原比分。'
            '1986/1987 赛季按第二阶段分组终榜排位。',
            '[终审积分榜来源对照](../审核资料/终审积分榜来源对照.csv) · [终审来源快照](../审核资料/终审终表来源快照.zip)',
            ''])
    supplement = audit/'本轮缺口补查结果.csv'
    if supplement.is_file():
        added = csv_rows(supplement,canonical=False)
        latest = [row for row in added if row.get('补查轮次')=='再次补查']
        scope = f'累计补入 {len(added)} 个原先未取得的赛季指标'
        if latest:
            scope += f'，其中最近一轮补入 {len(latest)} 项及 {sum(int(r["取得实体数"]) for r in latest)} 条实体记录'
        body.extend(['## 历史缺口补查','',
            scope+'。补入的样本及单个实体季表标为「部分核验」，写明实际覆盖。',
            '逐场事件、赛果对照、历史战报及可核对的季表摘录一并留档。',
            '[补查结果](../审核资料/本轮缺口补查结果.csv) · [来源与检索边界](../审核资料/补查来源与边界.md)',
            ''])
    body.extend(['| 指标 | 已通过 | 部分核验 | 未取得 | 实取实体行 | 同覆盖范围对照一致／可比 |',
                 '|---|---:|---:|---:|---:|---:|'])
    for k,label in CHINESE.items():
        rows=[r for r in coverage if r['metric']==k]
        b=Counter(r['status'] for r in rows)
        body.append(f"| {label} | {b['已通过']} | {b['部分核验']} | {b['未取得']} | {sum(r['actual_entities'] for r in rows):,} | {sum(r['matched_entities'] for r in rows):,}/{sum(r['comparable_entities'] for r in rows):,} |")
    pending_boards = [r for r in coverage if '两来源同场对照有' in r['reason']]
    if pending_boards:
        pending_differences = sum(r['comparable_entities']-r['matched_entities'] for r in pending_boards)
        body.extend(['',
            f'终审复查了来源一致性。{len(pending_boards)} 张完整取数的技术榜有 {pending_differences} 项同场实体对照差异，'
            '主来源值继续随表保留，整榜标为「部分核验」。已取得整季外部证据的单人值仍可按姓名查询。',
            '[技术来源对照](../审核资料/技术来源对照.csv.gz)'])
    if control_results:
        matching = sum(r['对照结果']=='一致' for r in control_results)
        body.extend(['','## 名将整季总值复核','',
            f'既有名将复核对照 {len(control_results)} 条有完整赛季外部证据的球员值，旧记录值相同 {matching} 条，更新 {len(control_results)-matching} 条。'
            '逐场汇总原值和覆盖仍可在审核资料复算。对已确认的单个球员总值，按姓名可查整季值。',
            '[赛季总值复核明细](../审核资料/名将赛季总值复核.csv) · [来源快照及保存状态](../审核资料/名将官网快照.zip)',
            '',
            '| 球员 | 赛季 | 指标 | 原覆盖值 | 整季采用值 |',
            '|---|---|---|---:|---:|'])
        for row in control_results:
            if row['对照结果']!='一致':
                body.append(f"| {row['球员中文名']} | {row['赛季']} | {CHINESE[row['指标代码']]} | "
                            f"{row['原始记录值']} | {row['最终采用值']} |")
    if (audit/SPANISH_SCORER_REVIEW).is_file():
        detail = csv_rows(audit/SPANISH_SCORER_REVIEW, canonical=False)
        identified = [r for r in detail if r['球员编号']]
        confirmed = [r for r in identified if r['采用值']]
        ranked = sum(bool(r['确认名次']) for r in confirmed)
        changed = sum(bool(r['旧值']) and r['旧值']!=r['采用值'] for r in confirmed)
        named = [r for r in identified if '国内常问' in r['纳入依据']]
        season_review = csv_rows(audit/SPANISH_SCORER_COVERAGE, canonical=False)
        top_ten = sum(int(r['已核连续名次截止'])>=10 for r in season_review)
        body.extend(['','## 头部射手专项复核','',
            f"检查 95 季前十及并列候选，并复查 {len({r['球员编号'] for r in named})} 位国内常问球员的 {len(named)} 条球员赛季记录。",
            f'已识别候选涉及 {len({r["球员编号"] for r in identified}):,} 名球员和 {len(identified):,} 条球员赛季记录。'
            f'确认整季进球 {len(confirmed):,} 条、确认名次 {ranked:,} 条、更正既有进球 {changed:,} 条，'
            f'另有 {len(detail)-len(identified):,} 条外部候选的身份待匹配。',
            f"恒定按进球数并列跳号。有 {top_ten} 季确认前十及并列边界。"
            f"国内常问名单确认进球 {sum(bool(r['采用值']) for r in named)}/{len(named)} 条。"
            "对照来源的上游关系不明时，证据按公开入口记录。同源逐场复算和独立证据分别记载。",
            '证据不足的记录在明细逐条说明。名单或范围只覆盖部分名次时，中文查询只开放已经确认的名次范围。',
            f'[逐条复核](../审核资料/{SPANISH_SCORER_REVIEW}) · [逐季前十覆盖](../审核资料/{SPANISH_SCORER_COVERAGE}) · '
            f'[来源快照](../审核资料/{SPANISH_SCORER_SNAPSHOT})'])
        teacher_scorers = (
            f"老师，西甲本轮把 95 季射手榜前十及并列候选作为重点，也复核了常问球员的全部参赛赛季。"
            f"常问名单 {len(named)} 条球员赛季记录中，{sum(bool(r['采用值']) for r in named)} 条整季进球已核实。"
            f"目前有 {top_ten} 季的前十和并列边界已确认。"
            "证据不足的赛季已在明细标出，个人进球数和联赛名次分别核验。"
        )
    else:
        teacher_scorers = ''
    if key_pass_checks:
        body.extend(['','## 关键传球口径更正','',
            f'按 Opta 定义，从同一球员同一场比赛的创造机会中减去助攻。复算 {key_pass_checks:,} 条逐场球员记录，'
            f'更正 {key_pass_changes:,} 条球员赛季值，并重排覆盖完整的榜单。'
            '例如，梅西 2018/2019 的 92 次创造机会包含 13 次助攻，因此是 79 次关键传球。',
            '[Opta 事件定义](https://www.statsperform.com/opta-event-definitions/) · [逐场口径复算](../审核资料/关键传球逐场口径复算.csv.gz)'])
    body.extend([
        '', '## 赛果、赛制和来源', '',
        '胜场积分以当季规则计算。历史多阶段赛季按比赛阶段留档，1986/1987 计入正式第二阶段。同分组保留终榜名次与直接对阵复算值。'
        '历史档案差异逐队保留原值、采用值和复核理由。积分榜和球队进球榜的每支球队均与逐场赛果复算相符。',
        f' [西班牙足协历史资料]({ES_HISTORICAL}) · [LaLiga 1986/1987 历史表]({ES_1986_TABLE})',
        f"比分与终表共记录 {len(corrections)} 条更正或补录，其中 1969/1970 至 1971/1972 的 6 条终表进失球依据 LaLiga 历史档案更新。"
        " [赛果更正明细](../审核资料/赛果更正.csv) · [LaLiga 历史表第 71 页](https://assets.laliga.com/assets/2019/12/17/originals/9a0f7782c1b200e81776eeb7be0ee540.pdf#page=71)",
        f"赛季结果记录 95 个冠军和 {relegated} 条获终表降级标注及次季参赛名单支持的降级记录。其他升降级结果仍留空。"
        " [赛季结果核对](../审核资料/积分和比分复算.csv)",
        ('1979/1980 终表采用西甲官方年报。马拉加与阿尔梅里亚各实赛 33 场，弃赛计入胜负和积分。'
         '两队进失球按实赛计。官方终表保留萨拉曼卡第 9 名、34 分。萨拉戈萨负场栏的印刷值与场次相矛盾，按逐场复算采用 14 负。'
         ' [官方年报页](../审核资料/西甲官方1979-1980终表页.pdf) · [逐队复核](../审核资料/1979-1980终表复核.csv) · '
         '[马拉加俱乐部档案](https://www.malagacf.com/noticias/el-partido-de-domingo) · [申诉结果报道](https://elpais.com/diario/1997/06/22/deportes/866930402_850215.html)'
         if counts['administrative_count'] else '1979/1980 的马拉加赛果涉及弃赛判负和纪律裁决，该季积分与球队进球榜为部分核验。'),
        '',
        '逐场取得的球队控球率按正式场次等权平均，使用历史研究的记录另注明聚合公式。关键传球按 Opta 未进球射门前的最后一传，助攻单列。部分赛季技术统计仅覆盖已对齐场次或赛季榜中实际取得的球员，名次留空。',
        '同一来源内部复算和跨来源对照分开记。历史进球分项完整性未获独立逐球证明的 Transfermarkt 榜保留部分核验。',
        ' [Opta 口径](https://theanalyst.com/articles/opta-football-stats-definitions) · [Opta 数据归档](https://github.com/peteowen1/pannadata/releases/tag/opta-latest) · [11footy 来源与字段](https://github.com/fm-devlab/11footy-dataset)',
        '',
        '采用 11footy 的技术记录在表中逐项标明出处。该版本原始数据的归档许可标识为 CC BY-NC 4.0。',
        '',
        '## 中英文名称与实测', '',
        f"球员中文名填充 {sum(bool(r['player_name_zh']) for r in labels.values())}/{len(labels)} 个当前来源实体编号。"
        f"其中官方中文译名 {name_types['官方中文译名']}，公开中文译名 {name_types['公开中文译名']}，音译补充 {name_types['音译补充']}。"
        "逐行核对译名与实体键的关联。历史音译仍以证据列原文为依据，按实际完成的身份对照范围解读译名结果。",
        f"重点球员按常见问法和历史榜单选取，覆盖 {len(focus_ids)} 个入表编号、{len(focus)} 条赛季指标。逐场贡献、采用来源和译名依据留档。",
        f"其中 {focus_replayed} 条可以从保留的逐场贡献复算。其他重点记录按原来源发布范围核对。英文写法列保留英文数据源的显示名，原名及有依据的别名也随表保存。",
        f"西甲实跑中文查询 {len(tests)}/{len(tests)}。1936/1937 至 1938/1939 停办。2026/2027 未取得咪咕本地副本，仅实测范围提示。",
        '',
        '## 复核文件', '',
        '- [覆盖矩阵](../审核资料/覆盖矩阵.csv) · [完全未取得](../审核资料/完全未取得的项目.csv) · [来源取数](../审核资料/来源取数记录.csv)',
        '- [积分与比分复算](../审核资料/积分和比分复算.csv) · [同分名次](../审核资料/同分名次复核.csv) · [重点球员](../审核资料/重点球员三轮核验.csv) · [中文问句](../审核资料/中文问句实测.csv) · [2017/2018 原始样板比对](../审核资料/旧西甲样板比对.csv)',
        '', '从项目根目录运行 `python3 scripts/historical_delivery.py --laliga --check-only` 复算，运行 `python3 scripts/verify_delivery.py --laliga` 校验已发布文件，运行 `python3 scripts/query.py "2018/19 西甲武磊进球"` 查询。',
        '',
        '## 可发给老师的汇报', '',
        f"老师，西甲已按全范围核查 95 个正式赛季并独立整理成三张表。本轮核查 {len(played):,} 场实赛，"
        f"1,045 项中 {buckets['已通过']} 项达到验收口径，{buckets['部分核验']} 项有部分数据，"
        f"{buckets['未取得']} 项查过仍没有可入表记录。表内保留了中英文名称、来源和取数范围，完全缺口另外列了一张清单。",
        '',
    ])
    if added_affiliations:
        index = body.index('## 复核文件')
        body[index:index] = [
            f'基于逐场出场记录补录 {added_affiliations} 条赛季球队归属。统计贡献归属与已核出场球队分列。'
            '格列兹曼 2021/2022 曾代表巴萨和马竞出场，查询某队分项时会提示所需范围。'
            '[出场球队核对](../审核资料/赛季球员出场球队复核.csv)',
            '',
        ]
    if teacher_scorers:
        body[body.index('## 可发给老师的汇报')+2:]=[teacher_scorers,'']
    (teacher/SPANISH_ATTACHMENTS['验收报告.md']).write_text('\n'.join(body),encoding='utf-8')
    return counts


def italian_intake_report(teacher, audit, totals, tests):
    summary = {r['指标代码']: r for r in csv_rows(audit / '入库汇总.csv', canonical=False)}
    review = csv_rows(audit / ITALIAN_REVIEW, canonical=False)
    cohort = csv_rows(audit / ITALIAN_ROSTER, canonical=False)
    coverage = csv_rows(audit / '覆盖矩阵.csv')
    players = csv_rows(teacher / ITALIAN_ATTACHMENTS['球员统计榜.csv'])
    goals = [row for row in players if row['metric']=='player_goals']
    goal_target = int(summary['player_goals']['应核'])
    goal_ranks = sum(bool(row.get('rank')) for row in goals)
    blanks = [row for row in review if row['指标代码']=='player_goals' and row['核验状态']!='已通过']
    zero = sum(row['value']=='0' for row in goals)
    technical = len(players)-len(goals)
    replayed_goals = sum(bool(row.get('进球逐场复算快照')) for row in review)
    conflicts = sum(row['核验状态']=='存在冲突' for row in review)
    unavailable = sum(row['核验状态']=='未取得' for row in review)
    partial = Counter(row['指标代码'] for row in review if row['核验状态']=='部分核验')
    by_name = Counter(p['译名状态'] for p in cohort)
    current_players = len({row['entity_id'] for row in players})
    playoffs = totals['playoffs']
    pending = Counter(row['指标代码'] for row in review if row['核验状态']=='存在冲突')
    not_found = Counter(row['指标代码'] for row in review if row['核验状态']=='未取得')
    prior = csv_rows(audit / '2017-2018旧样板对照.csv',canonical=False)
    prior_passed = Counter('standings' if row['表']=='球队积分榜.csv' else 'team_goals'
                           for row in prior if row['对照状态']=='全字段一致')
    lines = [
        '# 意甲历史数据验收报告', '',
        f'**进球整季值已核实 {len(goals)}/{goal_target} 条。** 固定名单 {len(cohort)} 人，实际入库 {current_players} 人。'
        f'其中 {zero} 条为零进球，{goal_ranks} 条确认了全联赛名次。其余已核进球记录可查数值，名次留空。', '',
        f'交付覆盖 1929/30 至 2025/26 的 {totals["seasons"]} 个已完赛赛季，其中 94 个常规赛季及 1945/46 过渡赛季。'
        f'复算 {totals["fixtures"]-playoffs:,} 场常规或分组赛并单列 {playoffs} 场附加赛。核查矩阵 {totals["checks"]:,} 项。'
        f'三张表合计 {totals["rows"]:,} 条，球员表除进球外另收录 {technical} 条已核技术统计。', '',
        '以咪咕本地脱敏验收样本中的 10 条问句作盘点，只有 2 条涉及意甲，样本不足以建立球员热度排行。'
        '本批采用中文足球报道、意甲代表性、活跃年代和中文问法确定固定 50 人。选人依据和逐季出场在审核资料中。', '',
        '## 入库范围', '',
        '| 指标 | 应核记录 | 通过 | 较旧样板新增 | 待裁定 | 部分核验 | 未取得 | 不适用 | 全覆盖赛季 |', '|---|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    full_audit = audit / '全量复核结果.json'
    if full_audit.is_file():
        result = json.loads(full_audit.read_bytes())
        lines[4:4] = [
            '本次重开三张正式表，对照历史原始赛历、逐场统计和赛季快照复核。'
            f'档案补列 {result["新增附加赛"]} 场附加赛，保级及欧战资格结果均单列，'
            '点球大战单列计分，常规积分和进球采用原统计范围。', '',
            '托蒂 2008/09 修正为 24 次出场，保留整季 13 球和 4 助攻。'
            '35 次射正仅覆盖已取到的 23 场，移至审核资料。'
            'C 罗 2018/19 的 8 次助攻并列第 5 已重新对照对应的全联赛榜。', '',
        ]
        if (audit / '全量复核明细.csv').is_file():
            lines[4:4] = [
                f'本轮逐条对照 {result["对照明细条数"]:,} 条正式记录，'
                f'逐条重查 {result["球员名次逐条复核"]} 个已填写的球员联赛名次。'
                '每条的核验方法及对应来源见《全量复核明细.csv》。', '',
            ]
        if goals_review := result.get('进球专项复核'):
            lines[4:4] = [
                f'进球专项复核对照 {goals_review["球员整季进球"]} 条球员赛季总值和 '
                f'{goals_review["球员进球名次"]} 条已填写的全联赛进球名次。'
                f'另用逐场比分重算 {goals_review["球队进球"]:,} 条球队进球，'
                f'从出场记录复算 {goals_review["球员逐场重算"]} 条球员数据，'
                f'用历季射手王档案对照 {goals_review["赛季最高值对照"]} 个常规赛季的最高值。', '',
                '普拉蒂尼 1982/83 的联赛进球由 18 修正为 16，补入联赛第 1。'
                '尤文对国米一场的场上比分是 3 比 3，最终判尤文 0 比 2 负，'
                '该场的两个普拉蒂尼进球按裁决从正式榜中扣除。'
                '球队积分和进球原已采用裁定比分。', '',
            ]
    supplemental = audit / '补查结果.json'
    if supplemental.is_file() and not full_audit.is_file():
        revision = json.loads(supplemental.read_bytes())
        inserted = sum(revision['补入统计'].values())
        amendments = revision['采用值更新'].get('player_goals',0)
        lines[4:4] = [
            f'本轮用新增来源对照了 {revision["复核进球记录"]} 条既有整季进球，'
            f'更正 {amendments} 条进球数，并补证 {revision["新增名次"]} 条全联赛名次。'
            f'另补入 {inserted} 条技术统计，其中 {revision["球队范围核对"]} 条来自逐队核对的完整球队榜。', '',
            '梅阿查 1930/31 采用国际米兰档案的 24 球，1934/35 采用俱乐部档案和 RSSSF 逐季球员表的 19 球。'
            '旧值和对照差异保存在审核资料。C 罗 2020/21 助攻采用 Opta 的 3 次，射正采用整季榜相互印证的 69 次。', '',
        ]
    for key,item in summary.items():
        not_obtained = not_found[key] if key.startswith('player_') else int(item['待核'])
        new_count = int(item['通过'])-prior_passed[key]
        lines.append(f'| {CHINESE[key]} | {item["应核"]} | {item["通过"]} | {new_count} | {pending[key]} | '
                     f'{partial[key]} | {not_obtained} | {item["不适用"]} | {item["通过赛季数"]} |')
    lines += [
        '', '球员指标的应核记录按该球员实际意甲出场赛季统计，门将扑救只计算入选门将。'
        '球队数量按赛事阶段计算，过渡赛季各阶段分别计数。全覆盖赛季字段表示覆盖当年固定名单中适用该指标的球员或该阶段的全部球队。', '',
        f'2017/18 旧样板对照 {len(prior)} 条，其中 {sum(prior_passed.values())} 条字段一致。'
        f'球员技术统计还有 {conflicts} 条来源差异待裁定，{sum(partial.values())} 条只取到部分记录，{unavailable} 条未取得可采用的整季值。逐人逐季见审核资料。', '',
        '### 整季进球核查结果', '',
    ]
    if blanks:
        for row in blanks:
            lines.append(f'- {row["球员中文名"]} · {row["赛季"]}。{row["核验方法"]}')
    else:
        lines.append('固定名单已确认的实际参赛赛季均取得可采用的整季进球总数。全联赛名次仍以各赛季的排位证据为准。')
    lines += ['', '### 已通过的球队技术统计赛季', '']
    for metric_name in ('team_saves','team_possession','team_successful_interceptions','team_successful_clearances'):
        compliant = [r['season'] for r in coverage if r['metric']==metric_name and r['status']=='已通过']
        lines.append(f'- {CHINESE[metric_name]}共 {summary[metric_name]["通过"]} 条，覆盖 {len(compliant)} 季。{"、".join(compliant) or "暂无整季"}。')
    details = Counter(row['核验方法'] for row in review if row['核验状态']=='已通过' and row['指标代码']=='player_goals')
    lines += ['', '## 核验方法和历史裁定', '',
        '- 球队积分、进失球逐场重算并与季末档案终表核对。1945/46 保留北区、中南区及全国决赛。'
        '附加赛单列，2022/23 尤文最终扣 10 分。2004/05 查询冠军返回未授予，2005/06 采用官方最终冠军。'
        '三分制从 1994/95 起计算。历史行政结果及源表差异保留原始证据。',
        '- 球员整季总值从专业历史逐季表、官方或专题档案、完整事件记录取得。赛季中转会按全季合计。'
        f'其中 {replayed_goals} 条进球值另有逐场出场与进球复算。审核明细保留官方入口、比赛复算、跨站对照与直接历史季末值，'
        '上游独立性无法确认的资料作为旁证。',
        '- 关键传球按未进球射门前的最后一传统计。球队拦截和解围按普通事件次数。'
        '缺少完整赛季证据的部分留在审核资料。已核技术统计保留供应商及口径，跨来源的同名指标需先核对定义。'
        '11footy 原始归档标注 CC BY-NC 4.0，来源记录保留了对应版本与许可标识。',
        '', '进球记录的主要核验标签及行数', '',
        *(f'- {method} · {count} 条' for method,count in sorted(details.items(),key=lambda item:-item[1])),
        '', '## 文件与查询', '',
        '- 《意甲球队积分榜.csv》《意甲球队统计榜.csv》《意甲球员统计榜.csv》与本报告为正式交付。'
        '数据使用中文列名和 UTF-8 BOM。球队、球员保留中文名、原文、别名和项目稳定编号。'
        f'名单译名分类为 {"、".join(f"{label} {count} 人" for label,count in sorted(by_name.items()))}，'
        '咪咕内部 ID 等待内部对照。',
        '- 在项目根目录运行 `python3 scripts/query.py "2018/19 C罗意甲进了多少球"`。'
        '运行 `python3 scripts/historical_delivery.py --serie-a --check-only` 可从审核留档重新生成并验收。'
        '运行 `python3 scripts/verify_delivery.py --serie-a` 重开正式文件，核查哈希、比分复算及查询。',
        f'- 实际执行 {len(tests)} 个中文查询断言，全部通过，覆盖已发布的全部个人整季统计值，'
        '以及冠军裁定、零进球、同名、转会、缺项、名单外与越界。结果为本地查询实测。',
        '- 审核资料含固定名单、逐人逐季复核、覆盖矩阵、逐场赛果、更正与差异、原始来源快照和批次哈希。'
        '逐人分队或逐场证据在快照中，分队查询仅在独立确认统计范围且查询入口支持时提供。',
        '', '## 可直接发给老师', '',
        f'老师，意甲历史数据已整理好。50 位重点球员的整季进球核了 {len(goals)}/{goal_target} 条，'
        f'其中 {goal_ranks} 条同时核实了全联赛名次。球队积分和进球覆盖了 {totals["seasons"]} 季。'
        f'其余球员指标补到了 {technical} 条整季可核记录。早期扑救、射正、关键传球及球队技术统计还缺完整证据，'
        '缺口已逐季列在审核资料，正式表里只保留通过的记录。', '',
    ]
    (teacher / ITALIAN_ATTACHMENTS['验收报告.md']).write_text('\n'.join(lines),encoding='utf-8')
    return {**totals,'cohort':len(cohort),'goal_target':goal_target,'goals':len(goals),'goal_ranks':goal_ranks,
            'lookup_tests':len(tests),'technical':technical}


def export_italian_history(source_dir=None, *, check_only=False):
    from verify_delivery import italian_acceptance, verify_italian_intake

    publish_cohort_history('意甲','ITA',ITALIAN_ATTACHMENTS,source_dir,check_only,
                           verify_italian_intake,italian_acceptance,italian_intake_report)


def export_german_history(source_dir=None, *, check_only=False):
    from functools import partial
    from sources import GERMAN_ATTACHMENTS
    from verify_delivery import german_acceptance, verify_cohort_intake

    publish_cohort_history('德甲','GER',GERMAN_ATTACHMENTS,source_dir,check_only,
                           partial(verify_cohort_intake,league='GER'),german_acceptance,german_intake_report)


def german_intake_report(teacher, audit, totals, tests):
    from sources import GERMAN_ATTACHMENTS, GERMAN_REVIEW, GERMAN_ROSTER

    cohort = csv_rows(audit / GERMAN_ROSTER, canonical=False)
    player_review = csv_rows(audit / GERMAN_REVIEW, canonical=False)
    matrix = csv_rows(audit / '覆盖矩阵.csv')
    table = csv_rows(teacher / GERMAN_ATTACHMENTS['球员统计榜.csv'])
    goals = [r for r in table if r['metric']=='player_goals']
    goal_target = sum(r['指标代码']=='player_goals' for r in player_review)
    goal_ranks = sum(bool(r.get('rank')) for r in goals)
    replayed = sum(r['指标代码']=='player_goals' and bool(r.get('进球逐场复算快照')) for r in player_review)
    audit_meta = json.loads((audit / '核验统计.json').read_bytes())
    details = csv_rows(audit / '入库汇总.csv',canonical=False)
    lines = [
        '# 德甲历史数据验收报告', '',
        f'**固定 {len(cohort)} 位球员，整季进球核实 {len(goals)}/{goal_target} 条。** '
        f'其中 {goal_ranks} 条确认全联赛名次，{replayed} 条另有完整出场逐场复算。'
        f'有 {sum(r["value"]=="0" for r in goals)} 条由德国足协的有出场整季记录确认零进球。', '',
        f'正式交付覆盖 1963/64 至 2025/26 的 {totals["seasons"]} 季。'
        f'常规联赛复算 {totals["fixtures"]-totals["playoffs"]:,} 场，历史附加赛和重赛资料见审核资料。'
        f'三张表共 {totals["rows"]:,} 条，其中积分 {totals["standings"]:,} 条、球队统计 {totals["teams"]:,} 条、球员统计 {totals["players"]:,} 条。', '',
        '## 覆盖与入库结果', '',
        '| 指标 | 应核 | 取得 | 已通过 | 部分核验 | 口径待确认 | 存在冲突 | 未取得 | 不适用 | 全通过赛季 |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for r in details:
        passed = sum(m['metric']==r['指标代码'] and m['status']=='已通过' and int(m['verified_entities'])>0 for m in matrix)
        counts = ' | '.join(str(r[k]) for k in ('应核','取得','已通过','部分核验','口径待确认','存在冲突','未取得','不适用'))
        lines.append(f'| {CHINESE[r["指标代码"]]} | {counts} | {passed} |')
    lines += [
        '', '球员分母按 50 人实际德甲出场赛季计算。球员扑救仅统计入选门将，球队技术指标分母按每季实际参赛球队计算。'
        '逐人逐季的未取得、部分核验及口径差异见审核资料。', '',
        '## 重点核验和剩余缺口', '',
        *[f'- {line}' for line in audit_meta['复核说明']], '',
        '球队技术统计的已通过赛季', '',
    ]
    for r in details:
        if r['指标代码'] in ('team_saves','team_possession','team_successful_interceptions','team_successful_clearances'):
            passed = [m['season'] for m in matrix if m['metric']==r['指标代码'] and m['status']=='已通过']
            lines.append(f'- {CHINESE[r["指标代码"]]}共 {r["已通过"]} 条。' + ('、'.join(passed) or '暂无整季通过') + '。')
    lines += [
        '', '## 中文查询与验收', '',
        f'- 本地实际执行 {len(tests):,} 项查询，全部通过。包含每条发布的球员整季进球、球队统计、并列范围和缺失状态。',
        '- 在根目录运行 `python3 scripts/query.py "1971/72 德甲盖德·穆勒进球"` 可验证球员整季进球及名次。'
        '运行 `python3 scripts/verify_delivery.py --bundesliga` 可重开正式文件并核验。'
        '运行 `python3 scripts/historical_delivery.py --bundesliga --check-only` 可从留档重新生成和验收。', '',
        '## 可直接发给老师', '',
        f'老师，德甲 {totals["seasons"]} 个赛季的积分和球队进球榜已逐场复算。'
        f'重点 50 位球员的整季进球已核实 {len(goals)}/{goal_target} 条，其中 {goal_ranks} 条核实了全联赛名次。'
        f'其他球员技术指标另入库 {len(table)-len(goals)} 条。'
        '历史技术统计的缺口已按赛季和指标列在审核资料，正式表只收录通过核验的数据。', '',
    ]
    (teacher / GERMAN_ATTACHMENTS['验收报告.md']).write_text('\n'.join(lines),encoding='utf-8')
    return {**totals, 'cohort':len(cohort), 'goal_target':goal_target, 'goals':len(goals), 'goal_ranks':goal_ranks,
            'replayed_goals':replayed, 'lookup_tests':len(tests)}


def export_french_history(source_dir=None, check_only=False):
    from sources import FRENCH_ATTACHMENTS
    from verify_delivery import french_acceptance, verify_french_intake

    publish_cohort_history('法甲', 'FRA', FRENCH_ATTACHMENTS, source_dir, check_only,
                           verify_french_intake, french_acceptance, french_intake_report)


def french_intake_report(teacher, audit, totals, tests):
    from sources import FRENCH_ATTACHMENTS, FRENCH_REVIEW, FRENCH_ROSTER

    coverage = csv_rows(audit / '覆盖矩阵.csv')
    details = csv_rows(audit / FRENCH_REVIEW, canonical=False)
    roster = csv_rows(audit / FRENCH_ROSTER, canonical=False)
    goals = [row for row in details if row['指标代码']=='player_goals']
    accepted = [row for row in goals if row['核验状态']=='已通过']
    goal_ranks = sum(bool(row['联赛名次']) for row in accepted)
    goal_replays = sum(bool(row['进球逐场复算快照']) for row in accepted)
    goal_official = sum(int(row['官网整季值']) for row in accepted)
    goal_comparable = sum(int(row['可比来源整季值']) for row in accepted)
    checked_sizes = Counter(r['metric'] for r in coverage if r['status']=='已通过')
    names = Counter(r['译名状态'] for r in roster)
    playoff_rows = csv_rows(audit / '升降级附加赛.csv', canonical=False)
    playoff_gaps = csv_rows(audit / '附加赛待核.csv', canonical=False)
    changes_path = audit / '法甲第二轮补查变更.csv'
    goal_comparison_path = audit / '法甲第二轮进球对照.csv'
    changes = csv_rows(changes_path, canonical=False) if changes_path.is_file() else []
    goal_comparisons = csv_rows(goal_comparison_path, canonical=False) if goal_comparison_path.is_file() else []
    full_review = audit / '法甲全表逐条核验.csv'
    final_goal_ranks = audit / '法甲进球终审名次.csv'
    final_goal_controls = audit / '法甲进球终审赛季对照.csv'
    lines = [
        '# 法甲历史数据验收报告', '',
        f'**50 位优先收录球员，整季进球核实 {len(accepted)}/{len(goals)} 条，'
        f'实际入库 {totals["player_entities"]} 人。**'
        f'其中 {goal_replays} 条有完整逐场复算，{goal_ranks} 条确认了全联赛名次，'
        f'{goal_official} 条对照法甲官网的整季值，{goal_comparable} 条有两种可比的资料一致。各核验范围有重叠。', '',
        f'覆盖 1932/33 至 2025/26 共 {totals["seasons"]} 个正式赛季、'
        f'{len(coverage)} 项赛季指标核查和 {totals["matches"]:,} 场联赛比赛，含首届冠军决赛。'
        f'球队积分榜整季通过 {checked_sizes["standings"]} 季，球队进球榜整季通过 {checked_sizes["team_goals"]} 季。'
        f'三张正式表分别为 {totals["standings"]:,} 条球队积分及名次、'
        f'{totals["team_metrics"]:,} 条球队统计、{totals["players"]:,} 条球员统计。', '',
        '## 球员指标',
        '',
        '| 指标 | 适用球员赛季 | 已入库 | 待核或未取得 | 不适用 |',
        '| --- | ---: | ---: | ---: | ---: |',
    ]
    for metric, label in CHINESE.items():
        if not metric.startswith('player_'):
            continue
        state = Counter(row['核验状态'] for row in details if row['指标代码']==metric)
        applicable = sum(state.values())-state['不适用']
        lines.append(f'| {label} | {applicable} | {state["已通过"]} | {applicable-state["已通过"]} | {state["不适用"]} |')
    if final_goal_ranks.is_file():
        updates = csv_rows(final_goal_ranks, canonical=False)
        controls = csv_rows(final_goal_controls, canonical=False)
        outcomes = Counter(row['结论'] for row in controls)
        team_goals = sum(row['metric'] == 'team_goals' for row in csv_rows(
            teacher / FRENCH_ATTACHMENTS['球队统计榜.csv']))
        unranked = sum(int(row['数值']) > 0 and not row['联赛名次'] for row in accepted)
        lines += [
            '', '### 进球终审', '',
            f'- 复核 {len(accepted)} 条球员整季进球和 {team_goals:,} 条球队进球，交付进球数均无变更。'
            f'补录 {len(updates)} 条全联赛名次，仍有 {unranked} 条正值进球记录未确认全联赛名次。',
            '- 2001/02 赛季西塞与保莱塔同进 22 球，按进球数并列第一。官方历史档案列西塞为该季最佳射手。'
            ' [RSSSF 射手榜](https://www.rsssf.org/tablesf/fran02.html)'
            ' · [法甲官方历届最佳射手](https://ligue1.com/fr/articles/l1_article_80-historique-et-records-du-classement-des-buteurs-l1)',
            f'- {outcomes["直接一致"]} 季与第三方赛季总进球直接一致。1992/93 按终表口径计 886 球，'
            '第三方汇总为 887 球。差额对应瓦朗谢讷对马赛原场比分中的一球，终表按赛后裁定采用 0 比 0。'
            f'其余 {outcomes["逐场复算"]} 季按正式赛果逐场复算。'
            ' [BeSoccer 赛季汇总](https://br.besoccer.com/competicao/historico/ligue_1)'
            ' · [1992/93 赛果及裁定说明](https://fr.wikipedia.org/wiki/Championnat_de_France_de_football_1992-1993#Résultats)',
            '- 名次来源与逐季总进球对照见审核资料中的《法甲进球终审名次.csv》和《法甲进球终审赛季对照.csv》。',
        ]
    if full_review.is_file():
        reviewed = csv_rows(full_review, canonical=False)
        score_evidence = csv_rows(audit / '法甲全表比分复核.csv', canonical=False)
        corrections = csv_rows(audit / '法甲全表复核更正.csv', canonical=False)
        awards = csv_rows(audit / '官方最佳射手.csv', canonical=False)
        corrected_appearances = [r for r in corrections if r['项目'] == '联赛出场']
        corrected_ranks = [r for r in corrections if r['项目'] == '全联赛进球名次']
        lines += [
            '', '### 上一轮全量复核' if final_goal_ranks.is_file() else '### 全量复核', '',
            f'- 逐条重新核对三张正式表的 {len(reviewed):,} 条记录。'
            f'由 {totals["matches"]:,} 场赛果重新汇总球队比分和积分，'
            f'其中 {len(score_evidence)} 场与原始比分矩阵有差异或需补独立证据，逐场保留采用依据。',
            f'- 50 人的 {len(goals)} 条整季进球值本轮均未更正。'
            f'重新确认 {len(corrected_ranks)} 条已取得进球的联赛名次，'
            f'修正 {len(corrected_appearances)} 条球员出场数，关联统计和问答使用更新后的范围。',
            f'- 官网上的历史最佳射手可查 {len({row["赛季"] for row in awards})} 季，'
            f'包括并列或共同获奖的 {len(awards)} 条记录。'
            ' [法甲官方历届射手档案](https://ligue1.com/fr/articles/l1_article_80-historique-et-records-du-classement-des-buteurs-l1)',
            '- 复查了里贝里 2004/05 对里昂与图卢兹的两次进球。'
            ' [法甲官网记载对里昂进球](https://ligue1.com/fr/articles/l1_article_34-historique-une-saison-une-revelation)'
            ' · [对图卢兹逐球档案](https://www.deux-zero.com/ligue-1/buteurs-epreuve/edition/2004-2005/equipe/0/joueur/3171)',
            '- 南特对图卢兹在最后一轮中断，赛后裁定维持 0 比 0。完整积分表采用裁定后结果。'
            ' [最终裁定](https://ligue1.com/fr/articles/l1_article_5189-discipline-toutes-les-decisions-l1-270526)',
            f'- 最新正式交付全表逐条运行中文查询及其他回归用例，共 {len(tests):,} 项。'
            '逐条证据见《法甲全表逐条核验.csv》，更正、比分对照和历史技术统计缺口随审核归档保留。',
        ]
    if changes or goal_comparisons:
        additions = Counter(row['指标'] for row in changes if row['操作'] == '新增已核整季值')
        new_ranks = sum(row['操作'] == '新增已核联赛名次' for row in changes)
        official_corrections = sum(row['操作'] == '按官网最终数据更正' for row in changes)
        matches = sum(row['结论'] == '进球及出场一致' for row in goal_comparisons)
        exact_goals = sum(row['交付进球'] == row['对照进球'] for row in goal_comparisons)
        lines += ['', '### 第二轮补查', '',
                  f'- 新核实 {new_ranks} 条全联赛进球名次。'
                  f'Mundial 逐季对照 {len(goal_comparisons)} 条，进球一致 {exact_goals} 条，'
                  f'其中出场数和进球均一致 {matches} 条。差异逐条留档。'
                  ' [Mundial 法甲历史档案](https://mundial.club/leagues/ligue-1/scorers)']
        if additions:
            lines.append('- 新入库 '+ '、'.join(f'{label} {count} 条' for label, count in additions.items())+
                         f'。以法甲官网更正 {official_corrections} 条。'
                         ' [法甲官网历届助攻](https://ligue1.com/fr/articles/l1_article_77-historique-et-records-du-classement-des-passeurs-l1)'
                         ' · [StatsCrew 法甲档案示例](https://www.statscrew.com/worldfootball/l-FRALG1/y-2006)')
        lines.append('- 审核资料中的《法甲第二轮补查变更.csv》《法甲第二轮进球对照.csv》《未取得项目清单.csv》'
                     '记载逐条证据和剩余缺口。对于只覆盖部分赛季的来源，按实际查阅范围记载。')
    remaining = [row for row in goals if row['核验状态']!='已通过']
    lines += ['', '### 进球缺口及重要复核', '']
    if remaining:
        lines.extend(f'- {row["球员中文名"]} {row["赛季"]}。{row["核验方法"]}'
                     for row in remaining)
    else:
        lines.append(f'- 已识别的 {len(goals)} 个球员赛季全部有可采用的整季进球值。')
    lines += [
        '- 梅西在 2021/22 和 2022/23 赛季分别进 6 球和 16 球，姆巴佩在 2023/24 赛季进 27 球。'
        ' [梅西官方档案](https://ligue1.com/en/articles/l1_article_5222-lionel-messi-s-time-in-ligue-1-mc-donald-s)'
        ' · [姆巴佩官方档案](https://ligue1.com/en/articles/l1_article_125-)',
        '- 奥斯曼·登贝莱和梅森·格林伍德在 2024/25 赛季同为 21 球，按进球数并列榜首。'
        '官方最佳射手奖为登贝莱。 [官方奖项](https://ligue1.com/fr/articles/l1_article_2590-dembele-top-scorer-cherki-top-for-assists)'
        ' · [进球归属修订](https://ligue1.com/fr/articles/l1_article_2418-om-brest-but-accorde-a-brendan-chardonnet-contre-son-camp)',
        '- 本泽马 2006/07 和拉卡泽特 2011/12 均核为 5 球。部分历史记录的出场数或累计进球有分歧，'
        '原值和采用依据留在审核资料。'
        ' [本泽马完整赛季](https://www.playmakerstats.com/player/karim-benzema/12913?epoca_id=136)'
        ' · [拉卡泽特 Opta 生涯档案](https://theanalyst.com/players/3492/alexandre-lacazette/career)',
        '', '## 球队指标', '',
        '| 指标 | 整季通过 | 入库记录 | 部分核验赛季 | 口径待确认赛季 | 未取得赛季 |',
        '| --- | ---: | ---: | ---: | ---: | ---: |',
    ]
    teams = csv_rows(teacher / FRENCH_ATTACHMENTS['球队统计榜.csv'])
    for metric in ('standings', *(m for m in CHINESE if m.startswith('team_'))):
        rows = [r for r in coverage if r['metric']==metric]
        counts = Counter(r['status'] for r in rows)
        table_size = totals['standings'] if metric=='standings' else sum(r['metric']==metric for r in teams)
        lines.append(f'| {CHINESE[metric]} | {counts["已通过"]} | {table_size} | '
                     f'{counts["部分核验"]} | {counts["口径待确认"]} | {counts["未取得"]} |')
    lines += [
        '', '### 历史赛制与来源', '',
        '- 1932/33 年分 A、B 两组和冠军决赛。昂蒂布失去决赛资格，戛纳递补，奥林匹克里尔以 4 比 3 夺冠。'
        '球队进球分列各组及包含决赛的全程值。 [里尔俱乐部档案](https://www.losc.fr/node/9794)',
        '- 1992/93 年冠军未授予，保留马赛的比赛数据和撤销结果。2019/20 年按提前结束时的官方场均积分终表。'
        ' [法国足协冠军档案](https://www.fff.fr/475-palmares-ligue-1.html)'
        ' · [法国最高行政法院](https://www.conseil-etat.fr/actualites/ligue-1-de-football-le-juge-des-referes-du-conseil-d-etat-valide-la-fin-de-la-saison-et-le-classement-mais-suspend-les-relegations)',
        '- 1949/50 年按逐场档案将波尔多主场对法兰西体育场的赛果复核为 2 比 1，终表进失球随之对齐。'
        ' [当季逐场历史档案](https://wildstat.com/p/2601/ch/FRA_1_1949_1950/stg/all/tour/all/club1/FRA_Stade_Francais_Paris)',
        f'- 升降级与升级资格附加赛独立归档 {len(playoff_rows)} 场。'
        f'另有 {len(playoff_gaps)} 项比分差异仍待查，详见《附加赛待核.csv》。'
        '附加赛比分和点球大战单列，常规联赛榜使用常规赛果。'
        ' [现代附加赛官方历史](https://ligue1.com/fr/articles/l1_article_507-play-offs-et-barrages-ligue-2-bkt-historique-complet)', 
        '- 法甲终表对账更正了 1991/92 巴黎圣日耳曼和 2017/18 雷恩的积分。'
        '2000/01 年梅斯对雷恩、圣埃蒂安对图卢兹采用最终裁定。'
        ' [巴黎圣日耳曼赛季档案](https://histoiredupsg.fr/saison-1991-1992/)'
        ' · [2000/01 最终裁定](https://www.rsssf.org/tablesf/fran01.html)'
        ' · [2017/18 最终积分](https://www.rsssf.org/tablesf/fran2018.html)',
        '- 阶段、来源比分、纪律裁定及技术统计取数的证据随审核资料保留。'
        '配对赛果复算使用历史逐场矩阵，部分赛季另有 Football-Data、RSSSF 或 11footy 对照。'
        ' [历史赛果及积分](https://www.pari-et-gagne.com/saison202526.html)'
        ' · [RSSSF 历史档案](https://www.rsssf.org/tablesf/franfullhist.html)'
        ' · [Football-Data 法国赛果](https://www.football-data.co.uk/france.php)',
        '', '## 中文名和本地查询', '',
        '- 未读取到可用的咪咕问句频次。50 人由公开关注度、法甲履历和中文问答相关性选出。'
        '名单、稳定编号和译名依据随审核资料保留。',
        f'- 中文名证据分布为{"、".join(f"{name} {n} 人" for name,n in names.items())}。'
        '资料暂缺的译名按原文补录，咪咕内部编号等待业务侧匹配。',
        f'- 运行了 {len(tests):,} 个中文查询检查并通过。覆盖每条可查询的正式整季球员与球队进球记录、'
        '历史赛制、转会、零进球、并列第一、名单外球员及缺指标。',
        '- 在项目根目录运行 `python3 scripts/verify_delivery.py --ligue1` 可重新打开文件并核验。'
        '运行 `python3 scripts/historical_delivery.py --ligue1 --check-only` 可从审核归档重建三张榜。',
        '', '## 可直接发给老师', '',
        f'老师，法甲 {totals["seasons"]} 个正式赛季已完成核查。50 位常问球员的整季联赛进球已核实 '
        f'{len(accepted)}/{len(goals)} 条，{goal_ranks} 条有已核实的全联赛名次。'
        '历史助攻、射正、扑救和关键传球继续按证据收录，各赛季缺口在审核资料分项列明。'
        '正式表已做逐条校验和中文查询回归。', '',
    ]
    (teacher / FRENCH_ATTACHMENTS['验收报告.md']).write_text('\n'.join(lines), encoding='utf-8')
    return {**totals, 'goal_target':len(goals), 'goals':len(accepted), 'goal_ranks':goal_ranks,
            'goal_replays':goal_replays, 'goal_official':goal_official, 'lookup_tests':len(tests)}


def publish_cohort_history(name, league, attachments, source_dir, check_only, verify_intake, acceptance_tests, report):
    """Publish a reviewed league cohort with its archived inputs."""
    import gzip
    from delivery_layout import publication_lock, replace_delivery_views, verify_files
    from sources import leaderboard_columns, write_compact_csv

    root = ROOT / name
    current = root / AUDIT
    source = source_dir or current
    revision = batch_revision(current)
    work_root = root if root.is_dir() else ROOT
    with tempfile.TemporaryDirectory(prefix=f'.{name}待验收-', dir=work_root) as folder:
        staging = Path(folder)
        teacher = staging / '当前交付'
        audit = staging / AUDIT
        teacher.mkdir()
        shutil.copytree(source,audit,ignore=shutil.ignore_patterns('批次清单.json','中文问句实测.csv','.DS_Store'))
        with gzip.open(audit / f'{name}复算输入.json.gz','rt',encoding='utf-8') as stream:
            raw = json.load(stream)
        for filename, rows in raw.items():
            columns = leaderboard_columns(filename)
            localized = [{columns[key]:value for key,value in row.items()} for row in rows]
            write_compact_csv(teacher / attachments[filename], localized, ('联赛代码','联赛中文名','赛季'))
        totals = verify_intake(teacher,audit)
        tests = acceptance_tests(teacher,audit)
        write_compact_csv(audit / '中文问句实测.csv', tests)
        summary = report(teacher,audit,totals,tests)
        teacher_hashes = {p.name:checksum(p) for p in teacher.iterdir() if p.is_file()}
        audit_hashes = {str(p.relative_to(audit)):checksum(p) for p in audit.rglob('*') if p.is_file()}
        manifest = {'league':league,'batch':now().isoformat(),
                    'teacher_outputs':teacher_hashes,'outputs':audit_hashes}
        (audit / '批次清单.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        verify_files(teacher,teacher_hashes)
        verify_files(audit,audit_hashes)
        if not check_only:
            with publication_lock(ROOT):
                if batch_revision(current)!=revision:
                    raise ValueError(f'{name}交付生成期间当前批次已更新')
                root.mkdir(exist_ok=True)

                def validate():
                    verify_files(root / '当前交付',teacher_hashes)
                    verify_files(current,audit_hashes)

                replace_delivery_views(root,teacher,audit,validate)
        print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    import sys
    if "--csl" in sys.argv:
        import historical_csl
        historical_csl.run(False)
        sys.exit(0)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, help="use an independently reviewed foundation instead of rebuilding it")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--merge-names", action="store_true", help="inline the current batch names without recollecting stats")
    action.add_argument("--organize", action="store_true", help="split the active batch into teacher attachments and audit materials")
    action.add_argument("--serie-a", action="store_true", help="build the independent Italian league delivery")
    action.add_argument("--ligue1", action="store_true", help="build the independent French league delivery")
    action.add_argument("--bundesliga", action="store_true", help="build the independent German league delivery")
    action.add_argument("--laliga", action="store_true", help="build the independent Spanish league delivery")
    parser.add_argument("--source-dir", type=Path, help="use archived observations from the selected league’s audit directory")
    parser.add_argument("--check-only", action="store_true", help="validate without replacing the current files")
    args = parser.parse_args()
    if args.serie_a:
        export_italian_history(args.source_dir,check_only=args.check_only)
    elif args.ligue1:
        export_french_history(args.source_dir,check_only=args.check_only)
    elif args.bundesliga:
        export_german_history(args.source_dir,check_only=args.check_only)
    elif args.laliga:
        export_spanish_history(args.source_dir,check_only=args.check_only)
    elif args.merge_names:
        merge_current_names()
    elif args.organize:
        organize_current()
    elif args.base is not None:
        rebuild(args.base)
    else:
        with tempfile.TemporaryDirectory(prefix=".foundation-", dir=CACHE) as work:
            rebuild(prepare_baseline(Path(work)))
