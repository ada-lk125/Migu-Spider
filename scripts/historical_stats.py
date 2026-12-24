"""Reconcile official league rankings and the versioned WhoScored match archive."""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import permutations

from backfill import Audit
from historical_sources import FIELDS, OPENPLAY, PL_SCOPE, openplay_file, pl_ranked, pl_seasons, pl_teams
from metrics import metric_row
from review_fixtures import source_fixtures
from sources import CACHE, SourceError, csv_rows, now
from standings import club_key, season_name

METRICS = tuple(FIELDS)[:4]
COMP = {"EPL": "eng", "ESP": "esp", "ITA": "ita", "GER": "ger", "FRA": "fra"}
ROSTER = "https://raw.githubusercontent.com/ethankaufman/PL-History-Dashboard/b2e5f4e72762bbaa1d2768836db9aa9f96a296d3/data/player_seasons.csv"
FOOTY_PENALTIES = "https://www.premierleague.com/en/news/846226/record-of-premier-league-penalties"
FAB = "https://www.premierleague.com/en/news/1250127"
BURNLEY = "https://www.premierleague.com/en/news/1258529"
MADDISON = "https://www.premierleague.com/en/news/1224239"
OLD_KEEPER_REFERENCES = {
    "opta:105666": (145, "https://www.premierleague.com/en/news/694830"),
    "opta:37096": (137, "https://www.premierleague.com/es/news/758747"),
    "opta:131897": (124, "https://www.premierleague.com/es/news/758747"),
    "opta:51940": (116, "https://www.premierleague.com/en/news/1220124"),
}
ALIASES = {
    "brighton": "brightonandhovealbion", "cardiff": "cardiffcity", "huddersfield": "huddersfieldtown",
    "leicester": "leicestercity", "mancity": "manchestercity", "manutd": "manchesterunited", "newcastle": "newcastleunited",
    "tottenham": "tottenhamhotspur", "westham": "westhamunited", "wolves": "wolverhamptonwanderers",
    "stoke": "stokecity", "swansea": "swanseacity", "wba": "westbromwichalbion", "qpr": "queensparkrangers",
    "hull": "hullcity", "norwich": "norwichcity", "atletico": "atleticomadrid", "celtavigo": "celtadevigo", "deportivo": "deportivolacoruna",
    "acmilan": "milan", "inter": "internazionale", "verona": "hellasverona", "bayern": "bayernmunchen",
    "fckoln": "koln", "hamburg": "hamburgersv", "hannover": "hannover96", "herthaberlin": "herthabsc",
    "leverkusen": "bayerleverkusen", "mainz": "mainz05", "rbl": "rbleipzig", "schalke": "schalke04",
    "amiens": "amienssc", "lyon": "olympiquelyonnais", "marseille": "olympiquemarseille",
}


def name_key(name):
    return club_key(name.replace("ł", "l").replace("Ł", "L"))


def club_lookup(rows):
    clubs = {club_key(row["team"]): row for row in rows}

    def find(name):
        key = club_key(name)
        return clubs[ALIASES.get(key, key)]

    return find


@dataclass
class History:
    sources: object
    audit: Audit = field(default_factory=Audit)
    players: dict = field(default_factory=dict)
    memberships: dict = field(default_factory=lambda: defaultdict(set))
    team_ids: dict = field(default_factory=lambda: defaultdict(set))
    attempts: list = field(default_factory=list)
    formula: list = field(default_factory=list)
    aggregate: list = field(default_factory=list)
    fragments: list = field(default_factory=list)

    def attempt(self, league, season, metric, source, field, outcome, rows, detail=""):
        self.attempts.append(dict(league=league, season=season, metric=metric, source=source, raw_field=field,
                                  result=outcome, rows=rows, detail=detail, checked_at=now().date().isoformat()))

    def record_player(self, entity_id, name, league, season, clubs=(), birth="", est_year=None, full=""):
        person = self.players.setdefault(entity_id, dict(name=name or "", full=full or name or "", birth=birth, year=est_year))
        if birth and person["birth"] and birth != person["birth"]:
            raise ValueError(f"birth date conflicts for {entity_id}")
        if birth:
            person["birth"] = birth
        self.memberships[league, season, entity_id].update(clubs)


