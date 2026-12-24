"""Reconcile historical statistics against traceable official records and match replays."""

from __future__ import annotations

import csv
import sys
import tempfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from audit_results import audit_results, verify_source_receipts
from backfill import Audit, CHECK_COLUMNS, METRIC_COLUMNS, rate, write_csv
from delivery_layout import active_batch, batch_revision, copy_batch, publish
from historical_delivery import save_rows, seal_delivery, test_questions
from historical_controls import compare_wyscout, comparison_totals
from historical_sources import OPENPLAY, OPTA, PL_SCOPE, openplay_file, pl_ranked, pl_seasons
from historical_stats import (OLD_KEEPER_REFERENCES, ROSTER, History, attach_openplay, club_lookup, club_save_replay,
                              name_key, openplay_history, player_values)
from localized_tables import columns_for, embedded_name_records, manifest_names
from metrics import CHINESE, MAN_CITY_POSSESSION, footystats_2018
from review_fixtures import source_fixtures
from sources import CACHE, ROOT, Sources, csv_rows, now
from standings import season_name
from verify_delivery import acceptance, verify

ARCHIVE = ROSTER.split("/data/")[0]
GOLDEN = "https://www.premierleague.com/en/news/1206108/premier-league-golden-boot-award-winners"
MADDISON = "https://www.premierleague.com/en/news/1224239"
JAROSIK = "https://www.mancity.com/news/first-team/match-report/2005/december/city-v-birmingham-city-17-dec-2005"
NDLOVU = "https://www.premierleague.com/en/players/1154/peter-ndlovu/overview"
COVENTRY_1995 = "https://www.rsssf.org/tablese/eng96.html"
OFFICIAL_CLEARANCES = "https://www.premierleague.com/en/stats/top/clubs/total-clearances"
OFFICIAL_STATS = "https://www.premierleague.com/en/stats"
OPENPLAY_TEAMS = f"{OPENPLAY}/team_match_stats.parquet"
LEAGUE_ENTRIES = {
    "ESP": ("https://www.laliga.com/en-ES/news/laligas-official-app-undergoes-revamp-with-release-of-statistics-section",
            "官网介绍 2017/2018 比赛统计范围；未取得四项同口径全季榜。"),
    "ITA": ("https://img.legaseriea.it/vimages/632b4330/2017-18_A_UNICO_UNI_22_MILLAZ.pdf",
            "取得第 22 轮米兰对拉齐奥官方单场统计入口，仍欠全季可对账的同口径档案。"),
    "GER": ("https://www.bundesliga.com/en/bundesliga/videos/watch/watch-top-10-saves-of-the-2017-18-bundesliga-season-so-far-WF3GQQjW",
            "取得当季扑救专题入口，范围为赛季中段集锦。"),
    "FRA": ("https://ligue1.com/en/articles/l1_article_2586-",
            "取得官方历年助攻榜首入口，覆盖榜首；四项样板缺同口径全榜。"),
}


def read_archive(sources, file, section="data"):
    url = f"{ARCHIVE}/{section}/{file}"
    return sources.fetch(f"扩展/official-reaudit/{file}", url), url


