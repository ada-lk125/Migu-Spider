"""Sign off the local teacher-facing batch after independent result reconciliation."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from audit_results import audit_results, must
from backfill import METRIC_COLUMNS, STANDINGS_COLUMNS, write_csv
from delivery_layout import active_batch
from metrics import DEFENCE_AVERAGES, OPTA_DEFINITIONS
from review_fixtures import audit_fixtures
from sources import digest, CACHE, ROOT, Sources, csv_rows, now
from verify_delivery import acceptance, verify

SAMPLE_SEASON = "2018/2019"
SAMPLE_COLUMNS = [
    "league", "season", "metric", "metric_zh", "status", "actual_entities", "expected_entities",
    "checked_entities", "matched_entities", "data_coverage", "verification_coverage", "verification_match_rate",
    "use_conditions", "reason",
]
OFFICIAL_ARSENAL = "https://www.premierleague.com/en/news/1277993"
OFFICIAL_HANNOVER = "https://www.bundesliga.com/en/bundesliga/matchday/2017-2018/4/hannover-96-vs-hamburger-sv/table"
OFFICIAL_CHELSEA = "https://www.premierleague.com/en/news/486265"


def verify_provenance(folder, manifest):
    for name, checksum in manifest["inputs"].items():
        must(digest(ROOT / name) == checksum, f"input hash mismatch {name}")
    detail = csv_rows(folder / "核验明细.csv")
    extracted_differences = [row for row in detail if row["status"] != "匹配"]
    must(extracted_differences == csv_rows(folder / "差异报告.csv"), "published differences disagree with audit detail")
    known_unresolved = {
        ("EPL", "2017/2018", "player_saves", "value"),
        ("EPL", SAMPLE_SEASON, "team_successful_clearances", "per_team_match_average_1dp"),
    }
    must(all((row["league"], row["season"], row["metric"], row["field"]) in known_unresolved
             for row in extracted_differences if row["status"] == "存在差异"), "unexpected unresolved differences")
    for row in extracted_differences:
        if row["status"] == "差异已解释":
            must(bool(row["resolution"] and row["correction_url"]), f"unsubstantiated correction {row}")
    entities = csv_rows(folder / "实体映射.csv")
    mapped = {(r["league"], r["season"], r["subject"], r["entity_id"]):r for r in entities}
    must(len(mapped) == len(entities), "duplicate identity mappings")
    for row in csv_rows(folder / "球队积分榜.csv"):
        entity = mapped[row["league"], row["season"], "team", row["team_id"]]
        must(entity["entity"] == row["team"] and entity["internal_id"] == row["internal_team_id"], row["team_id"])
    must(not any(row["internal_id"] for row in entities), "check production ID provenance before publishing this report")
    return extracted_differences


def review_samples(folder, quality):
    sources = Sources(offline=True)
    player_pages = [sources.footystats("league-players", page) for page in (1, 2, 3)]
    next_page_counts = [len(page["data"]) for page in player_pages]
    must(next_page_counts == [200, 200, 172], "player page sizes")
    all_players = {}
    eligible = {}
    for payload in player_pages:
        must(payload["pager"]["max_page"] == 3 and payload["pager"]["total_results"] == 572, "footystats pager")
        for player in payload["data"]:
            pid = "footystats:" + str(player["id"])
            must(pid not in all_players, f"duplicate FootyStats player {pid}")
            must(player["competition_id"] == 1625 and player["season"] == SAMPLE_SEASON, "wrong sample season")
            all_players[pid] = player
            if player["position"] != "Coach" and player["appearances_overall"] > 0:
                eligible[pid] = player
    must(len(eligible) == 497, "provider-eligible player count")
    pending = csv_rows(folder / "待复核球员统计榜.csv")
    for metric, field in (("player_goals", "goals_overall"), ("player_assists", "assists_overall")):
        rows = {r["entity_id"]: r for r in pending if (r["league"], r["season"], r["metric"]) == ("EPL", SAMPLE_SEASON, metric)}
        must(set(rows) == set(eligible), f"missing or unexpected player identities for {metric}")
        must(all(int(rows[pid]["value"]) == r[field] for pid, r in eligible.items()), f"wrong sample values for {metric}")
        clyne = [r for pid, r in rows.items() if eligible[pid]["known_as"] == "Nathaniel Clyne"]
        must(len(clyne) == 1 and set(clyne[0]["team_ids"].split(";")) == {"fjelstul:T-030", "fjelstul:T-102"},
             "same-league Clyne loan should be one player with both clubs")

    matches = sources.footystats_pages("league-matches")
    values = defaultdict(list)
    for row in matches:
        left, right = row["team_a_possession"], row["team_b_possession"]
        must(row["status"] == "complete" and 0 < left < 100 and 0 < right < 100 and left + right == 100,
             f"invalid possession sample match {row['id']}")
        values[row["homeID"]].append(left)
        values[row["awayID"]].append(right)
    team_samples = csv_rows(folder / "待复核球队统计榜.csv")
    possession = [r for r in team_samples
                  if (r["league"], r["season"], r["metric"]) == ("EPL", SAMPLE_SEASON, "team_possession")]
    must(len(matches) == 380 and len(possession) == len(values) == 20, "possession coverage")
    for row in possession:
        samples = values[int(row["source_entity_id"].split(":")[1])]
        exact = Decimal(sum(samples)) / len(samples)
        must(len(samples) == 38 and exact.quantize(Decimal(1), rounding=ROUND_HALF_UP) == int(row["value"]),
             f"possession delivery value and replay differ for {row['entity']}")
        must(exact.quantize(Decimal("0.01")) == Decimal(row["fixture_average"]), f"stored average {row['entity']}")
    season_team_ids = {row["team_id"] for row in csv_rows(folder / "球队积分榜.csv")
                       if (row["league"], row["season"]) == ("EPL", SAMPLE_SEASON)}
    for metric, state, total, leader in (
        ("team_successful_interceptions", "部分核验", 8585, ("Southampton", "547")),
        ("team_successful_clearances", "存在冲突", 17256, ("Newcastle United", "1120")),
    ):
        rows = [row for row in team_samples if (row["league"], row["season"], row["metric"]) == ("EPL", SAMPLE_SEASON, metric)]
        must(len(rows) == 20 and {row["entity_id"] for row in rows} == season_team_ids, f"club coverage: {metric}")
        must(sum(int(row["value"]) for row in rows) == total, f"AS total: {metric}")
        must((rows[0]["entity"], rows[0]["value"]) == leader, f"AS ranked leader: {metric}")
        must(quality["EPL", SAMPLE_SEASON, metric]["status"] == state, f"review status: {metric}")
        if metric == "team_successful_clearances":
            must({(row["entity"], row["rank"]) for row in rows if row["value"] == "825"}
                 == {("Everton", "12"), ("Wolverhampton Wanderers", "12")}, "clearance tied rank")
    audit_rows = [row for key, row in quality.items() if key[:2] == ("EPL", SAMPLE_SEASON)]
    distribution = Counter(row["status"] for row in audit_rows)
    must(distribution == {"已通过": 2, "部分核验": 4, "存在冲突": 1, "缺数据": 4}, str(distribution))
    return audit_rows


def render_report(path, batch, source_batch, score_checks, tie_checks, tie_groups, team_count, sample, lookup_count):
    sample_map = {row["metric"]: row for row in sample}
    match_count = sum(row["fixtures_compared"] for row in score_checks)
    lines = [
        "# 咪咕体育历史榜单验收报告", "",
        f"正式复核批次 **{batch}**。数据生成批次 {source_batch}。", "",
        "## 交付结论", "",
        f"**球队积分榜与球队进球榜通过本地数据复核。** 共 31 个联赛赛季、62 张榜单，两张 CSV 各 {team_count} 条记录。",
        "英超覆盖 1992/1993 至 2018/2019 的 27 个赛季。西甲、意甲、德甲、法甲各交付 2017/2018 样板。", "",
        f"- 逐场比分比对 **{match_count:,}/{match_count:,}** 一致。独立重算场次、胜平负、进失球、净胜球、积分和球队进球名次，两份数据表各 **{team_count}/{team_count}** 一致。",
        f"- 复算 **{tie_groups} 组同分、{len(tie_checks)} 个球队名次**，包括西甲和意甲的相互战绩。另核对了两笔生效的英超扣分及热刺 1994/1995 经申诉后最终未扣分的情况。",
        "- 英超 27 季的场次、全季进球和冠军均与官方汇总一致。2018/2019 样板全季 1,072 球，曼城 98 分，利物浦 97 分。",
        f"- 本地查询通过 **{lookup_count}/{lookup_count}** 项。",
        "- 外部对照使用可追溯的公开赛果，历史档案的部分上游可能重合。官方最终榜和赛季总计另外用于校验。",
        "", "## 本轮复核处理", "",
        f"- 2018/2019 阿森纳采用进失球 73 比 51。原手册差异和修正依据保留在差异报告。[英超同期核对](<{OFFICIAL_ARSENAL}>)",
        f"- 2017/2018 汉诺威采用 9 场平局。德甲官方最终榜和逐场复算一致。[德甲官方最终榜](<{OFFICIAL_HANNOVER}>)",
        f"- 2017/2018 英超内部事件样本补齐曼城对切尔西一球缺失的热苏斯助攻和德布劳内射正。进球已在上轮补录。热苏斯修正后的赛季助攻为 3 次。[英超比赛报告](<{OFFICIAL_CHELSEA}>) · [英超赛季数值](https://www.premierleague.com/en/news/2669082)",
        "- 2017/2018 球员和球队扑救样本仍有口径差异，按待复核数据管理。",
        "", "## 英超 2018/2019 的 11 项需求", "",
        "| 指标 | 本地状态 | 取得实体 | 外部比对匹配 / 已核 |", "|---|---|---:|---:|",
    ]
    for row in sample:
        checks = f"{row['matched_entities']}/{row['checked_entities']}" if int(row["checked_entities"]) else "—"
        lines.append(f"| {row['metric_zh']} | {row['status']} | {row['actual_entities']} | {checks} |")
    lines.extend([
        "", "- **2 项通过、4 项部分核验、1 项存在冲突、4 项缺数据。**",
        f"- 球员进球和助攻均为测试源按出场筛出的 497 人，对该源样本的原值校验为 497/497。官方外部抽核独立计数，进球覆盖 {sample_map['player_goals']['checked_entities']}/497 名、助攻覆盖 {sample_map['player_assists']['checked_entities']}/497 名。",
        "- 球队控球率为 20 队分别用每队 38 场同源数据回算。按供应商整数精度核对 20/20，另有曼城 1 队与官方数值舍入后吻合。",
        "- 缺项为球员扑救、射正、关键传球和球队扑救。球员关键传球采用英超官方使用的 Opta 口径，计导致未进球射门的最后一传。助攻单独计数。"
        f"[英超统计说明](https://www.premierleague.com/en/stats/clarification) · [Opta 事件定义]({OPTA_DEFINITIONS})",
        "- 成功拦截和成功解围分别采用普通拦截与普通解围次数。两张 AS.com 样本榜均覆盖 20/20 队。按赛季 380 场换算，拦截为每队场均 11.3，与逐场研究报告一致。解围为 22.7，与研究报告的 24.3 有差异。逐队数值及差异原因待核。"
        f"[AS.com 拦截榜](https://as.com/resultados/futbol/inglaterra/2018_2019/ranking/equipos/intercepciones/) · [AS.com 解围榜](https://as.com/resultados/futbol/inglaterra/2018_2019/ranking/equipos/despejes/) · [逐场研究]({DEFENCE_AVERAGES})",
        "", "## 复核依据", "",
        "- [逐场赛果复核汇总](逐场赛果复核汇总.csv) · [同分名次复核](同分名次复核.csv) · [来源差异](差异报告.csv)",
        "- [样板指标核验范围](英超样板核验范围.csv) · [覆盖矩阵](覆盖矩阵.csv) · [问答验收](问答验收.csv) · [批次清单](批次清单.json)",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def review_candidate(candidate, parent):
    manifest, quality = verify(candidate)
    differences = verify_provenance(candidate, manifest)
    sample = review_samples(candidate, quality)
    season_checks, teams, _, _ = audit_results(candidate)
    match_checks, ties, tie_groups = audit_fixtures(candidate)
    must(sum(row[3] for row in season_checks) == sum(row["fixtures_compared"] for row in match_checks),
         "match counts differ between replays")
    previous = active_batch()
    for filename, columns in (("球队积分榜.csv", STANDINGS_COLUMNS), ("球队统计榜.csv", METRIC_COLUMNS)):
        if (previous / filename).is_file():
            old_rows = [{column: row[column] for column in columns} for row in csv_rows(previous / filename)
                        if row.get("metric", "team_goals") == "team_goals"]
            must(csv_rows(candidate / filename) == old_rows, f"reviewed core table differs: {filename}")
    batch = "review-" + now().strftime("%Y%m%dT%H%M%S%f")
    parent.mkdir(parents=True, exist_ok=True)
    dest = parent / batch
    work = Path(tempfile.mkdtemp(prefix=".review-", dir=parent))
    try:
        shutil.copytree(candidate, work, dirs_exist_ok=True)
        source_batch = manifest["batch"]
        manifest["batch"] = batch
        manifest["reviewed_source_batch"] = source_batch
        manifest["reviewed_at"] = now().isoformat()
        manifest["inputs"][str(Path(__file__).resolve().relative_to(ROOT))] = digest(Path(__file__))
        for observed in sorted((ROOT / ".cache" / "复核").iterdir()):
            manifest["inputs"][str(observed.relative_to(ROOT))] = digest(observed)
        write_csv(work / "逐场赛果复核汇总.csv", list(match_checks[0]), match_checks)
        write_csv(work / "同分名次复核.csv", list(ties[0]), ties)
        write_csv(work / "英超样板核验范围.csv", SAMPLE_COLUMNS,
                  ({column: row[column] for column in SAMPLE_COLUMNS} for row in sample))
        report_rows = acceptance(work, manifest)
        write_csv(work / "问答验收.csv", list(report_rows[0]), report_rows)
        render_report(work / "验收报告.md", batch, source_batch, match_checks, ties, tie_groups, teams, sample, len(report_rows))
        manifest["outputs"] = {
            file.name: digest(file) for file in sorted(work.iterdir()) if file.name != "批次清单.json"
        }
        (work / "批次清单.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        verify(work)
        verify_provenance(work, manifest)
        work.rename(dest)
        print("Reviewed core data", dest, len(differences), "documented difference fields")
        return dest
    finally:
        if work.exists():
            shutil.rmtree(work)


def prepare_baseline(work):
    command = [sys.executable, str(Path(__file__).with_name("backfill.py")), "--offline", "--output-dir", str(work)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"Base collection failed: {result.stderr.strip()}")
    (candidate,) = work.glob("batch-*")
    return review_candidate(candidate, work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output-dir", type=Path, default=CACHE / "工作批次")
    arguments = parser.parse_args()
    review_candidate(arguments.candidate.resolve(), arguments.output_dir)
