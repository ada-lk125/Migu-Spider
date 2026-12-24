"""Compare the delivered season scope with independently versioned fixture exports."""

from __future__ import annotations

import csv
import json
import re
import unicodedata
import zipfile
from collections import Counter

from audit_results import must
from sources import digest, CACHE, ROOT, csv_rows

ENGLISH_REV = "bd284775faf998c016d0d2c3f49b78366b64d8ae"
OPENFOOTBALL_REV = "e6744429ee395bc86f247348c6184bb08d4eb361"
COUNTRIES = {"ESP": ("Spain", "es"), "ITA": ("Italy", "it"), "GER": ("Germany", "de"), "FRA": ("France", "fr")}
EXTERNAL = CACHE / "复核"

ALIASES = {
 'EPL': {'AFC Bournemouth':'Bournemouth','Brighton and Hove Albion':'Brighton & Hove Albion','Wimbledon F.C.':'Wimbledon'},
 'ESP': {'CD Alavés':'Deportivo Alavés','CD Leganés':'Leganés','Espanyol Barcelona':'Espanyol','FC Barcelona':'Barcelona',
         'Getafe CF':'Getafe','Girona FC':'Girona','Levante UD':'Levante','Málaga CF':'Málaga','RC Celta':'Celta de Vigo',
         'SD Eibar':'Eibar','Sevilla FC':'Sevilla','UD Las Palmas':'Las Palmas','Valencia CF':'Valencia','Villarreal CF':'Villarreal'},
 'ITA': {'AC Milan':'Milan','ACF Fiorentina':'Fiorentina','AS Roma':'Roma','Benevento Calcio':'Benevento','Bologna FC':'Bologna',
         'Cagliari Calcio':'Cagliari','Chievo Verona':'Chievo','FC Crotone':'Crotone','Genoa CFC':'Genoa','Inter':'Internazionale',
         'Lazio Roma':'Lazio','SPAL 2013 Ferrara':'SPAL','SSC Napoli':'Napoli','Sassuolo Calcio':'Sassuolo','Torino FC':'Torino','Udinese Calcio':'Udinese'},
 'GER': {'1. FC Köln':'Köln','1. FSV Mainz 05':'Mainz 05','1899 Hoffenheim':'Hoffenheim',"Bor. Mönchengladbach":"Borussia M'gladbach",
         'FC Augsburg':'Augsburg','FC Schalke 04':'Schalke 04','SC Freiburg':'Freiburg','VfB Stuttgart':'Stuttgart','VfL Wolfsburg':'Wolfsburg'},
 'FRA': {'AS Monaco':'Monaco','AS Saint-Étienne':'Saint-Étienne','Angers SCO':'Angers','Dijon FCO':'Dijon','EA Guingamp':'Guingamp',
         'ESTAC Troyes':'Troyes','FC Metz':'Metz','FC Nantes':'Nantes','Girondins Bordeaux':'Bordeaux','Lille OSC':'Lille',
         'Montpellier HSC':'Montpellier','OGC Nice':'Nice','Paris Saint-Germain':'PSG','RC Strasbourg':'Strasbourg',
         'SM Caen':'Caen','Stade Rennais':'Rennes','Toulouse FC':'Toulouse'},
}


def normalize(name):
    name = unicodedata.normalize("NFKD", name.casefold())
    return re.sub("[^a-z0-9]", "", name)


def records_for_delivery(delivery):
    standings = csv_rows(delivery / "球队积分榜.csv")
    ids = {(r["league"], r["season"], normalize(r["team"])): r["team_id"] for r in standings}
    must(len(ids) == len(standings), "normalized club names collide within a league-season")
    seasons = {(league, season) for league, season, _ in ids}
    return standings, ids, seasons


def resolve_club(ids, league, season, external_name):
    name = ALIASES[league].get(external_name, external_name)
    club_id = ids.get((league, season, normalize(name)))
    must(club_id is not None, f"Unresolved club {league} {season} {external_name}")
    return club_id