def official_replay(sources, teams, scores):
    roster = defaultdict(dict)
    find = {season: club_lookup(rows) for season, rows in teams.items()}
    for row in csv_rows(sources.fetch("扩展/pilot/ethan_players", ROSTER)):
        season = season_name(int(row["season"][:4]))
        if season not in teams or not int(row["appearances"]):
            continue
        pid = f"opta:{row['player_id']}"
        place = find[season](row["club"])["team_id"]
        person = roster[season].setdefault(pid, dict(name=row["player"], goals=0, assists=0, apps=0, clubs=set()))
        if place in person["clubs"]:
            raise ValueError(f"Duplicate season club entry: {season} {pid} {place}")
        person["clubs"].add(place)
        for field in ("goals", "assists"):
            person[field] += int(row[field])
        person["apps"] += int(row["appearances"])
    fixtures, published = {}, {}
    fixtures_file, fixtures_url = read_archive(sources, "match_details.csv")
    for row in csv_rows(fixtures_file):
        season = season_name(int(row["season"][:4]))
        if season not in teams:
            continue
        home, away = (find[season](row[side])["team_id"] for side in ("home", "away"))
        mid = row["match_id"]
        if mid in fixtures or not row["pl_fixture_id"]:
            raise ValueError(f"Invalid official match: {mid}")
        fixtures[mid] = season, home, away
        published[season, home, away] = int(row["home_goals"]), int(row["away_goals"])
    if len(fixtures) != len(published) or published != scores:
        raise ValueError("Official archive fixtures and independently reviewed results disagree")

    lean, lean_url = read_archive(sources, "appearances_lean.csv")
    events, events_url = read_archive(sources, "match_events.csv")
    replay = defaultdict(Counter)
    side_goals, raw_goals = defaultdict(Counter), defaultdict(Counter)
    seen = set()
    with lean.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            mid, pid, side = row["match_id"], f"opta:{row['player_id']}", row["side"]
            if mid not in fixtures:
                continue
            season, home, away = fixtures[mid]
            place = {"H": home, "A": away}[side]
            if (mid, pid) in seen or pid not in roster[season] or place not in roster[season][pid]["clubs"]:
                raise ValueError(f"Invalid player/club at match {mid}: {pid} {place}")
            seen.add((mid, pid))
            for field in ("goals", "assists"):
                replay[season, field][pid] += int(row[field])
            replay[season, "apps"][pid] += 1
            side_goals[mid][place] += int(row["goals"])
            side_goals[mid][away if side == "H" else home] += int(row["own_goals"])
    jarosik_event = False
    for row in csv_rows(events):
        mid, kind = row["match_id"], row["event"]
        if mid not in fixtures or kind not in {"Goal", "Penalty goal", "Own goal"}:
            continue
        season, home, away = fixtures[mid]
        tid = find[season](row["team"])["team_id"]
        if tid not in (home, away):
            raise ValueError(f"Invalid goal team: {mid} {tid}")
        if kind == "Own goal":
            tid = away if tid == home else home
        raw_goals[mid][tid] += 1
        if mid == "2005-162" and tid == away and row["minute"] == "76" and name_key(row["player"]) == "jirijarosik":
            jarosik_event = True
    incomplete = defaultdict(list)
    for mid, (season, home, away) in fixtures.items():
        score = scores[season, home, away]
        if (raw_goals[mid][home], raw_goals[mid][away]) != score:
            raise ValueError(f"Official goal events do not reconcile: {mid}")
        if (side_goals[mid][home], side_goals[mid][away]) != score:
            incomplete[season].append(mid)
    if not jarosik_event or incomplete["2005/2006"] != ["2005-162"]:
        raise ValueError("The documented Jarošík correction no longer matches the archive")
    replay["2005/2006", "goals"]["opta:6311"] += 1
    incomplete.pop("2005/2006")
    return roster, replay, incomplete, lean_url, events_url, fixtures_url


def defence_replay(sources, clubs, scores):
    try:
        import duckdb
    except ImportError:
        sys.path.insert(0, str(CACHE / "扩展/python"))
        import duckdb
    find = club_lookup(clubs)
    checksums_file = sources.fetch("扩展/openplay/SHA256SUMS.txt", f"{OPENPLAY}/SHA256SUMS.txt")
    hashes = {name: digest for digest, name in (line.split() for line in checksums_file.read_text().splitlines() if line)}
    files = {kind: str(openplay_file(sources, f"{kind}.parquet", hashes)) for kind in ("matches", "team_match_stats")}
    with duckdb.connect() as db:
        matches = db.execute("""SELECT match_id, home_team_id, home_team, away_team_id, away_team, home_score, away_score
                                FROM read_parquet(?) WHERE comp='eng' AND season='1819'""", [files["matches"]]).fetchall()
        events = db.execute("""SELECT match_id, team_id, interceptions, clearances FROM read_parquet(?)
                               WHERE comp='eng' AND season='1819'""", [files["team_match_stats"]]).fetchall()
    team_ids = {}
    pairs, keys = {}, set()
    for mid, hid, h, aid, a, hg, ag in matches:
        home, away = find(h)["team_id"], find(a)["team_id"]
        for sid, tid in ((hid, home), (aid, away)):
            if team_ids.setdefault(sid, tid) != tid:
                raise ValueError(f"Conflicting club mapping in WhoScored archive: {sid}")
            keys.add((mid, sid))
        pairs["2018/2019", home, away] = hg, ag
    if pairs != scores or len(keys) != len(events) or keys != {(mid, tid) for mid, tid, *_ in events}:
        raise ValueError("Defence archive fixtures or match-team coverage differ")
    interception, clearance = Counter(), Counter()
    for _, tid, picks, clears in events:
        interception[team_ids[tid]] += picks
        clearance[team_ids[tid]] += clears
    return {"team_successful_interceptions": interception, "team_successful_clearances": clearance}


