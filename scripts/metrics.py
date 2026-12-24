"""Season metrics with explicit league, source, and validation scope."""

from __future__ import annotations

import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sources import EVIDENCE, ROOT, csv_rows
from standings import club_key, replay, season_name

FOOTY = "https://footystats.org/api/tutorials"
FOOTY_TEST = "公开测试样本，仅供数据复核"
WYSCOUT = "https://doi.org/10.6084/m9.figshare.c.4415000.v2"
WYSCOUT_USAGE = "CC BY 4.0，使用时保留署名及改编说明"
UEFA = (
    "https://editorial.uefa.com/resources/0249-0f842e04cad1-7fc8332b4532-1000/"
    "first_division_clubs_in_europe_2018_19.pdf"
)
HANNOVER_REFERENCE = "https://www.bundesliga.com/en/bundesliga/matchday/2017-2018/4/hannover-96-vs-hamburger-sv/table"
MISSING_DE_BRUYNE_GOAL = "https://www.premierleague.com/en/match/918955/chelsea-vs-manchester-city"
JESUS_OFFICIAL_TOTALS = "https://www.premierleague.com/en/news/2669082"
DIGNES_OFFICIAL_TOTALS = "https://www.premierleague.com/en/news/2455940"
OFFICIAL_2018_GOALS = "https://www.premierleague.com/en/stats/top/players/yellow-cards/2018-19"
OFFICIAL_2018_ASSISTS = "https://www.premierleague.com/en/stats/top/players?season=2018&statMetric=goalAssists"
OPTA_DEFINITIONS = "https://www.statsperform.com/opta-event-definitions/"
AS_2018_DEFENCE = "https://as.com/resultados/futbol/inglaterra/2018_2019/ranking/equipos"
DEFENCE_AVERAGES = "https://www.withqwerty.com/research/the-enclosure-methods/"
DEFENCE_METRICS = {
    "team_successful_interceptions": ("interceptions", "intercepciones", "拦截"),
    "team_successful_clearances": ("clearances", "despejes", "解围"),
}
AS_CLUB_ALIASES = {
    "newcastle": "newcastleunited", "wolves": "wolverhamptonwanderers", "brighton": "brightonandhovealbion",
    "westham": "westhamunited", "leicester": "leicestercity", "mcity": "manchestercity",
    "munited": "manchesterunited", "tottenham": "tottenhamhotspur",
}

CHINESE = {
    "standings": "球队积分榜", "player_goals": "球员进球", "player_saves": "球员扑救",
    "player_assists": "球员助攻", "player_shots_on_target": "球员射正", "player_key_passes": "球员关键传球",
    "team_goals": "球队进球", "team_saves": "球队扑救", "team_possession": "球队控球率",
    "team_successful_interceptions": "球队成功拦截", "team_successful_clearances": "球队成功解围",
}
COUNTRIES = {
    "EPL": ("England", 364, 181150, 20),
    "ESP": ("Spain", 795, 181144, 20),
    "ITA": ("Italy", 524, 181248, 20),
    "GER": ("Germany", 426, 181137, 18),
    "FRA": ("France", 412, 181189, 20),
}
GOLDEN = "https://www.premierleague.com/en/news/1215671"
HAZARD = "https://www.premierleague.com/en/news/1215978"
SEASON_AWARDS = "https://www.premierleague.com/en/news/686479"
MAN_CITY_POSSESSION = "https://www.premierleague.com/en/news/3450189"
SAVE_REFS = {
    "Jack Butland": (145, "https://www.premierleague.com/en/news/694830"),
    "Lukasz Fabianski": (137, "https://www.premierleague.com/es/news/758747"),
    "David de Gea": (116, "https://www.premierleague.com/en/news/691144"),
    "Mathew Ryan": (124, "https://www.premierleague.com/es/news/758747"),
}
POSITION_TAGS = frozenset(range(1201, 1210))


def source_name(text):
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda match: chr(int(match[1], 16)), text)


def wyscout_clubs(sources, tally):
    data = json.loads(sources.wyscout_file("teams.json").read_bytes())
    teams = {row["wyId"]: source_name(row["name"]) for row in data if row["wyId"] in tally}
    if set(teams) != set(tally):
        raise ValueError("Wyscout club ID cannot be resolved")
    return teams