def count_value(value):
    if type(value) not in (int, float) or int(value) != value or value < 0:
        raise ValueError(f"invalid integer count {value}")
    return int(value)


def opta_player(owner):
    external = owner.get("altIds", {}).get("opta", "")
    if external.startswith("p") and external[1:].isdigit():
        return f"opta:{external[1:]}"
    return f"pulse:{int(owner['id'])}"


def player_values(raw):
    values = {opta_player(row["owner"]): count_value(row["value"]) for row in raw}
    if len(values) != len(raw):
        raise ValueError("duplicate player in source ranking")
    return values


def openplay_history(history, standings):
    try:
        import duckdb
    except ImportError:
        sys.path.insert(0, str(CACHE / "扩展/python"))
        import duckdb
    sources = history.sources
    receipt = sources.fetch("扩展/openplay/SHA256SUMS.txt", f"{OPENPLAY}/SHA256SUMS.txt")
    checksums = {name: digest for digest, name in (line.split() for line in receipt.read_text().splitlines() if line)}
    files = {name: str(openplay_file(sources, f"{name}.parquet", checksums))
             for name in ("matches", "player_match_stats", "team_match_stats", "players")}
    issue_path = openplay_file(sources, "data_issues.csv", checksums)
    openplay_file(sources, "known_gaps.csv", checksums)
    issues = defaultdict(list)
    for problem in csv_rows(issue_path):
        issues[problem["comp"], problem["season"]].append(problem)
    db = duckdb.connect()
    seasons = {}
    schedules = defaultdict(dict)
    for (league, season, home, away), score in source_fixtures(set(standings)):
        schedules[league, season][home, away] = score
    for (league, season), clubs in standings.items():
        year = int(season[:4])
        if league == "EPL" and year < 2014:
            continue
        code, year_code = COMP[league], season[2:4] + season[7:9]
        find = club_lookup(clubs)
        rows = db.execute("""SELECT match_id, home_team_id, home_team, away_team_id, away_team,
                            home_score, away_score, score_matches_events FROM read_parquet(?)
                            WHERE comp=? AND season=?""", [files["matches"], code, year_code]).fetchall()
        if len({row[0] for row in rows}) != len(rows):
            raise ValueError(f"duplicate Openplay fixture {league} {season}")
        by_id, schedule = {}, {}
        for mid, hid, home, aid, away, hg, ag, consistent in rows:
            left, right = find(home)["team_id"], find(away)["team_id"]
            if (left, right) in schedule:
                raise ValueError(f"duplicate pair {league} {season} {home} {away}")
            by_id[mid] = (hid, aid)
            schedule[left, right] = (hg, ag)
            history.team_ids[league, season, left].add(f"openplay:{hid}")
            history.team_ids[league, season, right].add(f"openplay:{aid}")
        club_ids = {key: find(name)["team_id"] for _, hid, home, aid, away, *_ in rows
                    for key, name in ((hid, home), (aid, away))}
        expected = {row["team_id"] for row in clubs}
        full = set(schedule) == set(permutations(expected, 2))
        if full:
            if schedules[league, season] != schedule:
                raise ValueError(f"Openplay and independently acquired scores differ: {league} {season}")
        params = [files["player_match_stats"], code, year_code]
        players = db.execute("""SELECT player_id, player, team_id, count(*), count(DISTINCT match_id),
                               sum(saves), sum(shots_on_target), sum(key_passes), sum(assists)
                               FROM read_parquet(?) WHERE comp=? AND season=? AND played
                               GROUP BY player_id,player,team_id""", params).fetchall()
        bio = dict(db.execute("SELECT player_id,birth_year_est FROM read_parquet(?)", [files["players"]]).fetchall())
        stats = {metric: Counter() for metric in METRICS}
        identities, memberships = {}, defaultdict(set)
        for pid, name, tid, apps, unique_apps, saves, sot, chances, assists in players:
            if apps != unique_apps or min(saves, sot, chances, assists, chances-assists) < 0:
                raise ValueError(f"Openplay invalid count: {league} {season} {pid}")
            entity_id = f"openplay:{pid}"
            if name or entity_id not in identities:
                identities[entity_id] = name or ""
            memberships[entity_id].add(club_ids[tid])
            stats["player_saves"][entity_id] += saves
            stats["player_shots_on_target"][entity_id] += sot
            stats["player_key_passes"][entity_id] += chances-assists
            stats["team_saves"][club_ids[tid]] += saves
        team_stats = db.execute("""SELECT match_id,team_id,saves FROM read_parquet(?)
                                  WHERE comp=? AND season=?""", [files["team_match_stats"], code, year_code]).fetchall()
        keys = {(mid, tid) for mid, tid, _ in team_stats}
        if len(keys) != len(team_stats) or keys != {(mid, tid) for mid, sides in by_id.items() for tid in sides}:
            raise ValueError(f"Openplay team match coverage {league} {season}")
        by_team = Counter()
        for _, tid, saves in team_stats:
            by_team[club_ids[tid]] += count_value(saves)
        if stats["team_saves"] != by_team:
            raise ValueError(f"Openplay player and club save aggregates disagree {league} {season}")
        flagged = len(issues[code, year_code]) + sum(not row[-1] for row in rows)
        seasons[league, season] = (stats, identities, memberships, bio, len(rows), full, flagged)
    db.close()
    return seasons


