"""Independently audit the two data tables delivered for review."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from sources import EVIDENCE, CACHE, ROOT, csv_rows
from delivery_layout import complete_batch

MATCH_COUNTS = "https://www.premierleague.com/en/news/3490140"
CHAMPIONS = "https://www.premierleague.com/en/premier-league-explained"
ADJUSTMENTS = {("1996/1997", "Middlesbrough"): -3, ("2009/2010", "Portsmouth"): -9}
WYS_COUNTRIES = {"ESP": "Spain", "ITA": "Italy", "GER": "Germany", "FRA": "France"}


def must(condition, message):
    if not condition:
        raise ValueError(message)


def insertion_rows(seasons):
    with (CACHE / "matches.csv").open(encoding="utf-8-sig", newline="") as file:
        for r in csv.DictReader(file):
            year = int(r["season"])
            season = f"{year}/{year + 1}"
            if r["division"] == "Premier League" and ("EPL", season) in seasons:
                yield ("EPL", season, f"fjelstul:{r['home_team_id']}", f"fjelstul:{r['away_team_id']}",
                       int(r["home_team_score"]), int(r["away_team_score"]))
    with zipfile.ZipFile(CACHE / "wyscout/wyscout-matches.zip") as archive:
        for league, country in WYS_COUNTRIES.items():
            matches = json.loads(archive.read(f"matches_{country}.json"))
            for match in matches:
                home, away = sorted(match["teamsData"].values(), key=lambda x: x["side"], reverse=True)
                must((home["side"], away["side"]) == ("home", "away"), match["label"])
                yield (league, "2017/2018", f"wyscout:{home['teamId']}", f"wyscout:{away['teamId']}",
                       int(home["score"]), int(away["score"]))


def compare_raw_scores(seasons):
    with sqlite3.connect(":memory:") as db:
        db.execute("""
            CREATE TABLE matches (
                league TEXT, season TEXT, home TEXT, away TEXT, hg INTEGER, ag INTEGER,
                PRIMARY KEY (league, season, home, away),
                CHECK(home <> away AND hg >= 0 AND ag >= 0)
            )
        """)
        db.executemany("INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?)", insertion_rows(seasons))
        fixture_counts = dict(
            ((league, season), count)
            for league, season, count in db.execute("SELECT league, season, COUNT(*) FROM matches GROUP BY league, season")
        )
        tally = dict(
            ((league, season, team), (played, wins, draws, losses, goals_for, goals_against))
            for league, season, team, played, wins, draws, losses, goals_for, goals_against in db.execute("""
                WITH sides AS (
                    SELECT league, season, home AS team, hg AS scored, ag AS conceded FROM matches
                    UNION ALL
                    SELECT league, season, away, ag, hg FROM matches
                )
                SELECT league, season, team, COUNT(*), SUM(scored > conceded), SUM(scored = conceded),
                       SUM(scored < conceded), SUM(scored), SUM(conceded)
                FROM sides
                GROUP BY league, season, team
            """)
        )
    return fixture_counts, tally


def verify_source_receipts(folder):
    folder = complete_batch(folder)
    records = csv_rows(folder / "来源取数记录.csv")
    for entry in records:
        data = (CACHE / entry["file"]).read_bytes()
        must(len(data) == int(entry["bytes"]), f"cached size {entry['file']}")
        must(hashlib.sha256(data).hexdigest() == entry["sha256"], f"cached hash {entry['file']}")
    return len(records)


def audit_results(folder):
    folder = complete_batch(folder)
    standings = csv_rows(folder / "球队积分榜.csv")
    goals = [row for row in csv_rows(folder / "球队统计榜.csv") if row["metric"] == "team_goals"]
    coverage = csv_rows(folder / "覆盖矩阵.csv")
    baseline = {row["season"]: row for row in csv_rows(EVIDENCE / "英超官方赛季总计与冠军.csv")}
    expected_seasons = {("EPL", season) for season in baseline} | {(code, "2017/2018") for code in WYS_COUNTRIES}
    fixture_counts, scores = compare_raw_scores(expected_seasons)
    must(set(fixture_counts) == expected_seasons, "fixture season coverage")
    must(len(expected_seasons) == 31, "expected 31 league-seasons")
    pass_scope = {(row["league"], row["season"], row["metric"]) for row in coverage
                  if row["status"] == "已通过" and row["metric"] in {"standings", "team_goals"}}
    must(pass_scope == {(*key, metric) for key in expected_seasons for metric in ("standings", "team_goals")},
         "accepted scope disagrees with results")

    clubs = {}
    grouped = defaultdict(list)
    adjustments = {}
    for row in standings:
        key = row["league"], row["season"], row["team_id"]
        must(key not in clubs, f"duplicate club {key}")
        compared = tuple(int(row[f]) for f in ("played", "wins", "draws", "losses", "goals_for", "goals_against"))
        must(scores[key] == compared, f"raw score tally mismatch {key}")
        played, wins, draws, losses, scored, conceded = compared
        adjustment = int(row["point_adjustment"])
        if adjustment:
            adjustments[row["season"], row["team"]] = adjustment
        must(played == wins + draws + losses, f"games {key}")
        must(int(row["goal_difference"]) == scored - conceded, f"goal difference {key}")
        must(int(row["points"]) == 3 * wins + draws + adjustment, f"points {key}")
        grouped[key[:2]].append(row)
        clubs[key] = row
    must(set(scores) == set(clubs), "raw score and tables cover different clubs")
    must(adjustments == ADJUSTMENTS, "historical point deductions")

    ranked = {}
    for row in goals:
        key = row["league"], row["season"], row["entity_id"]
        must(key not in ranked and row["metric"] == "team_goals" and row["unit"] == "count", f"unexpected metric or duplicate {key}")
        must(row["entity"] == clubs[key]["team"] and row["value"] == clubs[key]["goals_for"], f"goals disagree {key}")
        ranked[key] = int(row["rank"])
    must(set(clubs) == set(ranked), "goal tables cover a different set of clubs")

    review_rows = []
    for (league, season), rows in grouped.items():
        rows = sorted(rows, key=lambda row: int(row["position"]))
        club_count = len(rows)
        count = fixture_counts[league, season]
        must(count == club_count * (club_count - 1), f"round-robin mismatch {league} {season}")
        must(all(int(row["played"]) == 2 * (club_count - 1) for row in rows), f"club match count {league} {season}")
        must([int(row["position"]) for row in rows] == list(range(1, club_count + 1)), f"positions {league} {season}")
        points = [int(row["points"]) for row in rows]
        must(points == sorted(points, reverse=True), f"point order {league} {season}")
        scored = [int(row["goals_for"]) for row in rows]
        total = sum(scored)
        must(total == sum(int(row["goals_against"]) for row in rows), f"team goals balance {league} {season}")
        higher = Counter(scored)
        for row, value in zip(rows, scored):
            expected_rank = 1 + sum(quantity for other, quantity in higher.items() if other > value)
            must(ranked[league, season, row["team_id"]] == expected_rank, f"goal rank {league} {season} {row['team']}")
        if league == "EPL":
            known = baseline[season]
            must((count, total, rows[0]["team"]) == (int(known["matches"]), int(known["goals"]), known["champion"]),
                 f"official EPL season totals or champion mismatch {season}")
        review_rows.append((league, season, club_count, count, total, rows[0]["team"]))

    position_checks = {
        ("EPL", "2018/2019", "Manchester City"): (1, 98, 95, 23),
        ("EPL", "2018/2019", "Liverpool"): (2, 97, 89, 22),
        ("EPL", "2018/2019", "Arsenal"): (5, 70, 73, 51),
        ("ESP", "2017/2018", "Espanyol"): (11, 49, 36, 42),
        ("ESP", "2017/2018", "Real Sociedad"): (12, 49, 66, 59),
        ("ITA", "2017/2018", "Internazionale"): (4, 72, 66, 30),
        ("ITA", "2017/2018", "Lazio"): (5, 72, 89, 49),
        ("GER", "2017/2018", "Hannover 96"): (13, 39, 44, 54),
        ("FRA", "2017/2018", "PSG"): (1, 93, 108, 29),
    }
    key_check = {(row["league"], row["season"], row["team"]): row for row in standings}
    for key, expected in position_checks.items():
        values = tuple(int(key_check[key][col]) for col in ("position", "points", "goals_for", "goals_against"))
        must(values == expected, f"historical reference point {key}")
    return review_rows, len(clubs), len(position_checks), verify_source_receipts(folder)


def write_review(path, folder, results, teams, samples, receipts):
    matches = sum(row[3] for row in results)
    status = Counter(row["status"] for row in csv_rows(folder / "覆盖矩阵.csv")
                     if (row["league"], row["season"]) == ("EPL", "2018/2019"))
    sample_status = "、".join(f"{count} 项{state}" for state, count in status.items())
    lines = [
        "# 交付数据二次复核", "",
        f"复核批次 **{folder.resolve().name}**。", "",
        f"- 对 **{len(results)} 个联赛赛季、{matches:,} 场比赛**重新汇总。",
        f"- **{teams} 条积分榜记录、{teams} 条球队进球榜记录**全部通过数值核对。",
        "- 逐队比对胜平负、得失球、净胜球、积分和扣分。逐队重新计算进球榜排名，并列保留等名次。",
        f"- 逐一校验 **{receipts} 个**来源缓存的 SHA-256，并检查 **{samples} 个**跨联赛关键名次和积分对照点。",
        "- 英超 27 个赛季的场次、总进球和冠军全部与英超官网历年公布值吻合。"
        f"[总场次与总进球]({MATCH_COUNTS}) · [历年冠军]({CHAMPIONS})",
        "- 西甲西班牙人与皇家社会、意甲国际米兰与拉齐奥同分的名次均通过复核。[西甲赛季最终榜](https://datencenter.dfb.de/en/data-center/la-liga/2017-2018/current) · [欧足联意甲赛季最终榜](https://editorial.uefa.com/resources/0249-0f842e04cad1-7fc8332b4532-1000/first_division_clubs_in_europe_2018_19.pdf#page=56)",
        f"- 英超 2018/2019 样板共 {sum(status.values())} 项，包括{sample_status}。",
        "", "## 按赛季对账", "", "| 联赛 | 赛季 | 球队 | 比赛 | 总进球 | 冠军 |",
        "|---|---|---:|---:|---:|---|",
    ]
    for league, season, count, fixture_count, total, champion in results:
        lines.append(f"| {league} | {season} | {count} | {fixture_count} | {total} | {champion} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delivery", type=Path, default=ROOT / "英超" / "审核资料")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit_results(args.delivery)
    if args.output:
        write_review(args.output, args.delivery, *report)
    print(f"Reconciled {len(report[0])} season tables and {report[1]} teams for each delivery dataset.")


if __name__ == "__main__":
    main()