def player_key(person):
    return unicodedata.normalize("NFKD", person.casefold().replace("ł", "l")).encode("ascii", "ignore").decode()


def competition_ranks(values):
    """Rank higher values first and skip positions after ties."""
    ranks = {}
    position = 1
    for value, count in sorted(Counter(values).items(), reverse=True):
        ranks[value] = position
        position += count
    return ranks


def ranking(league, season, metric, records, source, status, version, unit="count"):
    ordered = sorted(records, key=lambda row: (-row["value"], row["entity_id"]))
    ranks = competition_ranks(row["value"] for row in ordered)
    for row in ordered:
        yield {
            "league": league, "season": season, "metric": metric, "rank": ranks[row["value"]], "unit": unit,
            "source": source, "status": status, "method": version, "internal_entity_id": "", **row,
        }


def metric_row(entity_id, name, value, team_ids=""):
    return {"entity_id": entity_id, "entity": name, "value": value, "team_ids": team_ids}


def verify_samples(audit, league, season, metric, rows, references, source):
    by_name = {player_key(row["entity"]): row for row in rows}
    matched = 0
    for name, (expected, link) in references.items():
        row = by_name.get(player_key(name))
        actual = row["value"] if row else None
        entity_id = row["entity_id"] if row else name
        matched += audit.compare(league, season, metric, entity_id, "value", actual, expected, source, link)
    return len(references), matched