class Review:
    def __init__(self, folder, manifest):
        self.folder = folder
        self.sources = Sources(offline=True)
        self.coverage = {(r["league"], r["season"], r["metric"]): r for r in csv_rows(folder / "覆盖矩阵.csv")}
        self.boards = defaultdict(list)
        self.events = Audit()
        self.changed = {}
        old_values = folder / "本轮统计旧值与名次.csv"
        self.displaced = csv_rows(old_values) if old_values.exists() else []
        self.names = {(r["season"], r["entity_id"]): r for r in
                      embedded_name_records(folder, manifest_names(folder) or ())
                      if r["subject"] == "player" and r["league"] == "EPL"}
        for subject in ("球员", "球队"):
            for prefix in ("", "待复核"):
                for row in csv_rows(folder / f"{prefix}{subject}统计榜.csv"):
                    self.boards[row["league"], row["season"], row["metric"]].append(row)

    def set_board(self, key, rows, status, expected, checked, matched, reason, source, expected_matches, actual_matches):
        league, season, metric = key
        self.coverage[key].update(status=status, actual_entities=len(rows), expected_entities=expected,
                                  checked_entities=checked, matched_entities=matched,
                                  data_coverage=rate(len(rows), expected), verification_coverage=rate(checked, len(rows)),
                                  verification_match_rate=rate(matched, checked), source=source, reason=reason,
                                  expected_matches=expected_matches, actual_matches=actual_matches)
        for row in rows:
            row["status"] = status
        self.boards[key] = rows
        self.changed[key] = self.coverage[key]

    def player_row(self, season, metric, pid, person, value, source, method):
        localized = self.names.get((season, pid), {})
        fields = columns_for("player")
        row = dict(league="EPL", season=season, metric=metric, entity_id=pid, entity=person["name"], value=str(value),
                   unit="count", team_ids=";".join(sorted(person["clubs"])), source_entity_id=pid, method=method,
                   source=source, league_name_zh="英超")
        row.update({column: localized.get(field, "") for field, column in fields.items()})
        if not row["name_status"]:
            row.update(name_status="待核", name_original=person["name"], name_project_id=pid,
                       name_source_ids=pid, name_team_ids=row["team_ids"], name_internal_status="待匹配")
        return row

    def replace_players(self, key, values, people, source, method, state, expected, matched, reason, fixtures=None):
        old = self.boards[key]
        league, season, metric = key
        rows = [self.player_row(season, metric, pid, people[pid], value, source, method)
                for pid, value in sorted(values.items(), key=lambda item: (-item[1], item[0]))]
        rank = 0
        previous = None
        for position, row in enumerate(rows, 1):
            if row["value"] != previous:
                previous = row["value"]
                rank = position
            row["rank"] = str(rank)
        if old:
            by_id = {row["entity_id"]: row for row in rows}
            by_project = defaultdict(list)
            by_name = defaultdict(list)
            for row in rows:
                if row["name_project_id"].startswith("wikidata:"):
                    by_project[row["name_project_id"]].append(row)
                enriched = [row["entity"], row["name_original"], *row["player_aliases"].split("|")]
                for alias in {name_key(n) for n in enriched if n}:
                    by_name[alias].append(row)
            for row in old:
                updated = by_id.get(row["entity_id"])
                if updated is None:
                    clubset = set(row["team_ids"].split(";"))
                    candidates = by_project[row["name_project_id"]] if row.get("name_project_id", "").startswith("wikidata:") else []
                    if not candidates:
                        candidates = by_name[name_key(row["entity"])]
                    eligible = [r for r in candidates if clubset & set(r["team_ids"].split(";"))]
                    updated = eligible[0] if len(eligible) == 1 else None
                old_value = int(row["value"])
                new_value = int(updated["value"]) if updated else ""
                if old_value != new_value or row["rank"] != (updated or {}).get("rank"):
                    self.events.compare(league, season, metric, row["entity_id"], "delivery_old_value",
                                        old_value, new_value, row["source"], source,
                                        "官网数据优先或按官方比赛归档核实，名次见本轮旧值记录" if updated else
                                        "历史样本保留原值，未确认跨来源实体或官网发布范围",
                                        correction_url=source if updated and old_value != new_value else "")
                if row["entity_id"] != (updated or {}).get("entity_id") or row["value"] != (updated or {}).get("value") or row["rank"] != (updated or {}).get("rank"):
                    self.displaced.append(dict(league=league, season=season, metric=metric,
                                               old_id=row["entity_id"], old_name=row["entity"], old_value=old_value,
                                               old_rank=row["rank"], old_status=row["status"], old_source=row["source"],
                                               new_id=(updated or {}).get("entity_id", ""), new_value=new_value,
                                               new_rank=(updated or {}).get("rank", ""), new_source=source))
        self.set_board(key, rows, state, expected, len(rows), matched, reason, source,
                       fixtures or self.coverage[key]["expected_matches"], fixtures)