def attach_openplay(history, league, season, clubs, result):
    stats, identities, memberships, bio, fixtures, full, flagged = result
    teams = {row["team_id"]: row["team"] for row in clubs}
    for pid, name in identities.items():
        history.record_player(pid, name, league, season, memberships[pid], est_year=bio.get(int(pid.split(":")[1])))
    for metric, counts in stats.items():
        is_team = metric == "team_saves"
        display = teams if is_team else identities
        rows = [metric_row(pid, display[pid], value, ";".join(sorted(memberships[pid])))
                for pid, value in counts.items() if value > 0 or is_team]
        summary = f"WhoScored 逐场 {fixtures} 场。逐场比分{'与基准一致' if full else '覆盖不完整'}。源档案标记异常 {flagged} 项。"
        if metric == "player_key_passes":
            summary += "同源 shot linkage key_passes 减 assists。标签覆盖与 Opta 发布榜可能不同。"
        if metric == "player_shots_on_target":
            summary += "源定义为进球加未封堵的被扑射门，末位防守者封堵规则还需外核。"
        if is_team:
            summary += f"逐场球队扑救与球员按当场球队汇总后 {len(teams)} 队可对账。"
        summary += "仍需同口径赛季榜逐项外核。"
        source = f"{OPENPLAY}/{'team_match_stats' if is_team else 'player_match_stats'}.parquet"
        field = {"player_saves": "saves", "player_shots_on_target": "shots_on_target",
                 "player_key_passes": "key_passes - assists", "team_saves": "saves"}[metric]
        history.attempt(league, season, metric, source, field, "逐场回算", len(rows), summary)
        history.audit.add(league, season, metric, rows, source, "部分核验", f"openplay_v0.1.0:{field}", summary,
                          len(teams) if is_team else None, 0, 0, "待核样本，CC BY 4.0 Noah Bair", len(teams)*(len(teams)-1), fixtures)


