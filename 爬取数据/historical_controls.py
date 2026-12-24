"""Independent-source replay for the 2017/18 event archive and audited source notes."""

from __future__ import annotations

import json
import sys
import zipfile
from collections import Counter, defaultdict

from historical_sources import OPENPLAY, OPTA, PL_SCOPE
from historical_stats import METRICS, club_lookup, name_key
from metrics import COUNTRIES, POSITION_TAGS, WYSCOUT, read_wyscout_matches, source_name, wyscout_clubs
from sources import CACHE, csv_rows

WY_EVENTS = "https://ndownloader.figshare.com/files/14464685"
WY_MD5 = "7c20e8647e7eda58d7838a0c7b1ec6ab"
WY_KEY = "https://dataglossary.wyscout.com/key_pass/"
GREEN = "https://www.squawka.com/en/cult-corner/premier-league-best-goalkeepers-records-saves-clean-sheets/"
FPL_ARCHIVE = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"
COMPARISON_FIELDS = ("official_editorial_anchor", "opta_vs_whoscored_replay",
                     "wyscout_independent_definition_replay", "historical_fpl_saves")


def note_early_alternatives(history, standings):
    for year in range(2005, 1991, -1):
        season, slug = f"{year}/{year+1}", f"{year}-{year+1}"
        for metric in METRICS:
            section = ("keepers" if "saves" in metric else "shooting" if "shots" in metric else "passing")
            url = f"https://fbref.com/en/comps/9/{slug}/{section}/{slug}-Premier-League-Stats"
            history.attempt("EPL", season, metric, url, section, "直接访问受阻", 0, "直接请求 HTTP 403。不能判定未统计。")
    tid = club_lookup(standings["EPL","2004/2005"])("Norwich City")["team_id"]
    history.record_player("opta:1243", "Robert Green", "EPL", "2004/2005", (tid,), "1980-01-18")
    history.fragments.append(dict(league="EPL", season="2004/2005", metric="player_saves", entity_id="opta:1243",
                                  entity="Robert Green", raw_field="Saves season editorial quote", raw_value=178, source=GREEN))
    history.attempt("EPL", "2004/2005", "player_saves", GREEN, "Saves season editorial quote", "取得单球员史料", 1,
                    "单一专业网站的历史值，罗伯特·格林 178 次，无同口径全季人表")
    history.audit.coverage["EPL","2004/2005","player_saves"]["status"] = "部分取得"
    history.audit.coverage["EPL","2004/2005","player_saves"]["reason"] += "另查到罗伯特·格林单人赛季值，保留为史料残片。"


def comparison_totals(history):
    totals = defaultdict(Counter)
    for entry in history.audit.checks:
        key = (entry["league"], entry["season"], entry["metric"])
        field = entry["field"]
        if field in COMPARISON_FIELDS:
            totals[key][f"{field}_checked"] += 1
            totals[key][f"{field}_matched"] += entry["status"] == "匹配"
    return totals


def compare_fpl_backups(history):
    for year in (2016, 2017, 2018):
        season, slug = f"{year}/{year + 1}", f"{year}-{(year + 1) % 100:02d}"
        url = f"{FPL_ARCHIVE}/{slug}/players_raw.csv"
        path = history.sources.fetch(f"扩展/fpl-audit/{slug}-players-raw.csv", url)
        backup = {}
        for row in csv_rows(path):
            if int(row["saves"]) > 0:
                entity = f"opta:{row['code']}"
                if entity in backup:
                    raise ValueError(f"duplicate FPL archive player: {season} {entity}")
                backup[entity] = int(row["saves"])
        league_rows = [row for row in history.audit.ranks
                       if (row["league"], row["season"], row["metric"]) == ("EPL", season, "player_saves")
                       and int(row["value"]) > 0]
        if backup.keys() != {row["entity_id"] for row in league_rows}:
            raise ValueError(f"FPL and league archive differ in positive-save player coverage: {season}")
        matched = 0
        for row in league_rows:
            entity = row["entity_id"]
            saves, reference = int(row["value"]), backup[entity]
            league_rank = 1 + sum(int(peer["value"]) > saves for peer in league_rows)
            fpl_rank = 1 + sum(peer > reference for peer in backup.values())
            rank_change = "两份快照名次一致" if league_rank == fpl_rank else f"赛季快照第 {league_rank}，FPL 快照第 {fpl_rank}"
            matched += history.audit.compare(
                "EPL", season, "player_saves", entity, "historical_fpl_saves", saves, reference, row["source"], url,
                f"保留两套快照，差异成因待查。{rank_change}。正式榜采用英超赛季统计快照。",
            )
        history.attempt("EPL", season, "player_saves", url, "saves", "历史快照交叉核查", len(backup),
                        f"FPL 历史备份中扑救为正的球员以 Opta ID 与赛季榜全量匹配，{matched} 人数值一致。"
                        "FPL 存档上游为英超 Fantasy，未计作独立统计供应商。")


