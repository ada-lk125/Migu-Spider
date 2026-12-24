"""Aggregate league results and reconcile the official English standings."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from itertools import permutations

from sources import EVIDENCE, FJELSTUL, HANDBOOK, OPENFOOTBALL, ROOT, csv_rows

STANDING_FIELDS = ("position", "played", "wins", "draws", "losses", "goals_for", "goals_against", "goal_difference", "points")
TALLY_FIELDS = STANDING_FIELDS[1:8]
ARSENAL_CORRECTION = "https://www.premierleague.com/es/news/1277993"
POINT_ADJUSTMENTS = {1996: {"middlesbrough": -3}, 2009: {"portsmouth": -9}}
STANDING_SOURCE = f"{FJELSTUL}/standings.csv"
MATCH_SOURCE = f"{FJELSTUL}/matches.csv"


def club_key(value):
    name = unicodedata.normalize("NFKD", value.casefold()).encode("ascii", "ignore").decode()
    name = re.sub(r"\s+a?fc$", "", name).replace("&", "and")
    key = re.sub("[^a-z0-9]", "", name)
    return {"afcbournemouth": "bournemouth"}.get(key, key)


def season_name(year):
    return f"{year}/{year + 1}"


def replay(fixtures, clubs):
    if set(fixtures) != set(permutations(clubs, 2)):
        raise ValueError("expected exactly one home game per ordered club pairing")
    tally = defaultdict(Counter)
    for (home, away), (home_goals, away_goals) in fixtures.items():
        if min(home_goals, away_goals) < 0:
            raise ValueError("negative score")
        for team, goals, conceded in ((home, home_goals, away_goals), (away, away_goals, home_goals)):
            row = tally[team]
            row["played"] += 1
            row["wins"] += goals > conceded
            row["draws"] += goals == conceded
            row["losses"] += goals < conceded
            row["goals_for"] += goals
            row["goals_against"] += conceded
            row["goal_difference"] += goals - conceded
    return tally


def epl_inputs(sources):
    def load_by_year(table):
        result = defaultdict(list)
        for row in sources.fjelstul(table):
            if row["division"] == "Premier League" and row["tier"] == "1":
                result[int(row["season"])].append(row)
        return result

    official = defaultdict(dict)
    path = EVIDENCE / "英超官方手册对照值.csv"
    for row in csv_rows(path):
        official[int(row["season_start"])][club_key(row["team"])] = row
    return load_by_year("standings"), load_by_year("matches"), official


def reconcile_epl(year, inputs, sources, audit):
    tables, matches, official = inputs
    original = tables[year]
    season = season_name(year)
    expected = 22 if year < 1995 else 20
    clubs = {r["team_id"]: r["team_name"] for r in original}
    named = {club_key(name): team_id for team_id, name in clubs.items()}
    if (len(original), len(clubs), len(named), len(official[year])) != (expected,) * 4:
        raise ValueError(f"{season}: mismatched league-team count")
    if sorted(int(row["position"]) for row in original) != list(range(1, expected + 1)):
        raise ValueError(f"{season}: invalid standings positions")

    primary = {
        (r["home_team_id"], r["away_team_id"]): (int(r["home_team_score"]), int(r["away_team_score"]))
        for r in matches[year]
    }
    if len(primary) != len(matches[year]):
        raise ValueError(f"{season}: duplicate fixtures in Fjelstul")
    other = {}
    for record in sources.openfootball(year):
        key = named[club_key(record["Team 1"])], named[club_key(record["Team 2"])]
        score = re.fullmatch(r"(\d+)-(\d+)", record["FT"])
        if key in other or not score:
            raise ValueError(f"{season}: malformed or duplicate OpenFootball fixture {key}")
        other[key] = int(score[1]), int(score[2])
    if primary != other:
        delta = [(key, primary.get(key), other.get(key)) for key in primary.keys() | other.keys() if primary.get(key) != other.get(key)]
        for key, value, against in delta:
            audit.compare("EPL", season, "standings", "/".join(key), "scoreline", value, against,
                          MATCH_SOURCE, OPENFOOTBALL)
        raise ValueError(f"{season}: {len(delta)} fixture discrepancies")
    tally = replay(primary, clubs)

    rows = []
    for source in sorted(original, key=lambda row: int(row["position"])):
        team_id = source["team_id"]
        name = source["team_name"]
        key = club_key(name)
        ref = official[year][key]
        adjusted = POINT_ADJUSTMENTS.get(year, {}).get(key, 0)
        if int(source["point_adjustment"]) != adjusted:
            raise ValueError(f"{season}: unexplained point adjustment for {name}")
        official_link = f"{HANDBOOK}#page={ref['pdf_page']}"
        effective = {}
        for field in STANDING_FIELDS:
            actual = int(source[field])
            benchmark = int(ref[field])
            correction = (year == 2018 and key == "arsenal" and field in {"goals_for", "goals_against", "goal_difference"})
            if correction:
                alternate = {"goals_for": 73, "goals_against": 51, "goal_difference": 22}[field]
                audit.compare("EPL", season, "standings", team_id, field, actual, benchmark,
                              STANDING_SOURCE, official_link,
                              resolution="采信两套逐场赛果及英超同期文章", correction_url=ARSENAL_CORRECTION)
                benchmark = alternate
            evidence = ARSENAL_CORRECTION if correction else official_link
            audit.compare("EPL", season, "standings", team_id, field, actual, benchmark, STANDING_SOURCE, evidence)
            effective[field] = actual
            if field in TALLY_FIELDS and actual != tally[team_id][field]:
                audit.compare("EPL", season, "standings", team_id, field, actual, tally[team_id][field],
                              STANDING_SOURCE, OPENFOOTBALL)
                raise ValueError(f"{season}: {name} {field} disagrees with replay")
            if actual != benchmark:
                raise ValueError(f"{season}: {name} {field} disagrees with official reference")
        if effective["points"] != 3 * effective["wins"] + effective["draws"] + adjusted:
            raise ValueError(f"{season}: {name} points fail replay")
        rows.append({
            "league": "EPL", "season": season, "team_id": f"fjelstul:{team_id}", "team": name,
            **effective, "point_adjustment": adjusted, "source": STANDING_SOURCE,
            "reference": official_link, "internal_team_id": "",
        })
    if year == 2018:
        assert [(row["team"], row["points"]) for row in rows[:2]] == [
            ("Manchester City", 98), ("Liverpool", 97)
        ]
        assert sum(row["goals_for"] for row in rows) == 1072
    return rows, primary