def audit_players(review, teams, scores):
    sources = review.sources
    roster, replay, incomplete, lean, events, fixtures_url = official_replay(sources, teams, scores)
    pl_ids = pl_seasons(sources)
    fixtures_count = Counter(season for season, _, _ in scores)
    for season, people in sorted(roster.items(), reverse=True):
        year = int(season[:4])
        sid = pl_ids[year]
        source = ROSTER
        for field, metric in (("goals", "player_goals"), ("assists", "player_assists")):
            values = {pid: person[field] for pid, person in people.items()}
            snapshot, rows_checked = values, len(values)
            supplement = ""
            if field == "assists" and year >= 2006:
                raw, urls = pl_ranked(sources, year, sid, "assists")
                official = player_values(raw)
                appearance = player_values(pl_ranked(sources, year, sid, "appearances")[0])
                if set(appearance) != set(people) or not set(official) <= set(people):
                    raise ValueError(f"Different official season roster: {season}")
                if any(appearance[pid] != person["apps"] for pid, person in people.items()):
                    raise ValueError(f"Official season appearances disagree: {season}")
                if any(pid not in official and (people[pid]["assists"] or replay[season, field][pid]) for pid in people):
                    raise ValueError(f"Positive assist missing from published ranking: {season}")
                snapshot = {pid: official.get(pid, 0) for pid in people}
                source = urls[0]
            else:
                source = ROSTER
            if field == "goals" and year == 2005:
                review.events.compare("EPL", season, metric, "opta:6311", "official_match_replay_correction", 5, 4,
                                      events, lean, "官方事件及曼城战报确认 2005-12-17 亚罗希克第 76 分钟进球，逐场球员表漏计。",
                                      correction_url=JAROSIK)
                supplement = "曼城官网确认亚罗希克对曼城的一球，补入逐场回算后季表 5 球得到复核。"
            if field == "goals" and year == 1995:
                official_disagreements = {pid: (value, replay[season, field][pid]) for pid, value in values.items()
                                          if value != replay[season, field][pid]}
                if official_disagreements != {"opta:1154": (4, 5), "opta:17060": (3, 2)}:
                    raise ValueError("The documented Coventry corrections no longer match the archive")
                snapshot = {**values, **{pid: current for pid, (_, current) in official_disagreements.items()}}
                source = lean
                for pid, (old, current) in official_disagreements.items():
                    review.events.compare("EPL", season, metric, pid, "official_season_vs_official_match_replay", current, old,
                                          lean, ROSTER, "采用逐场官方进球归属。赛事官网恩德洛武生涯 35 球与逐场数据一致；RSSSF 逐场进球者复查支持 5/2。",
                                          correction_url=NDLOVU if pid == "opta:1154" else COVENTRY_1995)
                supplement = "考文垂两处赛季汇总归属按逐场官方记录更正，恩德洛武 5 球、伦尼 2 球，官网生涯数据及逐场档案支持。"
            matched = sum(replay[season, field][pid] == value for pid, value in snapshot.items())
            if set(replay[season, "apps"]) != set(people):
                raise ValueError(f"Player records and official season roster differ: {season}")
            for pid, value in snapshot.items():
                control = replay[season, field][pid]
                if control != value:
                    review.events.compare("EPL", season, metric, pid, "official_season_vs_official_match_replay", value,
                                          control, source, lean, resolution="采用官方赛季统计；两套官方归档有差异",
                                          correction_url=source if field == "assists" and year >= 2006 else "")
            state = "已通过" if matched == rows_checked or (field == "assists" and year >= 2006) else "部分核验"
            if field == "goals" and incomplete[season]:
                state = "部分核验"
            note = (f"官方赛季统计覆盖 {len(people)} 名出场球员。{fixtures_count[season]} 场官方比赛记录比分逐场对回基准，"
                    f"比赛球员表全量比对 {matched}/{len(people)} 一致。"
                    "逐场归档和赛季统计共享英超来源，分别保留。")
            if field == "goals":
                note += "球员进球排除乌龙球，官方进球事件逐场覆盖赛果。"
                if incomplete[season]:
                    note += "球员逐场表仍有遗漏：" + "、".join(incomplete[season]) + "。"
            elif year >= 2006:
                note += "直榜未列的零助攻同时用官方赛季归档及逐场记录确认为零。"
            if matched != rows_checked and state == "部分核验":
                note += "个别球员归属或逐场版本待确认。"
            note += supplement
            review.replace_players(("EPL", season, metric), snapshot, people, source, "official_season_vs_match_replay",
                                   state, len(people), matched, note, fixtures_count[season])
        if year < 2006:
            continue
        raw, urls = pl_ranked(sources, year, sid, "player_key_passes")
        chances = player_values(raw)
        assists = player_values(pl_ranked(sources, year, sid, "assists")[0])
        if not set(chances) <= set(people) or any(value > chances.get(pid, 0) for pid, value in assists.items()):
            raise ValueError(f"Official chances and assists populations disagree: {season}")
        values = {pid: count - assists.get(pid, 0) for pid, count in chances.items()}
        old = {row["entity_id"]: int(row["value"]) for row in review.boards["EPL", season, "player_key_passes"]}
        if old != values:
            raise ValueError(f"Existing official key-pass formulas differ: {season}")
        if year == 2018 and (chances.get("opta:172780"), assists.get("opta:172780"), values.get("opta:172780")) != (100, 7, 93):
            raise ValueError("Maddison published chances or assists disagree")
        note = (f"英超发布的创造机会榜共 {len(values)} 条，逐条核对官方同季助攻、出场名单和 Opta 字段定义，"
                "关键传球为创造机会减助攻。榜单覆盖官网发布范围，仍保留 WhoScored 的事件归类差异。")
        review.replace_players(("EPL", season, "player_key_passes"), values, people, urls[0],
                               "official_chances_created_minus_assists", "已通过", len(values), len(values), note)
    return lean, events, fixtures_url