def compare_wyscout(history, standings):
    try:
        import ijson
    except ImportError:
        sys.path.insert(0, str(CACHE / "扩展/python"))
        import ijson
    s = history.sources
    path = s.fetch("扩展/pilot/events_wyscout.pending", WY_EVENTS, expected_md5=WY_MD5)
    people = {x["wyId"]: source_name(x["firstName"] + " " + x["lastName"]).strip()
              for x in json.loads(s.wyscout_file("players.json").read_bytes())}
    stats = defaultdict(dict)
    for row in history.audit.ranks:
        if row["season"] == "2017/2018":
            stats[row["league"], row["metric"]][row["entity_id"]] = row
    with zipfile.ZipFile(path) as archive:
        for league, (country, _, _, _) in COUNTRIES.items():
            season = "2017/2018"
            clubs = standings[league, season]
            _, fixtures, tally, _ = read_wyscout_matches(s, league)
            find = club_lookup(clubs)
            team_ids = {tid: find(name)["team_id"] for tid, name in wyscout_clubs(s, tally).items()}
            games, event_ids, roster = set(), set(), defaultdict(set)
            counts = {k: Counter() for k in METRICS}
            with archive.open(f"events_{country}.json") as stream:
                for event in ijson.items(stream, "item"):
                    mid, tid, pid, eid = (event[key] for key in ("matchId", "teamId", "playerId", "id"))
                    if tid not in fixtures.get(mid, ()) or eid in event_ids:
                        raise ValueError(f"Wyscout duplicate event or wrong match/team {league} {mid} {eid}")
                    event_ids.add(eid)
                    games.add(mid)
                    tags = {tag["id"] for tag in event["tags"]}
                    is_shot = event["eventId"] == 10 or event["subEventId"] in {33, 35}
                    save = event["eventId"] == 9 and 1801 in tags and 101 not in tags
                    if pid > 0:
                        roster[pid].add(team_ids[tid])
                        counts["player_saves"][pid] += int(save)
                        counts["player_shots_on_target"][pid] += int(is_shot and 102 not in tags and (101 in tags or bool(tags & POSITION_TAGS)))
                        counts["player_key_passes"][pid] += int(302 in tags)
                        counts["team_saves"][team_ids[tid]] += int(save)
            if games != set(fixtures):
                raise ValueError(f"Wyscout events do not cover every game {league}")
            names = defaultdict(set)
            for pid in roster:
                if pid in people:
                    names[name_key(people[pid])].add(pid)
            for metric in METRICS:
                rows, other = stats[league, metric], counts[metric]
                pairs = {}
                if metric == "team_saves":
                    pairs = {eid: eid for eid in rows.keys() & other.keys()}
                else:
                    for eid, row in rows.items():
                        line_id = history.players[eid].get("lineup_id")
                        available = {int(line_id.split(":")[1])} if line_id else names[name_key(row["entity"])]
                        candidates = {pid for pid in available if roster[pid] & set(row["team_ids"].split(";"))}
                        if len(candidates) == 1:
                            pairs[eid] = next(iter(candidates))
                field = {"player_saves": "eventId=9, accurate 1801, no goal 101", "team_saves": "by match team, keeper events",
                         "player_shots_on_target": "shot and goal 101 or on-target zones 1201–1209", "player_key_passes": "legacy tag 302"}[metric]
                matched = 0
                for eid, alt in pairs.items():
                    row = rows[eid]
                    matched += history.audit.compare(league, season, metric, eid, "wyscout_independent_definition_replay",
                                                     row["value"], other[alt], row["source"], WYSCOUT,
                                                     resolution="定义及漏记事件会影响直接对比，只保留为外部核验线索")
                info = f"独立 Wyscout 事件 {len(games)} 场，{len(event_ids)} 条。可配对 {len(pairs)}，值相同 {matched}。　"
                info += "旧标签须有明确得分机会。" if metric == "player_key_passes" else "事件编码与赛季直接值的口径差异待核。"
                history.attempt(league, season, metric, WY_EVENTS, field, "独立来源对照", len(pairs), info)


def metric_dictionary():
    return [
        dict(scope="英超 2006/2007–2018/2019", metric="球员关键传球", raw_field="total_att_assist; goal_assist",
             relation="field_semantics", decision="total_att_assist 为包括助攻的创造机会。先关联当季同源 goal_assist 再相减。它与 Key Pass 标签相似，录入使用原字段名。", evidence=f"{OPTA} | https://www.premierleague.com/en/news/1224239 | https://www.fotmob.com/leagues/47/stats/season/12776/players/total_att_assist/premier-league"),
        dict(scope="五大联赛 2017/2018", metric="球员关键传球", raw_field="Wyscout 302; Openplay key_passes - assists",
             relation="definition_differs", decision="Wyscout 旧标签要求明确得分机会。Openplay 是可关联射门的前序事件，扣除该来源记录的进球助攻后再对照。", evidence=f"{WY_KEY} | {OPENPLAY}"),
        dict(scope="英超 2006/2007–2012/2013", metric="球队扑救", raw_field="teams/saves; players/saves + teams=ID",
             relation="incomplete_endpoint", decision="直榜数量不足或联赛合计偏低，采用按当场球队切分的球员榜。逐人核对各队加总与全季值，并保留直榜差异。", evidence=PL_SCOPE),
        dict(scope="英超 1992/1993–2005/2006", metric="四项历史技术统计", raw_field="赛季端点及历史点球汇总",
             relation="public_coverage_break", decision="官网公开说明列出 2006/2007 的详细统计起点。早期端点实查部分有残片，具体范围逐季登记。未证实为赛事规则变动。", evidence=PL_SCOPE),
        dict(scope="英超与其他四联赛", metric="球员射正、球员及球队扑救", raw_field="ontarget_scoring_att; saves; shots_on_target",
             relation="direct_or_replay", decision="Opta 射正区分末位防守者阻挡。一脚击中门框而未进球通常不计射正；扑救使用门将扑救字段，点球大战排除。Openplay 的未封堵被扑射门定义留作对照。", evidence=f"{OPTA} | {OPENPLAY}"),
    ]
