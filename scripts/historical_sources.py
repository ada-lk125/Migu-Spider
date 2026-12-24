"""Pinned inputs and actual collection for the historical extension."""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlencode

from sources import Sources, SourceError

PL_API = "https://footballapi.pulselive.com/football"
PL_SCOPE = "https://www.premierleague.com/en/stats/clarification"
OPTA = "https://www.statsperform.com/opta-event-definitions/"
OPENPLAY = "https://github.com/nlbair/openplay/releases/download/data-v0.1.0"
OPEN_DOC = "https://github.com/nlbair/openplay/blob/ac0bd9a/DATA_DICTIONARY.md"
FIELDS = {
    "player_saves": ("players", "saves"),
    "player_shots_on_target": ("players", "ontarget_scoring_att"),
    "player_key_passes": ("players", "total_att_assist"),
    "team_saves": ("teams", "saves"),
    "appearances": ("players", "appearances"),
    "assists": ("players", "goal_assist"),
    "team_shots_on_target": ("teams", "ontarget_scoring_att"),
}


def source_json(sources, relative, url):
    file = sources.fetch(relative, url, validator=json.loads)
    return json.loads(file.read_bytes())


def pl_seasons(sources):
    data = source_json(sources, "扩展/pulse/seasons.json", f"{PL_API}/competitions/1/compseasons?page=0&pageSize=50")
    seasons = {int(row["label"][:4]): int(row["id"]) for row in data["content"]
               if len(row["label"]) == 7 and row["label"][:4].isdigit()}
    if not set(range(1992, 2019)) <= seasons.keys():
        raise SourceError("Premier League season IDs are incomplete")
    return seasons


def pl_ranked(sources, year, season_id, field, team_id=None):
    subject, raw_field = FIELDS[field]
    query = {"page": 0, "pageSize": 1000, "compSeasons": season_id, "comps": 1, "altIds": "true"}
    suffix = "" if team_id is None else f"-team{team_id}"
    if team_id is not None:
        query["teams"] = team_id
    url_base = f"{PL_API}/stats/ranked/{subject}/{raw_field}"
    rows, count, urls = [], None, []
    while True:
        page = query["page"]
        url = f"{url_base}?{urlencode(query)}"
        data = source_json(sources, f"扩展/pulse/{year}/{subject}-{raw_field}{suffix}-{page}.json", url)["stats"]
        meta = data["pageInfo"]
        if count is None:
            count = meta["numEntries"]
        if meta["page"] != page or count != meta["numEntries"] or any(row["name"] != raw_field for row in data["content"]):
            raise SourceError(f"inconsistent Premier League page {year} {field} {page}")
        rows.extend(data["content"])
        urls.append(url)
        if page + 1 >= meta["numPages"]:
            break
        query["page"] += 1
    if len(rows) != count:
        raise SourceError(f"incomplete Premier League pagination {year} {field}: {len(rows)}/{count}")
    return rows, urls


def openplay_file(sources, name, checksums):
    expected = checksums[name]

    def validate(content):
        if hashlib.sha256(content).hexdigest() != expected:
            raise SourceError(f"Openplay published hash differs: {name}")

    return sources.fetch(f"扩展/openplay/{name}", f"{OPENPLAY}/{name}", validator=validate)


def pl_teams(sources, year, season_id):
    url = f"{PL_API}/teams?pageSize=50&compSeasons={season_id}&comps=1&altIds=true"
    payload = source_json(sources, f"扩展/pulse/{year}/clubs.json", url)
    if len(payload["content"]) != payload["pageInfo"]["numEntries"]:
        raise SourceError(f"Premier League club list is incomplete: {year}")
    return payload["content"]


def collect_pulse():
    seasons = pl_seasons(Sources())
    jobs = [(year, field) for year in range(2018, 1991, -1) for field in FIELDS
            if year >= 2006 or field not in {"appearances", "assists", "team_shots_on_target"}]

    def one(year, field):
        rows, _ = pl_ranked(Sources(), year, seasons[year], field)
        return len(rows)

    # Finish the pilot first and check the remaining seasons in descending order.
    for years in (range(2018, 2017, -1), range(2017, 1991, -1)):
        with ThreadPoolExecutor(max_workers=5) as pool:
            pending = {pool.submit(one, year, field): (year, field) for year, field in jobs if year in years}
            for task in as_completed(pending):
                year, field = pending[task]
                try:
                    print(year, field, task.result(), flush=True)
                except (SourceError, OSError, ValueError, KeyError) as error:
                    print(year, field, "ERROR", error, flush=True)