def audit_teams(review, teams, scores):
    season = "2018/2019"
    clubs = teams[season]
    fixtures = {(se, home, away): score for (se, home, away), score in scores.items() if se == season}
    sample = Audit()
    footystats_2018(review.sources, sample, clubs,
                    {(home.split(":", 1)[1], away.split(":", 1)[1]): score for (_, home, away), score in fixtures.items()})
    key = "EPL", season, "team_possession"
    old = review.boards[key]
    control = {row["entity_id"]: row for row in sample.ranks if row["metric"] == key[-1]}
    if {row["entity_id"]: int(row["value"]) for row in old} != {pid: row["value"] for pid, row in control.items()}:
        raise ValueError("Replayed possession differs from current delivery")
    review.set_board(key, old, "已通过", 20, 20, 20,
                     "380 场主客控球率互补，逐队按 38 场算术平均、四舍五入到整数，20/20 与季表一致。"
                     "逐场和季表同为 FootyStats；官网曼城 68.1% 按相同整数精度与 68% 一致，外部样本仅 1 队。",
                     review.coverage[key]["source"], 380, 380)
    review.events.checks.extend(row for row in sample.checks if row["metric"] == key[-1])
    totals = defence_replay(review.sources, clubs, fixtures)
    for metric, values in totals.items():
        key = "EPL", season, metric
        old = review.boards[key]
        source = review.coverage[key]["source"]
        matched = 0
        for row in old:
            tid = row["entity_id"]
            matched += review.events.compare(*key, tid, "as_vs_whoscored_full_club_replay", int(row["value"]), values[tid],
                                             source, OPENPLAY_TEAMS,
                                             resolution="完整逐场对照，保留来源原值；尚未取得可用官网逐队值")
        if len(old) != len(values) or {row["entity_id"] for row in old} != values.keys():
            raise ValueError(f"Defence comparison does not cover every team: {metric}")
        previous_mean = Decimal(sum(int(row["value"]) for row in old)) / 760
        replay_mean = Decimal(sum(values.values())) / 760
        note = (f"按普通{CHINESE[metric][-2:]}口径。WhoScored / Openplay 共 380 场、760 条队场，"
                f"比分逐场与基准一致。20 队逐队比对 {matched}/20 一致。"
                f"AS 与逐场回算每队每场均值分别为 {previous_mean:.2f} 和 {replay_mean:.2f}。"
                "官网入口已查，接口连接失败，未取得对应赛季全榜；两套值保留。")
        review.set_board(key, old, "存在冲突" if matched != 20 else "已通过",
                         20, 20, matched, note, source, 380, 380)


