"""Build a versioned local delivery and record evidence for each dataset."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from metrics import (
    CHINESE, DEFENCE_METRICS, WYSCOUT, defence_2018, footystats_2018, metric_row,
    other_league_standings, ranking, wyscout_2017,
)
from sources import SCRIPTS, digest, EVIDENCE, write_csv, CACHE, ROOT, SourceError, Sources, now
from standings import OPENFOOTBALL, STANDING_FIELDS, STANDING_SOURCE, epl_inputs, reconcile_epl, season_name

PASSED = "已通过"
HISTORY = "Fjelstul CC BY-SA 4.0，OpenFootball CC0。保留署名、改编说明并确认生产使用条件"
LEAGUE_NAMES = {"EPL": "英超", "ESP": "西甲", "ITA": "意甲", "GER": "德甲", "FRA": "法甲"}
SNAPSHOT = {
    "EPL": set(range(2019, 2027)), "ESP": {2026}, "ITA": {2019, 2020, 2024, 2025, 2026},
    "GER": set(range(2019, 2027)), "FRA": {2019, 2020, 2024, 2025, 2026},
}
STANDINGS_COLUMNS = [
    "league", "season", "team_id", "team", *STANDING_FIELDS, "point_adjustment",
    "source", "reference", "internal_team_id",
]
METRIC_COLUMNS = [
    "league", "season", "metric", "rank", "entity_id", "entity", "full_name", "value", "unit", "team_ids",
    "source_entity_id", "internal_entity_id", "status", "method", "source", "fixture_average",
]
COVERAGE_COLUMNS = [
    "league", "league_zh", "season", "metric", "metric_zh", "match_coverage_snapshot",
    "internal_leaderboard", "status", "expected_entities", "actual_entities",
    "expected_matches", "actual_matches", "checked_entities", "matched_entities",
    "data_coverage", "verification_coverage", "verification_match_rate", "source", "use_conditions", "reason",
]
CHECK_COLUMNS = [
    "league", "season", "metric", "entity_id", "field", "actual", "reference_value", "status",
    "source", "reference", "resolution", "correction_url",
]
ERR = (ValueError, TypeError, KeyError, SourceError, OSError)


def rate(numerator, denominator):
    return f"{numerator / denominator:.6f}" if denominator else ""


class Audit:
    def __init__(self):
        self.coverage = {}
        self.standings = []
        self.ranks = []
        self.checks = []
        self.logs = []

    def compare(self, league, season, metric, entity, field, actual, reference, source, link,
                resolution="", correction_url=""):
        matched = actual == reference
        status = "匹配" if matched else ("差异已解释" if correction_url else "存在差异")
        self.checks.append({
            "league": league, "season": season, "metric": metric, "entity_id": entity, "field": field,
            "actual": actual, "reference_value": reference, "status": status, "source": source, "reference": link,
            "resolution": resolution, "correction_url": correction_url,
        })
        return matched

    def mark(self, league, season, metric, state, reason, source="", *, expected=None, actual=0,
             checked=0, matched=0, usage="", expected_matches=None, actual_matches=None):
        self.coverage[league, season, metric] = {
            "league": league, "league_zh": LEAGUE_NAMES[league], "season": season, "metric": metric,
            "metric_zh": CHINESE[metric], "status": state,
            "match_coverage_snapshot": "截图有" if int(season[:4]) in SNAPSHOT[league] else "截图未列",
            "internal_leaderboard": "待核对",
            "expected_entities": expected, "actual_entities": actual,
            "expected_matches": expected_matches, "actual_matches": actual_matches,
            "checked_entities": checked, "matched_entities": matched, "data_coverage": rate(actual, expected),
            "verification_coverage": rate(checked, actual),
            "verification_match_rate": rate(matched, checked), "source": source, "use_conditions": usage, "reason": reason,
        }

    def add(self, league, season, metric, rows, source, status, method, reason, expected, checked, matched,
            usage, expected_matches, actual_matches, unit="count"):
        if len({row["entity_id"] for row in rows}) != len(rows) or not rows:
            raise ValueError(f"empty or duplicate entities in {league} {season} {metric}")
        if any(type(row["value"]) is not int or row["value"] < 0 for row in rows):
            raise ValueError(f"invalid value in {league} {season} {metric}")
        self.ranks.extend(ranking(league, season, metric, rows, source, status, method, unit))
        self.mark(league, season, metric, status, reason, source, expected=expected, actual=len(rows), checked=checked,
                  matched=matched, usage=usage, expected_matches=expected_matches, actual_matches=actual_matches)


def initialize(audit, league, year):
    season = season_name(year)
    for metric in CHINESE:
        state = "缺数据"
        explanation = "本批未取得该赛季可交付的榜单"
        if league != "EPL" and year != 2017:
            state = "待盘点"
            explanation = "截图推导的候选缺口，待核对内部覆盖及外部数据"
        if league == "EPL" and metric in ("standings", "team_goals"):
            explanation = "待跑历史积分与赛果的核对"
        if league == "EPL" and year < 2006 and metric not in ("standings", "team_goals", "player_goals", "player_assists"):
            explanation = "英超公开的多项详细技术统计从 2006/2007 起，该指标暂无合格历史来源"
        audit.mark(league, season, metric, state, explanation)


def process_epl(year, sources, audit, inputs, include_optional):
    season = season_name(year)
    try:
        rows, fixtures = reconcile_epl(year, inputs, sources, audit)
    except ERR as error:
        for metric in ("standings", "team_goals"):
            audit.mark("EPL", season, metric, "存在冲突", str(error))
        audit.logs.append(f"EPL {season} standings {error}")
        return
    audit.standings.extend(rows)
    audit.mark("EPL", season, "standings", PASSED,
               "逐队比对官方最终榜并复算全部赛果。两套公开赛果逐场比对",
               STANDING_SOURCE, expected=len(rows), actual=len(rows), checked=len(rows), matched=len(rows),
               usage=HISTORY, expected_matches=len(fixtures), actual_matches=len(fixtures))
    teams = [metric_row(row["team_id"], row["team"], row["goals_for"]) for row in rows]
    audit.add("EPL", season, "team_goals", teams, OPENFOOTBALL, PASSED, "fulltime_score_replay",
              "双循环赛果逐场一致，逐队进球与已校验最终积分表吻合",
              len(teams), len(teams), len(teams), HISTORY, len(fixtures), len(fixtures))
    if include_optional and year in (2018, 2017):
        snapshot = len(audit.ranks), dict(audit.coverage)
        try:
            if year == 2018:
                footystats_2018(sources, audit, rows, fixtures)
            else:
                wyscout_2017(sources, audit, "EPL", rows)
        except ERR as error:
            del audit.ranks[snapshot[0]:]
            audit.coverage = snapshot[1]
            audit.logs.append(f"EPL {season} detailed statistics {error}")
            for metric in CHINESE.keys() - {"standings", "team_goals"}:
                audit.mark("EPL", season, metric, "缺数据", f"来源批次校验未通过。{error}")
    if include_optional and year == 2018:
        rank_count, check_count = len(audit.ranks), len(audit.checks)
        try:
            defence_2018(sources, audit, rows, len(fixtures))
        except ERR as error:
            del audit.ranks[rank_count:]
            del audit.checks[check_count:]
            audit.logs.append(f"EPL {season} defence statistics {error}")
            for metric in DEFENCE_METRICS:
                audit.mark("EPL", season, metric, "缺数据", f"来源批次校验未通过。{error}", expected=len(rows))


def other_league_years(league):
    start = 2025 if league == "ESP" else (2018 if league == "GER" else 2023)
    return [year for year in range(start, 2005, -1) if year not in SNAPSHOT[league]]


def write_report(path, audit, selected):
    status = Counter(row["status"] for row in audit.coverage.values())
    passed_stats = sum(row["status"] == PASSED for row in audit.ranks)
    pending_stats = len(audit.ranks) - passed_stats
    lines = [
        "# 历史榜单采集与核验结果", "", "## 交付范围", "",
        f"- 生成时间 {now().isoformat(timespec='seconds')}。",
        f"- 通过核验的榜单 {status[PASSED]} 张，包含积分榜记录 {len(audit.standings)} 条和统计榜记录 {passed_stats} 条。",
        f"- 待复核统计榜记录 {pending_stats} 条。仅供内部复核。",
        "- 覆盖矩阵按联赛、赛季和指标记录。截图给出的比赛覆盖和咪咕榜单覆盖使用不同字段。",
        "- 本地工作区提供 Query 分析和分类工具。体育库连接、历史榜单数据契约和实际问答入口尚未取得。",
        "- 已通过为本地数据核验状态。正式内部实体 ID 和上线状态待业务系统验证。",
        "- 英超已核查至 1992/1993。其他联赛的候选矩阵从 2006/2007 开始列示，已验证样板为 2017/2018，早期缺口仍需结合内部需求确定。",
        "- 英超 2019/2020 已用公开赛果和官方资料做相邻季复核。该季仅作校对，咪咕内部口径仍待确认。",
        "", "## 榜单状态", "",
        "仅「已通过」计入本次核验交付。其他状态反映当前取数和核验进度，尚待盘点的候选赛季单独列出。",
        "", "| 状态 | 榜单数 |", "|---|---:|",
    ]
    lines.extend(f"| {name} | {count} |" for name, count in status.items())
    for league, year in selected:
        table = [row for (code, season, _), row in audit.coverage.items() if code == league and season == season_name(year)]
        if not table:
            continue
        lines.extend(["", f"## {LEAGUE_NAMES[league]} {season_name(year)}", "",
                      "| 榜单 | 状态 | 取得实体 | 外部比对命中/检查 | 原因 |", "|---|---|---:|---:|---|"])
        for row in table:
            lines.append(f"| {row['metric_zh']} | {row['status']} | {row['actual_entities']} | "
                         f"{row['matched_entities']}/{row['checked_entities']} | {row['reason']} |")
    lines.extend(["", "## 核验差异", "",
                  "上表的 0/0 表示没有可比较的实体样本。数据覆盖率、核验覆盖率与核验匹配率使用覆盖矩阵中的不同分母。",
                  ""])
    differences = [row for row in audit.checks if row["status"] != "匹配"]
    for name, count in Counter((row["league"], row["season"], row["metric"], row["status"]) for row in differences).items():
        lines.append(f"- {' '.join(name)} {count} 条，可在《差异报告》逐条复核。")
    if not differences:
        lines.append("- 所选批次未产生已比对差异。")
    lines.extend(["", "## 阻塞与接入", "",
                  "- 需要获准用于咪咕线上问答的历史供应商数据，以及成功拦截、成功解围的内部字段定义。",
                  "- 需要只读的内部赛事、赛季、球队、球员 ID、已覆盖榜单清单和可执行的预发问答入口。",
                  "- 核对实际缺失范围和数据源使用条件后，再安排导入。",
                  ""])
    lines.extend("- " + log for log in audit.logs)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def entity_mapping(audit):
    entities = {}
    for row in audit.standings:
        key = row["league"], row["season"], "team", row["team_id"]
        entities[key] = (row["team"], row["internal_team_id"], {row["team_id"]})
    for row in audit.ranks:
        subject = row["metric"].split("_", 1)[0]
        key = row["league"], row["season"], subject, row["entity_id"]
        name = row.get("full_name") or row["entity"]
        details = entities.setdefault(key, (name, row["internal_entity_id"], {row["entity_id"]}))
        if row.get("source_entity_id"):
            details[2].add(row["source_entity_id"])
    for (league, season, subject, entity), (name, internal_id, source_ids) in sorted(entities.items()):
        yield {
            "league": league, "season": season, "subject": subject, "entity_id": entity, "entity": name,
            "source_ids": "|".join(sorted(source_ids)), "internal_id": internal_id, "mapping_status": "待内部匹配",
        }


def deliver(audit, sources, parent, batch, selected):
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".working-", dir=parent))
    dest = parent / batch
    try:
        write_csv(staging / "球队积分榜.csv", STANDINGS_COLUMNS, audit.standings)
        for subject, label in (("player", "球员"), ("team", "球队")):
            for passed, prefix in ((True, ""), (False, "待复核")):
                write_csv(staging / f"{prefix}{label}统计榜.csv", METRIC_COLUMNS, (
                    row for row in audit.ranks if row["metric"].startswith(subject + "_")
                    and (row["status"] == PASSED) == passed
                ))
        write_csv(staging / "实体映射.csv", [
            "league", "season", "subject", "entity_id", "entity", "source_ids", "internal_id", "mapping_status"
        ], entity_mapping(audit))
        write_csv(staging / "覆盖矩阵.csv", COVERAGE_COLUMNS, audit.coverage.values())
        write_csv(staging / "核验明细.csv", CHECK_COLUMNS, audit.checks)
        write_csv(staging / "差异报告.csv", CHECK_COLUMNS, (row for row in audit.checks if row["status"] != "匹配"))
        write_csv(staging / "来源取数记录.csv", ["file", "source_url", "http_range", "sha256", "bytes", "cached_at"],
                  sources.receipts.values())
        write_report(staging / "验收报告.md", audit, selected)
        manifest = {
            "batch": batch, "timezone": "Asia/Shanghai", "created_at": now().isoformat(),
            "eligibility": "local_validation_only", "production_imported": False,
            "inputs": {
                str(path.relative_to(ROOT)): digest(path)
                for path in sorted([*SCRIPTS.glob("*.py"), *((EVIDENCE).glob("*.csv"))])
            },
            "outputs": {path.name: digest(path) for path in sorted(staging.iterdir())},
        }
        (staging / "批次清单.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staging.rename(dest)
        return dest
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-season", type=int, default=2018, help="newest EPL season start year")
    parser.add_argument("--to-season", type=int, default=1992, help="oldest EPL season start year")
    parser.add_argument("--league", choices=["all", *LEAGUE_NAMES], default="all")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--standings-only", action="store_true", help="skip optional 2018 and 2017 detailed samples")
    parser.add_argument("--no-promote", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output-dir", type=Path, default=CACHE / "工作批次", help="scratch directory for the candidate")
    args = parser.parse_args()
    if not 1992 <= args.to_season <= args.from_season <= 2018:
        parser.error("expected 1992 <= to-season <= from-season <= 2018")
    sources = Sources(offline=args.offline)
    audit = Audit()
    selected = []
    if args.league in ("all", "EPL"):
        inputs = epl_inputs(sources)
        for year in range(args.from_season, args.to_season - 1, -1):
            initialize(audit, "EPL", year)
            process_epl(year, sources, audit, inputs, not args.standings_only)
        if args.from_season == 2018:
            try:
                check, _ = reconcile_epl(2019, inputs, sources, Audit())
                if check[0]["team"] != "Liverpool" or check[0]["points"] != 99:
                    raise ValueError("unexpected external 2019/2020 champion")
            except ERR as error:
                audit.logs.append(f"EPL 2019/2020 external control {error}")
        selected.extend(("EPL", year) for year in (2018, 2017) if args.to_season <= year <= args.from_season)
    for league in (code for code in LEAGUE_NAMES if code != "EPL"):
        if args.league not in ("all", league):
            continue
        for year in other_league_years(league):
            initialize(audit, league, year)
        if not args.standings_only:
            try:
                other_league_standings(sources, audit, league)
            except ERR as error:
                audit.logs.append(f"{league} 2017/2018 standings {error}")
            else:
                snapshot = len(audit.ranks), dict(audit.coverage)
                try:
                    wyscout_2017(sources, audit, league)
                except ERR:
                    del audit.ranks[snapshot[0]:]
                    audit.coverage = snapshot[1]
                    for metric in CHINESE.keys() - {"standings", "team_goals"}:
                        audit.mark(league, "2017/2018", metric, "缺数据", "本次未取得完整的逐场事件归档", WYSCOUT)
            selected.append((league, 2017))
    any_failure = bool(audit.logs)
    batch = "batch-" + now().strftime("%Y%m%dT%H%M%S%f")
    output = deliver(audit, sources, args.output_dir, batch, selected)
    print(output)
    print(Counter(row["status"] for row in audit.coverage.values()))
    for item in audit.logs:
        print(item, file=sys.stderr)
    return int(any_failure)


if __name__ == "__main__":
    raise SystemExit(main())