def collect_club_saves():
    seasons = pl_seasons(Sources())
    jobs = []
    for year in range(2018, 2005, -1):
        for team in pl_teams(Sources(), year, seasons[year]):
            jobs.append((year, int(team["id"])))

    def one(year, club):
        rows, _ = pl_ranked(Sources(), year, seasons[year], "player_saves", club)
        return len(rows)

    with ThreadPoolExecutor(max_workers=5) as pool:
        pending = {pool.submit(one, year, club): (year, club) for year, club in jobs}
        for task in as_completed(pending):
            year, club = pending[task]
            try:
                print(year, club, task.result(), flush=True)
            except (SourceError, OSError, ValueError, KeyError) as error:
                print(year, club, "ERROR", error, flush=True)


def collect_worldcup(*, offline=False):
    from 世界杯.core import RAW, FJ, FIFA_MIRROR, YEARS

    STATSBOMB = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
    INDEX = RAW / "采集索引.json"
    OPTIONS = [(f"fjelstul-{n}.csv", f"{FJ}{n}.csv") for n in ("group_standings", "groups", "award_winners")]
    OPTIONS += [(f"fifa归档-{n}.csv", f"{FIFA_MIRROR}{n}.csv") for n in ("results","schedule")]
    OPTIONS += [(f"fifa18-{n}.json", f"https://fdh-api.fifa.com/v1/stats/season/254645/{endpoint}.json")
                for n, endpoint in (("players", "players"), ("teams", "teams"))]
    OPTIONS += [(f"sb-{year}-matches.json", f"{STATSBOMB}/matches/43/{sid}.json")
                for year,sid in ((1990,55),(1986,54),(1974,51),(1970,272),(1962,270),(1958,269))]
    OPTIONS += [(f"of-{year}.json", f"https://raw.githubusercontent.com/openfootball/worldcup.json/master/{year}/worldcup.json")
                for year in YEARS]
    OPTIONS += [("international-scores.csv", "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"),
                ("fifa18-technical.pdf","https://img.fifa.com/image/upload/evdvpfdkueqrdlbbrrus.pdf"),
                ("fifa18-api.json","https://api.fifa.com/api/v3/calendar/matches?idCompetition=17&idSeason=254645&count=100"),
                ("fifa-archive-index.html","https://www.fifa.com/en/tournaments/mens/worldcup"),
                ("sb-specification.pdf","https://raw.githubusercontent.com/statsbomb/open-data/master/doc/StatsBomb%20Open%20Data%20Specification%20v1.1.pdf")]
    OPTIONS += [(f"espn-{year}.json", f"https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/scoreboard?dates={year}0601-{year}0831&limit=200")
                for year in (2018,2014,2010,2006,2002)]


    def fetch(task):
        name, url = task
        sources = Sources(cache=RAW, offline=offline)
        validator = json.loads if name.endswith(".json") else None
        try:
            sources.fetch(name, url, validator=validator)
        except (OSError, ValueError, SourceError) as error:
            return dict(file=name, url=url, status=str(error))
        receipt = sources.receipts[name]
        return dict(file=name, url=url, bytes=receipt["bytes"], sha256=receipt["sha256"], status="取得")

    entries = {row["file"]: row for row in json.loads(INDEX.read_bytes())} if INDEX.is_file() else {}

    def collect(tasks):
        with ThreadPoolExecutor(max_workers=9) as pool:
            for row in pool.map(fetch, tasks):
                if row["status"] == "取得" or not offline or row["file"] not in entries:
                    entries[row["file"]] = row

    collect(OPTIONS)
    collect((f"sb-event-{row['match_id']}.json", f"{STATSBOMB}/events/{row['match_id']}.json")
            for year in YEARS
            if (path := RAW / f"sb-{year}-matches.json").is_file()
            for row in json.loads(path.read_bytes()))
    if not offline:
        INDEX.write_text(json.dumps(list(entries.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    return list(entries.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect-pulse", action="store_true")
    parser.add_argument("--collect-club-saves", action="store_true")
    args = parser.parse_args()
    if args.collect_pulse:
        collect_pulse()
    if args.collect_club_saves:
        collect_club_saves()