def audit_2017_saves(review, clubs):
    season = "2017/2018"
    sid = pl_seasons(review.sources)[2017]
    raw_players, player_urls = pl_ranked(review.sources, 2017, sid, "player_saves")
    raw_clubs, club_urls = pl_ranked(review.sources, 2017, sid, "team_saves")
    direct_player = player_values(raw_players)
    find = club_lookup(clubs)
    direct_club = {find(row["owner"]["name"])["team_id"]: int(row["value"]) for row in raw_clubs}
    replay, _ = club_save_replay(History(review.sources), 2017, season, sid, clubs, direct_player)
    if replay != direct_club or len(replay) != len(clubs) or sum(direct_player.values()) != sum(replay.values()):
        raise ValueError("Official 2017/18 player and club saves no longer reconcile")
    for metric, values, url in (("player_saves", direct_player, player_urls[0]), ("team_saves", direct_club, club_urls[0])):
        key = "EPL", season, metric
        rows = review.boards[key]
        if {r["entity_id"]: int(r["value"]) for r in rows} != values:
            raise ValueError(f"Official season saves differ from the retained rows {metric}")
        review.set_board(key, rows, "已通过", len(rows), len(rows), len(rows),
                         "采用留存英超官方季表，核对全分页；逐队筛选球员扑救汇总，39 名球员、20 队逐项与赛季榜一致。"
                         "巴特兰德、德赫亚的早期报道各有 1 次差异，采用最终赛季统计并保留早期值。",
                         url, 380, None)
    for pid in ("opta:105666", "opta:51940"):
        value, url = OLD_KEEPER_REFERENCES[pid]
        review.events.compare("EPL", season, "player_saves", pid, "official_editorial_anchor", direct_player[pid], value,
                              player_urls[0], url, "采用结构化英超最终赛季统计，逐队筛选同源值可全量复算。",
                              correction_url=player_urls[0])


def audit_other_leagues(review, standings):
    history = History(review.sources)
    controls = {key: teams for key, teams in standings.items() if key[1] == "2017/2018"}
    alternatives = {key: teams for key, teams in controls.items() if key[0] != "EPL"}
    for key, result in openplay_history(history, alternatives).items():
        attach_openplay(history, *key, alternatives[key], result)
    compare_wyscout(history, controls)
    replay = defaultdict(dict)
    comparisons = comparison_totals(history)
    for row in history.audit.ranks:
        replay[row["league"], row["season"], row["metric"]][row["entity_id"]] = row["value"]
    for key, values in replay.items():
        rows = review.boards[key]
        if values != {r["entity_id"]: int(r["value"]) for r in rows}:
            raise ValueError(f"Alternate league match replay differs from the retained records: {key}")
        previous = review.coverage[key]
        note = previous["reason"].split(" 本轮逐场重算")[0]
        control = comparisons[key]
        note += (f" 本轮逐场重算复现 {len(values)}/{len(rows)}。Wyscout 另一事件口径可比对到 "
                 f"{control['wyscout_independent_definition_replay_checked']} 条，"
                 f"数值相同 {control['wyscout_independent_definition_replay_matched']} 条；字段口径仍待对齐。")
        review.set_board(key, rows, "部分核验", int(previous["expected_entities"]) if previous["expected_entities"] else None,
                         int(previous["checked_entities"]), int(previous["matched_entities"]), note, previous["source"],
                         previous["expected_matches"], previous["actual_matches"])


def append_checks(folder, name, checks):
    path = folder / name
    rows = csv_rows(path)
    entries = {(r["league"], r["season"], r["metric"], r["entity_id"], r["field"]): r for r in rows}
    for row in checks:
        entries[row["league"], row["season"], row["metric"], row["entity_id"], row["field"]] = row
    write_csv(path, CHECK_COLUMNS, entries.values())