def official_history(history, standings, openplay):
    sources = history.sources
    seasons = pl_seasons(sources)
    roster_file = sources.fetch("扩展/pilot/ethan_players", ROSTER)
    roster = defaultdict(lambda: defaultdict(list))
    for row in csv_rows(roster_file):
        if row["player_id"].isdigit():
            roster[int(row["season"][:4])]["opta:"+row["player_id"]].append(row)
    for year in range(2018, 1991, -1):
        league, season = "EPL", season_name(year)
        clubs = standings[league, season]
        find = club_lookup(clubs)
        items = {field: pl_ranked(sources, year, seasons[year], field) for field in METRICS}
        if year >= 2006:
            items.update({x: pl_ranked(sources, year, seasons[year], x)
                          for x in ("appearances", "assists", "team_shots_on_target")})
        players = {metric: player_values(items[metric][0]) for metric in METRICS if metric != "team_saves"}
        if year < 2006:
            register_early(history, season, items, players, clubs, roster[year])
            continue
        appearances = player_values(items["appearances"][0])
        assists = player_values(items["assists"][0])
        candidates = {opta_player(row["owner"]): row["owner"] for m, (raw, _) in items.items()
                      if FIELDS[m][0] == "players" for row in raw}
        for pid, owner in candidates.items():
            name = owner["name"]["display"]
            date = owner.get("birth", {}).get("date", {}).get("millis")
            birth = datetime.fromtimestamp(date/1000, timezone.utc).date().isoformat() if date else ""
            member = {find(row["club"])["team_id"] for row in roster[year][pid] if int(row["appearances"]) > 0}
            history.record_player(pid, name, league, season, member, birth)
        for pid, total in assists.items():
            if total > players["player_key_passes"].get(pid, 0):
                raise ValueError(f"assists exceed chances {pid} {season}")
        for pid, chances in players["player_key_passes"].items():
            history.formula.append(dict(league=league, season=season, entity_id=pid, chances_created=chances,
                                        assists=assists.get(pid, 0), key_passes=chances-assists.get(pid, 0)))
        players["player_key_passes"] = {pid: count-assists.get(pid, 0) for pid, count in players["player_key_passes"].items()}
        direct_saves = {find(row["owner"]["name"])["team_id"]: count_value(row["value"]) for row in items["team_saves"][0]}
        roster_saves, club_sources = club_save_replay(history, year, season, seasons[year], clubs, players["player_saves"])
        exact_direct = direct_saves == roster_saves
        team_total = sum(direct_saves.values())
        player_total = sum(players["player_saves"].values())
        saves_reconciled = sum(roster_saves.values()) == player_total and len(roster_saves) == len(clubs)
        if not saves_reconciled:
            roster_saves = direct_saves
        team_sot = sum(count_value(row["value"]) for row in items["team_shots_on_target"][0])
        player_sot = sum(players["player_shots_on_target"].values())
        history.aggregate.append(dict(league=league, season=season, player_saves=player_total, direct_team_saves=team_total,
                                      club_replay_saves=sum(roster_saves.values()), player_shots_on_target=player_sot,
                                      team_shots_on_target=team_sot, club_replay_verified=str(saves_reconciled)))
        for metric, values in {**players, "team_saves": roster_saves}.items():
            is_team = metric == "team_saves"
            source = items[metric][1][0]
            field = FIELDS[metric][1]
            reason = f"英超官方服务单季 {len(items[metric][0])} 行，分页清单已核。"
            history.attempt(league, season, metric, source, field, "取得官方赛季榜", len(items[metric][0]), reason)
            status, checked, matched = "已通过", 0, 0
            if metric in {"player_saves", "team_saves"}:
                if saves_reconciled:
                    checked = matched = len(clubs) if is_team else len(values)
                    reason += "按球队筛选的球员扑救分组复算，球员全季值逐人一致，球队覆盖全量。同为 Opta 上游。"
                else:
                    status = "部分核验"
                    reason += "球员全季与俱乐部切分尚未对账。"
                if is_team and saves_reconciled and not exact_direct:
                    source = club_sources[0]
                    reason += f"球队直榜 {len(direct_saves)} 队、{team_total} 次，和球队筛选回算 {player_total} 次不符。采用与全量球员榜逐人一致的分组回算。"
                    for tid, value in values.items():
                        history.audit.compare(league, season, metric, tid, "team_direct_vs_club_sum", value, direct_saves.get(tid),
                                              source, items[metric][1][0], resolution="使用同源球队筛选逐人汇总，并逐个球员核对赛季总次数",
                                              correction_url=source)
                if year == 2017:
                    status = "存在冲突"
                    reason += "英超同期报道与现行赛季榜的巴特兰德、德赫亚各差 1 次，所涉两队关联待核。"
                    if not is_team:
                        for pid, (old_value, reference) in OLD_KEEPER_REFERENCES.items():
                            history.audit.compare(league, season, metric, pid, "official_editorial_anchor", values.get(pid),
                                                  old_value, source, reference,
                                                  resolution="保留当前官方赛季值和旧报道值，尚不能确认是口径差、修订还是其他原因")
            elif metric == "player_shots_on_target":
                reason += f"官方球队总计 {team_sot}，球员合计 {player_sot}。"
                if player_sot != team_sot:
                    status = "部分核验"
                    history.audit.compare(league, season, metric, "EPL:season", "league_sum", player_sot, team_sot, source, items["team_shots_on_target"][1][0])
                    if year == 2018:
                        for raw in items["team_shots_on_target"][0]:
                            team = raw["owner"]
                            tid = find(team["name"])["team_id"]
                            scoped, links = pl_ranked(sources, year, seasons[year], metric, int(team["id"]))
                            subtotal = sum(player_values(scoped).values())
                            history.audit.compare(league, season, metric, tid, "club_shots_direct_vs_player_sum", subtotal,
                                                  count_value(raw["value"]), links[0], items["team_shots_on_target"][1][0],
                                                  resolution="按队筛选球员射正后汇总，保留球队直榜原值")
                        reason += "20 队分组核对定位到利物浦，球员合计 225 次，球队直榜 226 次。"
            else:
                reason += "Opta 创造机会减同一官方接口的助攻，按稳定 ID 做逐人恒等式检查。"
            if set(values) - (set(row["team_id"] for row in clubs) if is_team else set(appearances)):
                status = "部分核验"
                reason += "有统计记录无法关联到该季官方出场名单。"
            if league == "EPL" and year == 2018:
                official_anchors(history, metric, source, values, clubs)
            reason += compare_openplay(history, league, season, metric, values, source, openplay.get((league, season)))
            if not is_team:
                reason += f"官方出场 {len(appearances)} 人。来源榜包含部分显式零值，未列球员不补零。"
                if metric == "player_key_passes":
                    status = "部分核验"
                    reason += "同口径全量外部榜待核。"
            rows = []
            labels = {row["team_id"]:row["team"] for row in clubs} if is_team else {k:v["name"]["display"] for k,v in candidates.items()}
            for eid, value in values.items():
                row = metric_row(eid, labels[eid], value, ";".join(sorted(history.memberships.get((league, season, eid), ()))))
                if is_team:
                    row["source_entity_id"] = next((i for i in sorted(history.team_ids[league, season, eid])
                                                    if i.startswith("opta:")), "")
                rows.append(row)
            if metric == "player_key_passes":
                field = "total_att_assist-minus-goal_assist"
            elif is_team and saves_reconciled:
                field = "club_scoped_player_saves"
            history.audit.add(league, season, metric, rows, source, status, f"pulse:{field}", reason,
                              len(clubs) if is_team else None, checked, matched, "英超官方服务赛季样本", len(clubs)*(len(clubs)-1), None)