def footystats_2018(sources, audit, standings, expected_scores):
    season = "2018/2019"
    league = "EPL"
    players = sources.footystats_pages("league-players")
    clubs = sources.footystats_pages("league-teams")
    matches = sources.footystats_pages("league-matches")
    by_name = {club_key(row["team"]): row for row in standings}
    teams = {club["id"]: by_name[club_key(club["name"])] for club in clubs}
    if len(teams) != 20 or len(matches) != 380:
        raise ValueError("FootyStats: unexpected number of teams or matches")
    time_samples = defaultdict(list)
    footy_scores = {}
    for match in matches:
        home, away = match["homeID"], match["awayID"]
        key = tuple(teams[team]["team_id"].split(":", 1)[1] for team in (home, away))
        if key in footy_scores or match["status"] != "complete":
            raise ValueError("FootyStats: duplicate or unfinished match")
        footy_scores[key] = match["homeGoalCount"], match["awayGoalCount"]
        home_value, away_value = match["team_a_possession"], match["team_b_possession"]
        if not (0 < home_value < 100 and 0 < away_value < 100 and home_value + away_value == 100):
            raise ValueError("FootyStats: invalid match possession pair")
        time_samples[home].append(home_value)
        time_samples[away].append(away_value)
    if footy_scores != expected_scores:
        raise ValueError("FootyStats: scorelines disagree with historical English sources")

    rows = []
    for club in clubs:
        source_id = club["id"]
        team = teams[source_id]
        values = time_samples[source_id]
        if len(values) != 38:
            raise ValueError("FootyStats: incomplete possession timeseries")
        average = Decimal(sum(values)) / len(values)
        reported = club["stats"]["possessionAVG_overall"]
        if not (type(reported) is int and 0 < reported < 100):
            raise ValueError("FootyStats: invalid season possession figure")
        if not audit.compare(league, season, "team_possession", team["team_id"], "reported_percent",
                             reported, int(average.quantize(Decimal(1), rounding=ROUND_HALF_UP)),
                             FOOTY, FOOTY + "#league-matches"):
            raise ValueError("FootyStats: season possession does not match the rounded fixture average")
        row = metric_row(team["team_id"], team["team"], reported)
        row.update({"source_entity_id": f"footystats:{source_id}", "fixture_average": str(average.quantize(Decimal("0.01")))})
        rows.append(row)
    actual = next(row["value"] for row in rows if row["entity"] == "Manchester City")
    rounded_match = Decimal("68.1").quantize(Decimal(1), rounding=ROUND_HALF_UP) == actual
    audit.compare(league, season, "team_possession", "Manchester City", "rounded_percent", actual, 68,
                  FOOTY, MAN_CITY_POSSESSION)
    audit.add(league, season, "team_possession", rows, FOOTY, "部分核验", "footystats_season_integer_pct",
              "供应商整数控球率，20 队逐场均值回算一致，曼城官方 68.1% 在整数精度一致",
              20, 1, int(rounded_match), FOOTY_TEST, 380, 380, "percent")

    valid = [player for player in players if player["appearances_overall"] > 0 and player["position"] != "Coach"]
    if not valid or any(player["club_team_id"] not in teams and player["club_team_2_id"] not in teams for player in valid):
        raise ValueError("FootyStats: player eligible squad cannot be resolved")
    benchmarks = {
        "player_goals": ("goals_overall", {
            "Mohamed Salah": (22, GOLDEN), "Sadio Mané": (22, GOLDEN),
            "Pierre-Emerick Aubameyang": (22, GOLDEN), "Eden Hazard": (16, "https://www.premierleague.com/en/events/hall-of-fame/nominees/eden-hazard"),
            "Sergio Aguero": (21, OFFICIAL_2018_GOALS), "Jamie Vardy": (18, OFFICIAL_2018_GOALS),
            "Harry Kane": (17, OFFICIAL_2018_GOALS), "Raheem Sterling": (17, OFFICIAL_2018_GOALS),
            "Callum Wilson": (14, OFFICIAL_2018_GOALS), "Raúl Jiménez": (13, OFFICIAL_2018_GOALS),
            "Danny Ings": (7, "https://www.premierleague.com/en/news/1261537"),
            "Lucas Digne": (4, DIGNES_OFFICIAL_TOTALS),
            "Michy Batshuayi": (5, "https://www.premierleague.com/es/news/1289170"),
            "Gabriel Jesus": (7, JESUS_OFFICIAL_TOTALS),
        }),
        "player_assists": ("assists_overall", {
            "Eden Hazard": (15, HAZARD), "Ryan Fraser": (14, HAZARD), "Christian Eriksen": (12, HAZARD),
            "Trent Alexander-Arnold": (12, HAZARD), "Andrew Robertson": (11, HAZARD),
            "Mohamed Salah": (8, "https://www.premierleague.com/en/news/4299108"),
            "Leroy Sané": (10, OFFICIAL_2018_ASSISTS), "Raheem Sterling": (10, OFFICIAL_2018_ASSISTS),
            "Paul Pogba": (9, OFFICIAL_2018_ASSISTS), "Callum Wilson": (9, OFFICIAL_2018_ASSISTS),
            "Sergio Aguero": (8, OFFICIAL_2018_ASSISTS),
            "Lucas Digne": (4, DIGNES_OFFICIAL_TOTALS), "Gabriel Jesus": (3, JESUS_OFFICIAL_TOTALS),
        }),
    }
    for metric, (field, references) in benchmarks.items():
        rows = []
        for player in valid:
            count = player.get(field)
            if type(count) is not int or count < 0:
                raise ValueError(f"FootyStats: missing {field} for {player['id']}")
            team_ids = ";".join(teams[idx]["team_id"] for idx in (player["club_team_id"], player["club_team_2_id"]) if idx in teams)
            rows.append(metric_row(f"footystats:{player['id']}", player["known_as"], count, team_ids))
        compared, matched = verify_samples(audit, league, season, metric, rows, references, FOOTY)
        if metric == "player_goals":
            tied_leaders = {row["entity"] for row in rows if row["value"] == max(r["value"] for r in rows)}
            if tied_leaders != {"Mohamed Salah", "Sadio Mané", "Pierre-Emerick Aubameyang"}:
                raise ValueError("FootyStats: mismatch in shared Golden Boot leaders")
        state = "部分核验" if compared == matched else "存在冲突"
        reason = f"API 三页共 {len(players)} 行，去掉未出场与教练，得到出场球员 {len(valid)} 人，按供应商所声明覆盖，外部仅抽核"
        audit.add(league, season, metric, rows, FOOTY, state, field, reason,
                  len(valid), compared, matched, FOOTY_TEST, 380, 380)
    audit.mark(league, season, "player_saves", "缺数据",
               "已检查公开测试批量球员响应，未返回赛季扑救字段，单球员示例调用 HTTP 422", FOOTY)
    audit.mark(league, season, "player_shots_on_target", "缺数据",
               "已检查公开测试批量球员响应，未返回球员射正字段，比赛接口射正是球队级", FOOTY)
    audit.mark(league, season, "player_key_passes", "缺数据",
               "采用英超 Opta 定义，关键传球排除进球助攻。公开测试批量球员响应缺该字段", FOOTY)
    audit.mark(league, season, "team_saves", "缺数据",
               "球队和比赛测试响应无扑救字段，对手射正减失球不能直接视为扑救", FOOTY)