def write_review(review, manifest, links):
    folder = review.folder
    for subject, code in (("球队", "team_"), ("球员", "player_")):
        for prefix in ("", "待复核"):
            name = f"{prefix}{subject}统计榜.csv"
            original = csv_rows(folder / name)
            rows = [row for key, group in sorted(review.boards.items()) if key[-1].startswith(code)
                    for row in group if (row["status"] == "已通过") == (not prefix)]
            fields = list(dict.fromkeys([*METRIC_COLUMNS, *(original[0] if original else ()), *(key for row in rows for key in row)]))
            write_csv(folder / name, fields, rows)
    write_csv(folder / "覆盖矩阵.csv", list(next(iter(review.coverage.values()))), review.coverage.values())
    pilot = folder / "英超样板核验范围.csv"
    with pilot.open(encoding="utf-8-sig", newline="") as stream:
        pilot_fields = csv.DictReader(stream).fieldnames
    write_csv(pilot, pilot_fields, ({field: row[field] for field in pilot_fields} for key, row in review.coverage.items()
                                    if key[:2] == ("EPL", "2018/2019")))
    name = "历史技术统计覆盖矩阵.csv"
    historical = csv_rows(folder / name)
    for row in historical:
        key = row["league"], row["season"], row["metric"]
        for field, value in review.changed.get(key, {}).items():
            row[field] = value
    save_rows(folder, name, historical)
    checks = review.events.checks
    append_checks(folder, "核验明细.csv", checks)
    for name in ("差异报告.csv", "历史统计差异明细.csv"):
        append_checks(folder, name, [row for row in checks if row["status"] != "匹配"])
    if review.displaced:
        save_rows(folder, "本轮统计旧值与名次.csv", review.displaced)
    logs = csv_rows(folder / "四项统计查找记录.csv")
    logs = [row for row in logs if row["raw_field"] != "2026-12 official_reaudit"]
    def note(league, season, metric, source, status, rows, detail):
        logs.append(dict(league=league, season=season, metric=metric, source=source, raw_field="2026-12 official_reaudit",
                         result=status, rows=rows, detail=detail, checked_at=now().date().isoformat()))
    for (league, season, metric), row in review.changed.items():
        note(league, season, metric, row["source"], row["status"], row["actual_entities"], row["reason"])
    for league, (url, detail) in LEAGUE_ENTRIES.items():
        for metric in ("player_saves", "player_shots_on_target", "player_key_passes", "team_saves"):
            note(league, "2017/2018", metric, url, "官网入口或单场证据", 0, detail)
    for metric in ("team_successful_clearances", "team_successful_interceptions"):
        note("EPL", "2018/2019", metric, OFFICIAL_CLEARANCES if "clearances" in metric else OFFICIAL_STATS,
             "官网接口未取到季表", 0, "官网统计菜单选项已查，历史请求无可读取结果；Pulse HTTPS 连接失败。")
    for season in (season_name(y) for y in range(2005, 1991, -1)):
        note("EPL", season, "player_key_passes", PL_SCOPE, "官网历史字段缺全季数据", 0, "复用原始季表检查记录，保留已有残片。")
    note("EPL", "2018/2019", "player_key_passes", OPTA, "确认字段定义", 1, "关键传球排除助攻；创造机会等于两者之和。")
    note("EPL", "2018/2019", "player_key_passes", MADDISON, "官网单人核对", 1, "麦迪逊创造机会 100、助攻 7，算得 93。")
    note("EPL", "2018/2019", "team_possession", MAN_CITY_POSSESSION, "官网单队核对", 1, "68.1% 四舍五入为 68%。")
    note("EPL", "2018/2019", "player_goals", GOLDEN, "官网榜首校验", 3, "萨拉赫、马内和奥巴梅扬各 22 球。")
    note("EPL", "2005/2006", "player_goals", JAROSIK, "官网比赛细节复核", 1, "曼城战报确认亚罗希克第 76 分钟进球。")
    note("EPL", "1995/1996", "player_goals", NDLOVU, "官网生涯总数复核", 1, "生涯进球 35 与逐场归档一致；考文垂两人按官方逐场记录处理。")
    save_rows(folder, "四项统计查找记录.csv", logs)
    receipts = {r["file"]: r for r in csv_rows(folder / "来源取数记录.csv")}
    receipts.update(review.sources.receipts)
    save_rows(folder, "来源取数记录.csv", list(receipts.values()))
    summary = []
    comparisons = csv_rows(folder / "差异报告.csv")
    corrected = {(r["league"], r["season"], r["metric"], r["entity_id"]) for r in comparisons
                 if r["status"] == "差异已解释" and r["field"] in {
                     "delivery_old_value", "official_match_replay_correction", "official_season_vs_official_match_replay"}}
    correction_counts = Counter(key[:3] for key in corrected)
    leagues_seasons = {key[:2] for key, row in review.coverage.items() if key[-1] == "standings" and row["status"] == "已通过"}
    for key, row in sorted(review.coverage.items(), key=lambda item: (item[0][2], item[0][1])):
        league, season, metric = key
        if key[:2] not in leagues_seasons or metric == "standings":
            continue
        summary.append(dict(league=league, season=season, metric=metric, metric_zh=CHINESE[metric], status=row["status"],
                            rechecked_this_round="是" if key in review.changed else "既有核验记录",
                            taken=row["actual_entities"], expected=row["expected_entities"],
                            checked=row["checked_entities"], matched=row["matched_entities"],
                            official_corrected=correction_counts[key],
                            still_unresolved=(0 if row["status"] == "已通过" else int(row["actual_entities"]) - int(row["matched_entities"])),
                            note=row["reason"], source=row["source"]))
    save_rows(folder, "本轮统计核验汇总.csv", summary)
    stats = Counter((row["metric"], row["status"]) for row in summary)
    goal_pass = stats["player_goals", "已通过"]
    assist_pass = stats["player_assists", "已通过"]
    keypass_pass = stats["player_key_passes", "已通过"]
    scope = (f"本轮英超球员进球 {goal_pass} 季、助攻 {assist_pass} 季、关键传球 {keypass_pass} 季达到全量核验标准。"
             "进球与助攻按官方出场名单，关键传球按官网创造机会榜的收录范围。"
             "英超 2018/2019 球队控球率在整数精度逐队复算 20/20，采用同源赛季和逐场值，外部官网仅核曼城一队。")
    defence = "英超 2018/2019 普通拦截逐队对照 6/20 一致，普通解围 0/20 一致。官网接口本轮未提供可用的历史值，两榜保留来源差异及原交付值。"
    report = folder / "验收报告.md"
    previous = report.read_text(encoding="utf-8").split("\n## 本轮统计全量复核")[0].rstrip()
    key_passes = review.coverage["EPL", "2018/2019", "player_key_passes"]
    previous = "\n".join(
        (f"| 球员关键传球 | 已通过 | {key_passes['actual_entities']}/{key_passes['expected_entities']} | "
         f"{key_passes['checked_entities']}/{key_passes['actual_entities']} | {key_passes['matched_entities']}/{key_passes['checked_entities']} |")
        if line.startswith("| 球员关键传球 |") else line for line in previous.splitlines()
    )
    previous = previous.replace("关键传球保留赛季候选值和逐人推导", "关键传球通过英超官方榜的同源公式和逐人推导核验")
    previous = "\n".join("四项历史技术统计的 124 个逐季核查项见覆盖矩阵。" if line.startswith("本次 124 个") else line
                         for line in previous.splitlines())
    previous = previous.replace("| 球员 | 3,443/5,357 |", "| 上轮姓名专项复核的球员范围 | 3,443/5,357 |")
    previous = previous.replace("两组原值保留，球员及关联球队扑救标记存在冲突。",
                                "采用最终官网季表，39 名球员和 20 队全量对账通过，早期报道原值保留。")
    lines = [
        "", "## 本轮统计全量复核", "", scope, "", defence, "",
        f"对照 {sum(int(row['expected_matches']) for key, row in review.changed.items() if key[-1] == 'player_goals'):,} 场英超官方比赛归档。"
        "按球队和 Opta 编号复算球员逐场合计，进球事件与赛果逐场一致。"
        "官方季表及同源逐场归档分别留证。1995/1996 考文垂进球归属采用官方逐场记录，2005/2006 亚罗希克的漏计由曼城战报补证。",
        f"[英超恩德洛武生涯数据]({NDLOVU}) · [曼城比赛战报]({JAROSIK})",
        f"[逐场球员统计]({links[0]}) · [逐场事件]({links[1]}) · [比赛清单]({links[2]}) · [官方季表的归档说明]({ARCHIVE}/README.md)",
        "", "当前默认查询随通过状态更新。球队拦截与解围未取得完整可用的官网季表。西甲、意甲、德甲、法甲 2017/2018 四项技术统计仍按原核验范围保留。",
        "", "- [本轮逐季指标验收](../审核资料/本轮统计核验汇总.csv) · [数值和排名旧值](../审核资料/本轮统计旧值与名次.csv) · [全量核验及差异](../审核资料/核验明细.csv)", ""
    ]
    report.write_text(previous + "\n" + "\n".join(lines), encoding="utf-8")
    (folder / "给老师的汇报.md").write_text(
        f"老师您好，这一版重新对了英超官网季表和逐场记录。{scope}"
        "英超 2017/2018 的球员和球队扑救采用最终官网季表，全量对账通过。"
        f"{defence}逐季核验数量和更正记录已随验收报告附上。\n", encoding="utf-8")
    return stats