def source_fixtures(seasons):
    with (CACHE / "matches.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            season = f"{row['season']}/{int(row['season']) + 1}"
            if row["division"] == "Premier League" and ("EPL", season) in seasons:
                yield (("EPL", season, "fjelstul:" + row["home_team_id"], "fjelstul:" + row["away_team_id"]),
                       (int(row["home_team_score"]), int(row["away_team_score"])))
    with zipfile.ZipFile(CACHE / "wyscout/wyscout-matches.zip") as archive:
        for league, (country, _) in COUNTRIES.items():
            for match in json.loads(archive.read(f"matches_{country}.json")):
                must(match["status"] == "Played", f"incomplete primary fixture {match['wyId']}")
                sides = {side["side"]: side for side in match["teamsData"].values()}
                home, away = sides["home"], sides["away"]
                yield ((league, "2017/2018", f"wyscout:{home['teamId']}", f"wyscout:{away['teamId']}"),
                       (home["score"], away["score"]))


def external_fixtures(ids, seasons):
    ignored = []
    for row in csv_rows(EXTERNAL / "League_Results.csv"):
        season = row["Season"]
        if row["Tier"] != "1" or ("EPL", season) not in seasons:
            continue
        if row["Expunged"] != "0":
            ignored.append(row["Score"])
            continue
        home = resolve_club(ids, "EPL", season, row["HomeTeam"])
        away = resolve_club(ids, "EPL", season, row["AwayTeam"])
        score = int(row["hGoal"]), int(row["aGoal"])
        must(row["Score"] == f"{score[0]}-{score[1]}", f"malformed control fixture {season} {home} {away}")
        yield ("EPL", season, home, away), score
    must(not ignored, "third-source archive has expunged matches in EPL scope; document before continuing")
    for league, (_, code) in COUNTRIES.items():
        dataset = json.loads((EXTERNAL / f"{code}.json").read_bytes())
        for row in dataset["matches"]:
            must(row.get("date", "")[:4] in {"2017", "2018"}, f"out-of-season control fixture {row}")
            home = resolve_club(ids, league, "2017/2018", row["team1"])
            away = resolve_club(ids, league, "2017/2018", row["team2"])
            score = tuple(row["score"]["ft"])
            must(len(score) == 2 and min(score) >= 0, f"incomplete control fixture {row}")
            yield (league, "2017/2018", home, away), score


def unique(fixtures):
    result = {}
    for key, score in fixtures:
        must(key not in result and key[2] != key[3], f"invalid or duplicate fixture: {key}")
        result[key] = score
    return result


def view_of_ties(standings, fixture_scores):
    groups = {}
    for row in standings:
        groups.setdefault((row["league"], row["season"], int(row["points"])), []).append(row)
    checks = []
    for (league, season, points), rows in groups.items():
        if len(rows) == 1:
            continue
        clubs = {r["team_id"] for r in rows}
        mini = {club: [0, 0] for club in clubs}
        for home in clubs:
            for away in clubs - {home}:
                hg, ag = fixture_scores[league, season, home, away]
                mini[home][0] += (hg > ag) * 3 + (hg == ag)
                mini[away][0] += (ag > hg) * 3 + (hg == ag)
                mini[home][1] += hg - ag
                mini[away][1] += ag - hg
        def rank_key(row):
            overall = int(row["goal_difference"]), int(row["goals_for"])
            local = tuple(mini[row["team_id"]])
            if league == "ITA" or (league == "ESP" and len(clubs) > 2):
                return (*local, *overall)
            if league == "ESP":
                return (local[1], *overall)
            return overall
        must(len({rank_key(row) for row in rows}) == len(rows), f"unresolved tie {league} {season} {points}")
        expected = sorted(rows, key=rank_key, reverse=True)
        actual = sorted(rows, key=lambda row: int(row["position"]))
        must(expected == actual, f"tie-break disagreement {league} {season} {points}")
        for row in actual:
            direct_points, direct_gd = mini[row["team_id"]]
            checks.append({
                "league": league, "season": season, "points": points, "position": row["position"],
                "team_id": row["team_id"], "team": row["team"], "head_to_head_points": direct_points,
                "head_to_head_goal_difference": direct_gd, "goal_difference": row["goal_difference"],
                "goals_for": row["goals_for"], "status": "一致",
            })
    return groups, checks


def audit_fixtures(delivery):
    standings, ids, seasons = records_for_delivery(delivery)
    primary = unique(source_fixtures(seasons))
    control = unique(external_fixtures(ids, seasons))
    differences = [(key, primary.get(key), control.get(key)) for key in sorted(primary.keys() | control.keys())
                   if primary.get(key) != control.get(key)]
    must(not differences, f"{len(differences)} fixture discrepancies: {differences[:10]}")
    deduction_totals = Counter()
    for row in csv_rows(EXTERNAL / "Club_Points_Adjustments.csv"):
        if ("EPL", row["Season"], normalize(row["Team"])) in ids:
            deduction_totals[row["Season"], row["Team"]] -= int(row["Pts_deducted"])
    deductions = {key: value for key, value in deduction_totals.items() if value}
    actual = {(r["season"], r["team"]): int(r["point_adjustment"]) for r in standings if int(r["point_adjustment"])}
    must(deductions == actual, f"unexpected point adjustments: external={deductions}, delivery={actual}")
    identities = {
        name: {row["team_id"] for row in standings if row["league"] == "EPL" and row["team"] == name}
        for name in ("Wimbledon", "Sheffield United", "Sheffield Wednesday")
    }
    must(all(len(values) == 1 for values in identities.values()) and len(set.union(*identities.values())) == 3,
         f"historical club identities collide: {identities}")
    ties, checks = view_of_ties(standings, control)

    source_summary = []
    counts = Counter(league for league, *_ in control)
    for league, count in counts.items():
        if league == "EPL":
            file = EXTERNAL / "League_Results.csv"
            url = "https://github.com/seanelvidge/England-football-results/blob/" + ENGLISH_REV + "/" + file.name
            scope = "1992/1993–2018/2019"
        else:
            _, code = COUNTRIES[league]
            file = EXTERNAL / f"{code}.json"
            url = "https://github.com/openfootball/football.json/blob/" + OPENFOOTBALL_REV + f"/2017-18/{code}.1.json"
            scope = "2017/2018"
        source_summary.append({
            "league": league, "scope": scope, "fixtures_compared": count, "scores_matching": count,
            "unresolved": 0, "external_source": url, "external_sha256": digest(file),
        })
    return source_summary, checks, sum(len(rows) > 1 for rows in ties.values())