def defence_2018(sources, audit, standings, fixture_count):
    league, season = "EPL", "2018/2019"
    lookup = {club_key(row["team"]): row for row in standings}
    comparison = sources.fetch("defence/published-average.json", DEFENCE_AVERAGES, validator=json.loads)
    report = json.loads(comparison.read_bytes())
    if (report["league"], report["season"], report["matches"]) != (league, season, fixture_count):
        raise ValueError("defence reference archive has a different league, season or match count")
    for metric, (field, endpoint, label) in DEFENCE_METRICS.items():
        url = f"{AS_2018_DEFENCE}/{endpoint}/"
        snapshot = sources.fetch(f"defence/{field}.json", url, validator=json.loads)
        dataset = json.loads(snapshot.read_bytes())
        if (dataset["league"], dataset["season"], dataset["url"]) != (league, season, url):
            raise ValueError(f"AS {field} snapshot has a different league, season or source")
        rows = []
        for entry in dataset["entries"]:
            key = club_key(entry["club"])
            club = lookup[AS_CLUB_ALIASES.get(key, key)]
            rows.append(metric_row(club["team_id"], club["team"], entry["count"]))
        if {row["entity_id"] for row in rows} != {row["team_id"] for row in standings}:
            raise ValueError(f"AS {field} snapshot has unexpected team coverage")
        average = (Decimal(sum(row["value"] for row in rows)) / (fixture_count * 2)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        reference = Decimal(report[field])
        matched = audit.compare(league, season, metric, "EPL:season", "per_team_match_average_1dp",
                                str(average), str(reference), url, DEFENCE_AVERAGES)
        status = "部分核验" if matched else "存在冲突"
        reason = (f"AS.com 赛季汇总覆盖全部 {len(standings)} 队，统计普通{label}次数。"
                  f"以 {fixture_count * 2} 队场为分母的联赛场均 {average}，逐场研究公布 {reference}。"
                  "仅对照联赛均值，尚无球队级复算")
        audit.add(league, season, metric, rows, url, status, "as_season_total", reason,
                  len(standings), 0, 0, "待复核赛季榜。AS 与研究可能共用 Opta 上游", fixture_count, None)


def read_wyscout_matches(sources, league):
    country, competition, season_id, clubs = COUNTRIES[league]
    with zipfile.ZipFile(sources.wyscout_file("matches.zip")) as archive:
        matches = json.loads(archive.read(f"matches_{country}.json"))
    roster = {}
    fixtures = {}
    by_match = {}
    for match in matches:
        if match["competitionId"] != competition or match["status"] != "Played" or (season_id and match["seasonId"] != season_id):
            raise ValueError(f"{league}: unexpected Wyscout competition or season")
        if not match["dateutc"][:4] in {"2017", "2018"}:
            raise ValueError(f"{league}: unexpected Wyscout fixture year")
        teams = {team["side"]: (int(team["teamId"]), team["score"]) for team in match["teamsData"].values()}
        home, away = teams["home"], teams["away"]
        pair = home[0], away[0]
        if pair in fixtures or match["wyId"] in by_match:
            raise ValueError(f"{league}: duplicate Wyscout fixture")
        fixtures[pair] = home[1], away[1]
        by_match[match["wyId"]] = pair
        for team in match["teamsData"].values():
            team_id = int(team["teamId"])
            onboard = team.get("formation") or {}
            for player in (onboard.get("lineup") or []):
                roster.setdefault(player["playerId"], set()).add(team_id)
            changes = onboard.get("substitutions")
            for change in [] if changes in (None, "null") else changes:
                roster.setdefault(change["playerIn"], set()).add(team_id)
    club_ids = {team for pair in fixtures for team in pair}
    if len(matches) != clubs * (clubs - 1) or len(club_ids) != clubs or len({match["seasonId"] for match in matches}) != 1:
        raise ValueError(f"{league}: incomplete Wyscout fixtures")
    tally = replay(fixtures, club_ids)
    return fixtures, by_match, tally, roster


def other_league_standings(sources, audit, league):
    season = season_name(2017)
    fixtures, _, tally, _ = read_wyscout_matches(sources, league)
    names = wyscout_clubs(sources, tally)
    reference = [
        row for row in csv_rows(EVIDENCE / "欧足联2017-2018最终榜对照值.csv") if row["league"] == league
    ]
    if sorted(int(row["position"]) for row in reference) != list(range(1, len(tally) + 1)) or set(tally) != {
        int(row["wyscout_id"]) for row in reference
    }:
        raise ValueError(f"{league}: mismatched UEFA clubs or ranks")
    rows = []
    conflicts = 0
    for ref in reference:
        idx = int(ref["wyscout_id"])
        result = {key: tally[idx][key] for key in ("played", "wins", "draws", "losses", "goals_for", "goals_against", "goal_difference")}
        result["points"] = 3 * result["wins"] + result["draws"]
        result["position"] = int(ref["position"])
        source = f"{UEFA}#page={ref['pdf_page']}"
        team_id = f"wyscout:{idx}"
        for key in ("played", "wins", "draws", "losses", "goals_for", "goals_against", "points"):
            expected = int(ref[key])
            benchmark = source
            if league == "GER" and idx == 2455 and key == "draws" and expected == 8:
                audit.compare(league, season, "standings", team_id, key, result[key], expected, WYSCOUT, source,
                              resolution="德甲官方最终表和赛果均为 9 平", correction_url=HANNOVER_REFERENCE)
                expected = 9
                benchmark = HANNOVER_REFERENCE
            conflicts += not audit.compare(league, season, "standings", team_id, key, result[key], expected, WYSCOUT, benchmark)
        rows.append({"league": league, "season": season, "team_id": team_id, "team": names[idx], **result,
                     "point_adjustment": 0, "source": WYSCOUT, "reference": source, "internal_team_id": ""})
    if conflicts:
        raise ValueError(f"{league}: {conflicts} UEFA/Wyscout table discrepancies")
    audit.standings.extend(rows)
    audit.mark(league, season, "standings", "已通过", "逐场赛果复算，逐队核对欧足联公布的最终表，并列积分沿用该表名次",
               WYSCOUT, expected=len(rows), actual=len(rows), checked=len(rows), matched=len(rows),
               usage=WYSCOUT_USAGE, expected_matches=len(fixtures), actual_matches=len(fixtures))
    goals = [metric_row(row["team_id"], row["team"], row["goals_for"]) for row in rows]
    audit.add(league, season, "team_goals", goals, WYSCOUT, "已通过", "fulltime_score_replay",
              "逐队全季赛果汇总与欧足联最终表进球列一致",
              len(rows), len(rows), len(rows), WYSCOUT_USAGE, len(fixtures), len(fixtures))


def wyscout_2017(sources, audit, league, epl_standings=None):
    season = season_name(2017)
    country, _, _, _ = COUNTRIES[league]
    fixtures, by_match, tally, roster = read_wyscout_matches(sources, league)
    player_data = {row["wyId"]: row for row in json.loads(sources.wyscout_file("players.json").read_bytes())}
    teams = wyscout_clubs(sources, tally)
    sources.wyscout_file("tags.csv")
    epl_lookup = {club_key(row["team"]): row for row in (epl_standings or [])}
    team_ids = {
        idx: (epl_lookup[club_key(name)]["team_id"] if epl_lookup else f"wyscout:{idx}")
        for idx, name in teams.items()
    }
    if epl_lookup:
        for idx, name in teams.items():
            row = epl_lookup[club_key(name)]
            if any(tally[idx][key] != row[key] for key in ("played", "wins", "draws", "losses", "goals_for", "goals_against")):
                raise ValueError(f"{name}: Wyscout scores disagree with validated English table")

    measures = defaultdict(Counter)
    own_goals = Counter()
    observed_goals = Counter()
    event_matches = set()
    event_ids = set()
    affected = defaultdict(set)
    saves_by_club = Counter()
    goal_corrections = 0
    known_goal = (2499781, 1625)
    known_goal_window = Counter()
    for event in sources.wyscout_events(country):
        match_id = event["matchId"]
        team = event["teamId"]
        if event["id"] in event_ids or team not in by_match.get(match_id, ()):
            raise ValueError(f"{league}: duplicate or misplaced event {event['id']}")
        event_ids.add(event["id"])
        event_matches.add(match_id)
        player = event["playerId"]
        if player > 0:
            if player not in player_data:
                raise ValueError(f"{league}: unknown player {player}")
            roster.setdefault(player, set()).add(team)
        tags = {tag["id"] for tag in event["tags"]}
        shot = event["eventId"] == 10 or event["subEventId"] in {33, 35}
        if 102 in tags:
            (opponent,) = set(by_match[match_id]) - {team}
            own_goals[(match_id, opponent)] += 1
        if shot and 101 in tags and 102 not in tags:
            observed_goals[(match_id, team)] += 1
            if player > 0:
                measures["player_goals"][player] += 1
            else:
                affected["player_goals"].add(match_id)
        actions = (
            ("player_assists", 301 in tags),
            ("player_key_passes", 302 in tags),
            ("player_shots_on_target", shot and 102 not in tags and (101 in tags or bool(tags & POSITION_TAGS))),
            ("player_saves", event["eventId"] == 9 and 1801 in tags and 101 not in tags),
        )
        if (league == "EPL" and (match_id, team) == known_goal
                and event["matchPeriod"] == "2H" and 1_260 <= event["eventSec"] <= 1_290):
            for metric, enabled in actions:
                if enabled and (metric, player) in {("player_assists", 340386), ("player_shots_on_target", 38021)}:
                    known_goal_window[metric] += 1
        for metric, enabled in actions:
            if enabled and player > 0:
                measures[metric][player] += 1
                if metric == "player_saves":
                    saves_by_club[team] += 1
            elif enabled:
                affected[metric].add(match_id)
    if set(by_match) != event_matches:
        raise ValueError(f"{league}: events missing a fixture")

    mismatches = 0
    for match_id, pair in by_match.items():
        for team, expected in zip(pair, fixtures[pair]):
            actual = observed_goals[(match_id, team)] + own_goals[(match_id, team)]
            if (league == "EPL" and (match_id, team) == known_goal and actual == 0 and expected == 1
                    and team in roster.get(38021, ())):
                audit.compare(league, season, "player_goals", f"wyscout:match:{match_id}:team:{team}",
                              "team_score_from_events", 0, 1, WYSCOUT, WYSCOUT,
                              resolution="按英超正式比赛记录补德布劳内 67 分钟进球",
                              correction_url=MISSING_DE_BRUYNE_GOAL)
                measures["player_goals"][38021] += 1
                goal_corrections += 1
                for corrected, actor, name in (
                    ("player_shots_on_target", 38021, "德布劳内的进球射正"),
                    ("player_assists", 340386, "热苏斯的进球助攻"),
                ):
                    if team in roster.get(actor, ()) and not known_goal_window[corrected]:
                        audit.compare(league, season, corrected, f"wyscout:match:{match_id}:player:{actor}",
                                      "event_count_contribution", 0, 1, WYSCOUT, WYSCOUT,
                                      resolution=f"基于英超正式比赛记录补入{name}",
                                      correction_url=MISSING_DE_BRUYNE_GOAL)
                        measures[corrected][actor] += 1
            elif actual != expected:
                mismatches += 1
                audit.compare(league, season, "player_goals", f"wyscout:match:{match_id}:team:{team}",
                              "team_score_from_events", actual, expected, WYSCOUT, WYSCOUT,
                              resolution="保留待核，逐场得分与事件加总不同")
    scorer_refs = {
        "EPL": {"Mohamed Salah": (32, SEASON_AWARDS), "Gabriel Jesus": (13, JESUS_OFFICIAL_TOTALS)},
        "ESP": {"L. Messi": (34, UEFA + "#page=104")},
        "ITA": {"M. Icardi": (29, UEFA + "#page=56"), "C. Immobile": (29, UEFA + "#page=56")},
        "GER": {"R. Lewandowski": (29, UEFA + "#page=44")},
        "FRA": {"E. Cavani": (28, UEFA + "#page=40")},
    }
    anchors = {
        "player_goals": scorer_refs[league],
        "player_assists": {"K. De Bruyne": (16, SEASON_AWARDS), "Gabriel Jesus": (3, JESUS_OFFICIAL_TOTALS)} if league == "EPL" else {},
        "player_saves": (
            {name: expected for name, expected in zip(
                ("J. Butland", "Ł. Fabiański", "David de Gea", "M. Ryan"), SAVE_REFS.values()
            )} if league == "EPL" else {}
        ),
    }
    methods = {
        "player_goals": "wyscout_v2_shot_goal_101_without_own_goal",
        "player_assists": "wyscout_v2_assist_301",
        "player_key_passes": "wyscout_v2_key_pass_302",
        "player_shots_on_target": "wyscout_v2_shot_goal_or_on_target_zone",
        "player_saves": "wyscout_v2_keeper_accurate_without_goal",
    }
    save_conflicts = False
    for metric, method in methods.items():
        counter = measures[metric]
        rows = []
        for player, value in counter.items():
            raw = player_data[player]
            name = source_name(raw["shortName"])
            member_of = ";".join(sorted(team_ids[idx] for idx in roster[player]))
            row = metric_row(f"wyscout:{player}", name, value, member_of)
            row["full_name"] = source_name(" ".join([raw["firstName"], raw["lastName"]]).strip())
            rows.append(row)
        compared, matched = verify_samples(audit, league, season, metric, rows, anchors.get(metric, {}), WYSCOUT)
        conflicts = compared != matched or (metric == "player_goals" and mismatches)
        state = "存在冲突" if conflicts else "部分核验"
        reason = f"全季 {len(fixtures)} 场 Wyscout v2 事件，有值球员榜，供应商口径需对齐"
        if metric == "player_goals":
            reason += (f"，逐队逐场与比分对账 {len(fixtures) * 2 - mismatches}/{len(fixtures) * 2}，"
                       f"乌龙球 {sum(own_goals.values())} 个，官方比分事件校正 {goal_corrections} 条")
        if metric == "player_key_passes":
            reason += "。旧版 302 排除助攻，要求有明显得分机会，统计边界与英超 Opta 口径有差异"
        if metric == "player_saves":
            save_conflicts = bool(conflicts)
        if affected[metric]:
            reason += f"，{len(affected[metric])} 场有未标 ID 的该类事件"
        audit.add(league, season, metric, rows, WYSCOUT, state, method, reason,
                  None, compared, matched, WYSCOUT_USAGE, len(fixtures), len(event_matches))
    rows = [dict(metric_row(team_ids[idx], name, saves_by_club[idx]), source_entity_id=f"wyscout:{idx}")
            for idx, name in teams.items()]
    team_save_state = "存在冲突" if save_conflicts else "部分核验"
    audit.add(league, season, "team_saves", rows, WYSCOUT, team_save_state, "wyscout_v2_team_keeper_events",
              "门将事件按球队 ID 合计。咪咕口径待查，球员榜存在冲突时球队榜也暂停采用", len(teams), 0, 0,
              WYSCOUT_USAGE, len(fixtures), len(event_matches))
    for metric, reason in (
        ("team_possession", "开放档案未提供完整赛季控球率字段，事件数或传球数占比不能充当控球率"),
        ("team_successful_interceptions", "目标为普通拦截次数。Wyscout 1401 原始标记无法复现 Opta 系来源的联赛均值"),
        ("team_successful_clearances", "目标为普通解围次数。Wyscout 解围子事件直接计数无法复现 Opta 系来源的联赛均值"),
    ):
        audit.mark(league, season, metric, "缺数据", reason, WYSCOUT)