def club_save_replay(history, year, season, sid, clubs, official):
    sources = history.sources
    totals, sums, links = {}, Counter(), []
    find = club_lookup(clubs)
    try:
        for row in pl_teams(sources, year, sid):
            club = find(row["name"])["team_id"]
            if club in totals:
                raise ValueError(f"duplicate club on official team list {season}: {club}")
            alt = row.get("altIds", {}).get("opta")
            if alt:
                history.team_ids["EPL", season, club].add(f"opta:{alt}")
            segment, urls = pl_ranked(sources, year, sid, "player_saves", int(row["id"]))
            values = player_values(segment)
            links.extend(urls)
            sums.update(values)
            totals[club] = sum(values.values())
    except (SourceError, KeyError) as exc:
        history.attempt("EPL", season, "team_saves", PL_SCOPE, "saves", "分组回算受阻", 0, str(exc))
        return {}, []
    if any(sums[pid] != official.get(pid, 0) for pid in set(sums) | official.keys()):
        return {}, []
    if links:
        history.attempt("EPL", season, "team_saves", links[0], "saves; teams=club_id", "逐队逐人复算", len(totals),
                        "各队检索原始 URL 见来源取数记录")
    return totals, links


def compare_openplay(history, league, season, metric, official, source, result):
    if not result:
        return ""
    stats, identities, membership, _, fixtures, _, flagged = result
    other = stats[metric]
    is_team = metric == "team_saves"
    if not is_team:
        names = defaultdict(list)
        for oid in other:
            names[name_key(identities[oid])].append(oid)
        pairs = {}
        for eid in official:
            groups = history.memberships[league, season, eid]
            hits = [oid for oid in names[name_key(history.players[eid]["name"])] if groups & membership[oid]]
            if len(hits) == 1:
                pairs[eid] = hits[0]
    else:
        pairs = dict((eid,eid) for eid in official.keys() & other.keys())
    url = f"{OPENPLAY}/{'team_match_stats' if is_team else 'player_match_stats'}.parquet"
    matched = 0
    for eid, oid in pairs.items():
        matched += history.audit.compare(league, season, metric, eid, "opta_vs_whoscored_replay", official[eid], other[oid], source, url,
                                         resolution="保留两原值。用于对照的发布与回算方法不同，逐条原因待查。")
    history.attempt(league, season, metric, url, "按 Openplay 字典汇总", "逐队/人对照", len(pairs),
                    f"{matched}/{len(pairs)} 值一致，源事件 {fixtures} 场，已标异常 {flagged} 项。可能共用 Opta 上游。")
    return f"另与 WhoScored 回算对照 {matched}/{len(pairs)} 一致，逐条差异见明细。"