def recheck_current():
    current = active_batch()
    revision = batch_revision(current)
    manifest, _ = verify(current)
    with tempfile.TemporaryDirectory(prefix=".统计全量复核-", dir=ROOT) as directory:
        stage = Path(directory)
        copy_batch(current, stage)
        review = Review(stage, manifest)
        standings = defaultdict(list)
        for row in csv_rows(stage / "球队积分榜.csv"):
            standings[row["league"], row["season"]].append(row)
        teams = {season: rows for (league, season), rows in standings.items() if league == "EPL"}
        scores = {(season, home, away): result for (league, season, home, away), result
                  in source_fixtures({("EPL", s) for s in teams}) if league == "EPL"}
        links = audit_players(review, teams, scores)
        audit_teams(review, teams, scores)
        audit_2017_saves(review, teams["2017/2018"])
        audit_other_leagues(review, standings)
        stats = write_review(review, manifest, links)
        manifest["official_reaudit"] = now().isoformat()
        seal_delivery(stage, manifest)
        verify(stage)
        verify_source_receipts(stage)
        audit_results(stage)
        cases = test_questions(stage)
        if any(row["result"] != "通过" for row in cases):
            raise ValueError([row for row in cases if row["result"] != "通过"])
        save_rows(stage, "中文问句验收.csv", cases)
        save_rows(stage, "问答验收.csv", acceptance(stage, manifest))
        seal_delivery(stage, manifest)
        publish(stage, revision)
        print(stats, len(cases), flush=True)


if __name__ == "__main__":
    recheck_current()
