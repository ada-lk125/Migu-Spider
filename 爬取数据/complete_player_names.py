"""Fill the current player statistics table by stable ID and retain name provenance."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from audit_results import verify_source_receipts
from backfill import write_csv
from chinese_mapping import attach_archive_birth_dates
from chinese_sources import wiki_pages, wikidata_values
from delivery_layout import TEACHER, active_batch, batch_revision, copy_batch, digest, publish
from historical_delivery import save_rows, seal_delivery, test_questions
from historical_stats import ROSTER, History, name_key
from name_transliteration import simplify, DICTIONARY, HAN, Transliterator
from query import ask
from sources import CACHE, ROOT, Sources, csv_reader, csv_rows, now
from verify_delivery import acceptance, verify

VISIBLE = "球员统计榜.csv"
HELD = "待复核球员统计榜.csv"
NAME_FIELDS = {"player_name_zh", "player_aliases", "name_evidence", "name_status"}
OFFICIAL = "官方中文译名"
PUBLIC = "公开中文译名"
SOUND = "音译补充"
CATEGORIES = (OFFICIAL, PUBLIC, SOUND)
UNIDENTIFIED = "待核"
DIRECTORY = CACHE / "扩展/name-completion"
WIKI_INDEX = DIRECTORY / "wiki-index.json"
CN_CHE = "https://usastore.chelseafc.com/zh/gianfranco-zola-premier-league-icon-signed-framed-print/p-244422537725955238%2Bz-96-2995258719"
CN_MUN = "https://www.manutd.com/zh/"
CN_BAR = "https://www.fcbarcelona.cn/news/435"
CCTV_EURO = "https://worldcup.cctv.com/program/total%20soccer/20040428/100909.shtml"
CCTV_PREMIER = "https://big5.cctv.com/gate/big5/news.cntv.cn/20120419/108403.shtml"
REVIEWED = {
    "opta:38530": ("Nani", "纳尼", (), OFFICIAL, CN_MUN + "club/history/trophy-room/community-shield"),
    "opta:4857": ("Ruud van Nistelrooij", "范尼斯特鲁伊", ("范尼",), OFFICIAL, CN_MUN + "club/history/trophy-room/fa-cup"),
    "opta:1634": ("Lee Sharpe", "李·夏普", (), OFFICIAL, CN_MUN + "news/welcome-back-to-the-premier-league-sheffield-united"),
    "opta:1715": ("Gianfranco Zola", "詹弗兰科·佐拉", ("佐拉",), OFFICIAL, CN_CHE),
    "openplay:146780": ("Malcom", "马尔科姆", (), OFFICIAL, CN_BAR),
    "opta:1608": ("Dennis Bergkamp", "丹尼斯·博格坎普", ("博格坎普", "冰王子"), PUBLIC, "https://news.cctv.com/sports/football/integrate/20060724/102362.shtml"),
    "opta:1614": ("Dion Dublin", "迪昂·都柏林", ("都柏林", "迪翁·都柏林"), PUBLIC, "https://thepfsa.co.uk/zh-CN/best-football-pundits-on-tv/"),
    "opta:3949": ("Steve McManaman", "斯蒂夫·麦克马纳曼", ("麦克马纳曼",), PUBLIC, "https://sports.cctv.com/20081028/101385.shtml"),
    "opta:1793": ("Vladimir Smicer", "斯米切尔", (), PUBLIC, CCTV_EURO),
    "opta:1853": ("Paul Ince", "保罗·因斯", ("因斯",), PUBLIC, "https://sports.cctv.com/20081028/101385.shtml"),
    "opta:1921": ("Matthew Le Tissier", "勒蒂西埃", (), PUBLIC, CCTV_PREMIER),
    "opta:1914": ("David Ginola", "吉诺拉", (), PUBLIC, CCTV_PREMIER),
    "opta:1860": ("Nolberto Solano", "诺尔贝托·索拉诺", ("索拉诺",), PUBLIC, "https://sports.sohu.com/20050418/n225234981.shtml"),
    "opta:1972": ("Kevin Phillips", "凯文·菲利普斯", ("凯文·菲利浦斯",), PUBLIC, "https://sports.sohu.com/20120412/n340361972.shtml"),
    "opta:13239": ("Yakubu", "雅库布", ("阿耶格贝尼·雅库布",), PUBLIC, "https://sports.sohu.com/20120616/n345901643.shtml"),
    "openplay:236504": ("Karl Toko-Ekambi", "卡尔·托科·埃卡姆比", ("托科·埃卡姆比",), PUBLIC, "https://bkso.baidu.com/item/卡尔·托科·埃卡姆比/62295213"),
    "openplay:22221": ("Luis Suárez", "苏亚雷斯", ("路易斯·苏亚雷斯", "苏牙"), OFFICIAL, "https://www.fcbarcelona.cn/news/561"),
    "openplay:13475": ("Marek Hamsík", "哈姆西克", (), OFFICIAL, "https://www.thecfa.cn/xinwenzixun/20190820/27917.html"),
    "openplay:91304": ("Jonathan Viera", "乔纳森·比埃拉", ("比埃拉", "乔纳森·比埃拉·拉莫斯"), OFFICIAL, "https://www.thecfa.cn/upload/zt/zqkjxxd3q.pdf#page=80"),
    "opta:6311": ("Jirí Jarosík", "亚罗希克", (), PUBLIC, "https://sports.sohu.com/20080201/n255005319.shtml"),
    "openplay:106968": ("Jorginho", "若日尼奥", (), PUBLIC, "https://www.news.cn/sports/20231212/6532ee1882bc4b26b158b4f07203e0da/c.html"),
    "opta:85955": ("Jorginho", "若日尼奥", (), PUBLIC, "https://www.news.cn/sports/20231212/6532ee1882bc4b26b158b4f07203e0da/c.html"),
}
LANGS = ("zh-cn", "zh-hans", "zh", "zh-hant", "zh-tw", "zh-hk")


@dataclass(frozen=True)
class Label:
    name: str
    aliases: tuple[str, ...]
    status: str
    evidence: str


def by_id(rows):
    result = defaultdict(list)
    for row in rows:
        result[row["entity_id"]].append(row)
    return result


def clean_chinese(raw, convert):
    text = convert(re.sub(r"\s*[（(][^)）]*[)）]$", "", raw.strip()))
    text = re.sub(r"[・‧•∙\-－— ]+", "·", text).strip("·")
    return text if HAN.fullmatch(text) and text.strip("·") else ""


def collector_titles(missing, opta):
    result = {}
    for pid, rows in sorted(missing.items()):
        candidates = {r.get("full_name") or r["entity"] for r in rows}
        if pid in opta:
            info = opta[pid]
            candidates.add(info["player"])
        for name in tuple(candidates):
            if not name or re.match(r"^[A-Za-z]\. ", name):
                continue
            candidates.add(name + " (footballer)")
            if pid in opta and opta[pid]["birth_date"]:
                candidates.add(name + " (footballer, born " + opta[pid]["birth_date"][:4] + ")")
        result[pid] = sorted(c for c in candidates if c)
    return result


def collect_wikimedia(missing, opta):
    candidates = collector_titles(missing, opta)
    titles = {title for names in candidates.values() for title in names}
    pages, receipts = wiki_pages(titles, offline=True, allow_missing=True)
    for cached in (CACHE / "扩展/wikimedia").glob("pages-*.json"):
        data = json.loads(cached.read_bytes()).get("query", {})
        for row in data.get("pages", []):
            if row["title"] in titles and not row.get("missing"):
                pages.setdefault(row["title"], row)
    priority = [rows[0]["entity"] for _, rows in sorted(missing.items(), key=lambda item: (
        min(int(row["rank"]) for row in item[1]), -len(item[1]), item[0])) if rows[0]["entity"] not in pages]
    fresh_pages, fresh_receipts = wiki_pages(priority[:280], allow_missing=True)
    pages.update(fresh_pages)
    receipts.update(fresh_receipts)
    qids = {r.get("pageprops", {}).get("wikibase_item") for r in pages.values() if r.get("langlinks")}
    qids.discard(None)
    values, more = wikidata_values(qids)
    WIKI_INDEX.parent.mkdir(parents=True, exist_ok=True)
    WIKI_INDEX.write_text(json.dumps(dict(candidates=candidates, pages=pages, values=values,
                                           receipts=receipts | more), ensure_ascii=False), encoding="utf-8")


def get_identity_data(standings, grouped, sources, missing):
    roster = defaultdict(list)
    for row in csv_rows(sources.fetch("扩展/pilot/ethan_players", ROSTER)):
        roster[f"opta:{row['player_id']}"].append(row)
    opta = {pid: rows[0] for pid, rows in roster.items()}
    history = History(sources)
    archive = json.loads(sources.wyscout_file("players.json").read_bytes())
    wys = {r["wyId"]: r for r in archive}
    for pid in missing:
        if not pid.startswith("openplay:"):
            continue
        for row in grouped[pid]:
            history.record_player(pid, row["entity"], row["league"], row["season"], row["team_ids"].split(";"))
    if history.players:
        attach_archive_birth_dates(standings, history, wys)
    metadata = {}
    for pid, rows in grouped.items():
        code = opta.get(pid)
        bio = history.players.get(pid, {})
        if code:
            metadata[pid] = code["player"], code["birth_date"], code["nationality"]
        else:
            player = wys.get(int(bio["lineup_id"].split(":")[1]), {}) if bio.get("lineup_id") else {}
            area = player.get("passportArea") or player.get("birthArea") or {}
            metadata[pid] = rows[0]["entity"], bio.get("birth", ""), area.get("name", "") if isinstance(area, dict) else ""
    return opta, metadata


def public_evidence(index, metadata, club_index, grouped, convert):
    claims = defaultdict(lambda: defaultdict(set))
    for entry in index["values"]:
        qid = entry["person"]["value"].rsplit("/", 1)[-1]
        kind = entry["kind"]["value"]
        data = entry["value"]
        claims[qid][data.get("xml:lang", kind)].add(data["value"])
    result = {}
    for pid, candidates in index["candidates"].items():
        if pid not in grouped:
            continue
        name, birth, _ = metadata[pid]
        club_qids = {club_index[tid] for row in grouped[pid] for tid in row["team_ids"].split(";") if tid in club_index}
        possibilities = {}
        for title in candidates:
            page = index["pages"].get(title, {})
            props = page.get("pageprops", {})
            qid = props.get("wikibase_item")
            if not qid or "disambiguation" in props or page.get("missing"):
                continue
            record = claims[qid]
            dates = {s[:10] for s in record["birth"]}
            known_id = {value.removeprefix("p") for value in record["opta"]}
            if pid.startswith("opta:") and known_id and pid.split(":")[1] not in known_id:
                continue
            if birth and dates and birth not in dates:
                continue
            linked_id = pid.startswith("opta:") and pid.split(":")[1] in known_id
            same_club = bool(record["club"] & club_qids)
            same_name = bool({name_key(title.split(" (", 1)[0]), *(name_key(t) for t in record["en"])} & {name_key(name)})
            if not (linked_id or (birth and dates == {birth} and same_name) or (not birth and same_name and same_club)):
                continue
            labels = [value for lang in LANGS for value in sorted(record[lang])]
            labels.extend(link["title"] for link in page.get("langlinks", []) if link.get("lang") == "zh")
            zh = tuple(dict.fromkeys(label for raw in labels if (label := clean_chinese(raw, convert))))
            if zh:
                link = f"https://www.wikidata.org/wiki/{qid}"
                zh_links = [ln["title"] for ln in page.get("langlinks", []) if ln.get("lang") == "zh"]
                if zh_links:
                    link += " | https://zh.wikipedia.org/wiki/" + quote(zh_links[0].replace(" ", "_"))
                possibilities[qid] = Label(zh[0], zh[1:], PUBLIC, link)
        if len(possibilities) == 1:
            result[pid] = next(iter(possibilities.values()))
    return result


def existing_label(rows):
    valid = [row for row in rows if row["player_name_zh"] and row["name_evidence"]]
    if not valid:
        return None
    names = Counter(row["player_name_zh"] for row in valid)
    canonical = names.most_common(1)[0][0]
    selected = next(r for r in valid if r["player_name_zh"] == canonical)
    alternatives = {r["player_name_zh"] for r in valid} | {
        alias for row in valid for alias in row["player_aliases"].split("|") if alias}
    aliases = tuple(sorted(alternatives - {canonical}))
    status = selected["name_status"] if selected["name_status"] in CATEGORIES else PUBLIC
    return Label(canonical, aliases, status, selected["name_evidence"])


def prepare_labels(grouped, metadata, public, sources, convert):
    labels = {}
    for pid, rows in grouped.items():
        if pid in REVIEWED:
            original, name, aliases, status, evidence = REVIEWED[pid]
            if name_key(original) != name_key(rows[0]["entity"]):
                raise ValueError(f"Reviewed player no longer matches the stable ID: {pid}")
            old = existing_label(rows)
            if old and old.status != SOUND:
                aliases = tuple(sorted(set(aliases) | set(old.aliases) | {old.name}))
            labels[pid] = Label(name, aliases, status, evidence)
        elif known := existing_label(rows):
            labels[pid] = known
        elif pid in public:
            labels[pid] = public[pid]
    fallback = set(grouped) - labels.keys()
    identifiable = {pid for pid in fallback if metadata[pid][0].strip() and not pid.endswith(":0")}
    for pid in fallback - identifiable:
        labels[pid] = Label("", (), UNIDENTIFIED, "原始逐场记录缺少可识别的球员编号和原文姓名，无法音译。")
    if identifiable:
        translator = Transliterator((metadata[pid][0] for pid in identifiable), sources, convert)
        for pid in sorted(identifiable):
            original, _, nationality = metadata[pid]
            name, references = translator.label(original, nationality)
            if not re.fullmatch(r"[\u3400-\u9fff·]+", name) or not name.strip("·"):
                raise ValueError(f"Original cannot be safely transliterated: {pid} {original!r}")
            evidence = f"按原文 {original} 音译"
            if nationality:
                evidence += f"（资料所载国家或地区为 {nationality}）"
            if references:
                evidence += " | " + references
            labels[pid] = Label(name, (), SOUND, evidence)
    return labels


def update_stats_file(path, labels):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv_reader(stream, path.name)
        fields = reader.fieldnames
        rows = list(reader)
    for row in rows:
        label = labels.get(row["entity_id"])
        if label:
            candidates = set(label.aliases) | {row["entity"]}
            if row["name_status"] != SOUND or label.status == SOUND:
                candidates.update(set(row["player_aliases"].split("|")) | {row["player_name_zh"]})
            row.update(player_name_zh=label.name, player_aliases="|".join(sorted(candidates - {"", label.name})),
                       name_status=label.status, name_evidence=label.evidence)
    write_csv(path, fields, rows)


def exercise_names(folder, labels, grouped):
    answers = []
    def check(question, expected, case, *, review=False):
        result = ask(folder, question, allow_review=review)
        rows = result.get("rows", [])
        actual = [row["entity_id"] for row in rows]
        assert result["status"] in {"ok","review_only"} and actual == [expected["entity_id"]] and rows[0]["value"] == expected["value"], (question, result)
        answers.append(dict(question=question, mode="复核" if review else "默认", case=case,
                            expected=result["status"], actual=result["status"], expected_ids=expected["entity_id"],
                            actual_ids=actual[0], values=rows[0]["value"], candidates="", result="通过", debug=""))

    for pid, season, name, case in (("opta:38530", "2010/2011", "纳尼", "俱乐部官网译名"),
                                    ("opta:4857", "2002/2003", "范尼", "常用别名"),
                                    ("opta:1608", "1997/1998", "博格坎普", "公开中文译名")):
        row = next(r for r in grouped[pid] if r["season"] == season and r["metric"] == "player_goals")
        check(f"英超{season}球员{name}进球多少次", row, case)
    club_names = {(r["league"],r["season"],r["team_id"]):r["team_name_zh"] for r in csv_rows(folder / "球队积分榜.csv")}
    tested = set()
    for pid, rows in sorted(grouped.items()):
        if labels[pid].status != SOUND:
            continue
        for row in rows:
            if row["metric"] != "player_goals" or row["league"] != "EPL" or row["season"] in tested:
                continue
            team = next((club_names.get(("EPL", row["season"], tid)) for tid in row["team_ids"].split(";")
                         if club_names.get(("EPL", row["season"], tid))), "")
            if not team:
                continue
            question = f"英超{row['season']}{team}球员{labels[pid].name}进球多少次"
            check(question, row, "音译补充及赛季球队消歧")
            tested.add(row["season"])
            break
        if len(tested) >= 5:
            break
    if len(tested) != 5:
        raise ValueError("The phonetic lookup sample did not cover the target seasons")
    for pid, league, league_zh, team, name in (
        ("openplay:91304", "ESP", "西甲", "拉斯帕尔马斯", "乔纳森·比埃拉"),
        ("openplay:13475", "ITA", "意甲", "那不勒斯", "哈姆西克"),
        ("openplay:236504", "FRA", "法甲", "昂热", "卡尔·托科·埃卡姆比"),
        ("openplay:129282", "FRA", "法甲", "雷恩", "邦雅曼·布里若"),
    ):
        row = next((r for r in grouped.get(pid, ()) if r["league"] == league and r["metric"] == "player_key_passes"), None)
        if row and labels[pid].name == name:
            check(f"{league_zh}2017/18{team}球员{name}关键传球多少次", row,
                  "其他联赛的官方译名、公开译名和音译", review=True)
    return answers


def main(collect):
    current = active_batch()
    revision = batch_revision(current)
    manifest, _ = verify(current)
    teacher_rows = csv_rows(ROOT / TEACHER / VISIBLE)
    grouped = by_id(teacher_rows)
    prior = manifest.get("player_name_completion")
    missing = {pid: rows for pid, rows in grouped.items() if any(not row["player_name_zh"] for row in rows)}
    missing_only = {pid: rows for pid, rows in missing.items() if not any(row["player_name_zh"] for row in rows)}
    if not missing:
        print("No names are missing in the current player attachment.")
        return
    sources = Sources(offline=True)
    standings = defaultdict(list)
    for row in csv_rows(current / "球队积分榜.csv"):
        standings[row["league"], row["season"]].append(row)
    club_index = {row["team_id"]:row["name_project_id"].split(":",1)[1] for rows in standings.values() for row in rows
                  if row["name_project_id"].startswith("wikidata:")}
    opta, metadata = get_identity_data(standings, grouped, sources, missing_only)
    if collect or not WIKI_INDEX.exists():
        collect_wikimedia(missing_only, opta)
    index = json.loads(WIKI_INDEX.read_bytes())
    assert set(missing_only) <= index["candidates"].keys()
    convert = simplify()
    public = public_evidence(index, metadata, club_index, grouped, convert)
    labels = prepare_labels(grouped, metadata, public, sources, convert)
    new_ids = {pid for pid, rows in missing_only.items() if labels[pid].name}
    added_records = Counter(labels[row["entity_id"]].status for row in teacher_rows
                            if not row["player_name_zh"] and labels[row["entity_id"]].name)
    added_players = Counter(labels[pid].status for pid in new_ids)
    unresolved = [row for row in teacher_rows if not labels[row["entity_id"]].name]
    new_missing = sum(not row["player_name_zh"] for row in teacher_rows)
    reused = len(missing) - len(missing_only)
    original_missing_ids = len(missing)
    if prior:
        added_records.update(prior["added_rows"])
        added_players.update(prior["added_ids"])
        for pid in REVIEWED.keys() & grouped.keys():
            previous = {row["name_status"] for row in grouped[pid]}
            current_status = labels[pid].status
            if previous == {SOUND} and current_status != SOUND:
                added_records[SOUND] -= len(grouped[pid])
                added_records[current_status] += len(grouped[pid])
                added_players[SOUND] -= 1
                added_players[current_status] += 1
        reused = prior["same_id_reuse"]
        original_missing_ids = added_players.total() + reused + len({r["entity_id"] for r in unresolved})
        new_missing = added_records.total() + len(unresolved)
    with tempfile.TemporaryDirectory(prefix=".球员中文名-", dir=ROOT) as directory:
        stage = Path(directory)
        copy_batch(current, stage)
        for file in (VISIBLE, HELD):
            old_rows = csv_rows(stage / file)
            update_stats_file(stage / file, labels)
            updated = csv_rows(stage / file)
            canonical = lambda rows: [{k:v for k,v in row.items() if k not in NAME_FIELDS} for row in rows]
            if canonical(old_rows) != canonical(updated):
                raise ValueError(f"Non-name fields changed in {file}")
        reads = {r["file"]:r for r in csv_rows(stage / "来源取数记录.csv")}
        reads.update(index["receipts"])
        reads.update(sources.receipts)
        save_rows(stage, "来源取数记录.csv", list(reads.values()))
        stamp = now().isoformat()
        manifest["player_name_completion"] = dict(updated_at=stamp, ids=len(grouped), rows=len(teacher_rows),
                                                  added_ids=dict(added_players), added_rows=dict(added_records),
                                                  same_id_reuse=reused, unresolved_rows=len(unresolved))
        seal_delivery(stage, manifest)
        original = test_questions(stage)
        if any(row["result"] != "通过" for row in original):
            raise ValueError([row for row in original if row["result"] != "通过"])
        extra = exercise_names(stage, labels, grouped)
        save_rows(stage, "中文问句验收.csv", original + extra)
        general = acceptance(stage, manifest)
        save_rows(stage, "问答验收.csv", general)
        details = [
            "", "## 本轮球员中文名补齐", "",
            f"发布前有 {new_missing:,} 条球员记录缺中文名，涉及 {original_missing_ids:,} 个来源球员编号。"
            f"其中 {reused:,} 个编号复用了同一球员已有的中文译名。"
            f"补齐后 {len(teacher_rows)-len(unresolved):,}/{len(teacher_rows):,} 条有中文名。", "",
            "| 依据 | 原先整人缺名、此次补齐的球员数 | 补齐记录数（包含同一编号复用） |", "|---|---:|---:|",
            *(f"| {kind} | {added_players[kind]:,} | {added_records[kind]:,} |" for kind in CATEGORIES),
            "", "官方中文译名采用俱乐部中国区页面或官方商店明确写出的译名。公开中文译名取中文报道及与原文姓名、出生日期或俱乐部信息相符的中文资料。"
                "音译清楚标明依据的原文姓名，优先参考姓名译名词表和语言习惯。  [姓名词表](" + DICTIONARY + ")",
            "", *(f"- 尚待识别：{row['league']} {row['season']} {row['metric_name']}，球员编号 `{row['entity_id']}`。"
                    f"{labels[row['entity_id']].evidence} [原始资料]({row['source']})" for row in unresolved), "",
            f"原有中文问句 {len(original)}/{len(original)}，新增中文问句 {len(extra)}/{len(extra)}，"
                f"通用查询 {len(general)}/{len(general)}。已核对两个底表的全部非名称数据和行顺序。", ""
        ]
        report = stage / "验收报告.md"
        previous_report = report.read_text(encoding="utf-8").split("\n## 本轮球员中文名补齐", 1)[0].rstrip()
        report.write_text(previous_report + "\n" + "\n".join(details), encoding="utf-8")
        seal_delivery(stage, manifest)
        verify(stage)
        verify_source_receipts(stage)
        snapshot = publish(stage, revision)
        verified, _ = verify(ROOT / TEACHER)
        actual = csv_rows(ROOT / TEACHER / VISIBLE)
        if ([{k:v for k,v in row.items() if k not in NAME_FIELDS} for row in actual] !=
                [{k:v for k,v in row.items() if k not in NAME_FIELDS} for row in teacher_rows]):
            raise ValueError("Teacher attachment changed beyond name fields")
        if any(not re.fullmatch(r"[\u3400-\u9fff·]+", row["player_name_zh"]) for row in actual if row["entity_id"] in new_ids):
            raise ValueError("A newly populated value is not Chinese")
        for pid, group in by_id(actual).items():
            if {row["player_name_zh"] for row in group} != {labels[pid].name}:
                raise ValueError(f"Missing or inconsistent Chinese display name: {pid}")
        assert digest(snapshot / TEACHER / VISIBLE) == verified["teacher_outputs"][VISIBLE]
        print("Filled", added_records.total(), "rows;", added_players.total(), "previously blank ID groups;", reused, "reused groups", flush=True)
        print("New players", added_players, "new rows", added_records, "regressions", len(original) + len(extra) + len(general), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="refresh public biographical evidence")
    main(parser.parse_args().collect)