def official_anchors(history, metric, source, counts, clubs):
    if metric == "player_saves":
        anchors = [("opta:37096", 148, FAB)]
    elif metric == "team_saves":
        find = club_lookup(clubs)
        anchors = [(find(name)["team_id"], n, BURNLEY) for name, n in
                   (("West Ham", 148), ("Fulham", 147), ("Cardiff", 141), ("Burnley", 140))]
    elif metric == "player_key_passes":
        anchors = [("opta:172780", 100-7, MADDISON)]
    else:
        anchors = []
    for eid, expected, link in anchors:
        assert history.audit.compare("EPL", "2018/2019", metric, eid, "official_editorial_anchor", counts.get(eid), expected, source, link), (metric, eid)


def register_early(history, season, items, values, clubs, roster):
    find = club_lookup(clubs)
    for metric in METRICS:
        raw, urls = items[metric]
        is_team = metric == "team_saves"
        market = "部分取得" if raw else "查过的公开来源未找到"
        reason = (f"官方公开覆盖说明列出 2006/2007 为系统性公开起点，实查赛季端点返回 {len(raw)} 行。"
                  "开放逐场源仅自 2014/2015 起。英超历史点球档案只有点球结果，无法完成全类型扑救或射正。")
        history.attempt("EPL", season, metric, urls[0], FIELDS[metric][1], market, len(raw), reason)
        history.attempt("EPL", season, metric, PL_SCOPE, "公开覆盖边界", "官方说明", 0, reason)
        if metric in {"player_saves", "team_saves", "player_shots_on_target"}:
            history.attempt("EPL", season, metric, FOOTY_PENALTIES, "点球档案", "范围不足", 0, "按赛季解释点球样本")
        expected = len(clubs) if is_team else None
        if not raw:
            history.audit.mark("EPL", season, metric, market, reason, urls[0], expected=expected)
            continue
        for entry in raw:
            owner = entry["owner"]
            if is_team:
                club = find(owner["name"])
                eid, name = club["team_id"], club["team"]
            else:
                eid, name = opta_player(owner), owner["name"]["display"]
                members = {find(r["club"])["team_id"] for r in roster[eid]}
                history.record_player(eid, name, "EPL", season, members, next((r["birth_date"] for r in roster[eid]), ""))
            history.fragments.append(dict(league="EPL", season=season, metric=metric, entity_id=eid, entity=name,
                                          raw_field=FIELDS[metric][1], raw_value=count_value(entry["value"]), source=urls[0]))
        if metric == "player_key_passes":
            reason += "仅保留创造机会原始字段残片，缺同覆盖助攻输入。"
        history.audit.mark("EPL", season, metric, market, reason, urls[0], expected=expected)
