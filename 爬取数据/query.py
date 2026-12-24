"""Small local acceptance adapter for the exported season tables."""

from __future__ import annotations

import argparse
import io
import json
import re
import unicodedata
from pathlib import Path
from collections import defaultdict
from decimal import Decimal

from backfill import LEAGUE_NAMES
from delivery_layout import MANIFEST, complete_batch
from localized_tables import LEGACY_NAMES, embedded_name_records, manifest_names
from metrics import CHINESE
from sources import FRENCH_ATTACHMENTS, FRENCH_REVIEW, FRENCH_ROSTER, FRENCH_SCOPE
from sources import GERMAN_ATTACHMENTS, GERMAN_REVIEW, GERMAN_ROSTER, GERMAN_SCOPE
from sources import (ITALIAN_ATTACHMENTS, ITALIAN_REVIEW, ITALIAN_ROSTER, ITALIAN_SCOPE, ROOT, SPANISH_ATTACHMENTS, SPANISH_BROAD_ARCHIVE, SPANISH_INTAKE_REVIEW,
                     SPANISH_INTAKE_SCOPE, SPANISH_ROSTER, csv_reader, csv_rows, spanish_table_path)
from standings import season_name

SEASON = re.compile(r"(?<!\d)(\d{4}|\d{2})\s*[/–—－-]\s*(\d{4}|\d{2})(?!\d)")
ZH_NUMBERS = {name: n for n, name in enumerate("零一二三四五六七八九十")}
ZH_NUMBERS["两"] = 2
LEAGUE_ALIASES = {**{label: key for key, label in LEAGUE_NAMES.items()}, "Premier League": "EPL", "英格兰超级联赛": "EPL"}
TEAM_ALIASES = {
    "曼城": "Manchester City", "利物浦": "Liverpool", "阿森纳": "Arsenal", "曼联": "Manchester United",
    "切尔西": "Chelsea", "热刺": "Tottenham Hotspur", "朴茨茅斯": "Portsmouth", "米德尔斯堡": "Middlesbrough",
    "尤文": "Juventus", "国际米兰": "Internazionale", "巴萨": "Barcelona", "皇家马德里": "Real Madrid",
    "拜仁": "Bayern München", "巴黎圣日耳曼": "PSG", "汉诺威": "Hannover 96",
}
PLAYER_ALIASES = {
    "萨拉赫": "Mohamed Salah", "马内": "Sadio Mané", "奥巴梅扬": "Pierre-Emerick Aubameyang",
    "阿扎尔": "Eden Hazard", "德布劳内": "K. De Bruyne",
}
PLAYER_STATS = {
    "扑救": "player_saves", "助攻": "player_assists", "射正": "player_shots_on_target",
    "关键传球": "player_key_passes", "进球": "player_goals", "射手": "player_goals",
}
TEAM_STATS = {
    "扑救": "team_saves", "控球率": "team_possession", "拦截": "team_successful_interceptions",
    "解围": "team_successful_clearances", "进球": "team_goals",
}
OTHER_WIMBLEDON = re.compile(r"(?<![A-Za-z])AFC\s*(?:Wimbledon|温布[尔爾]登|温布顿)|米[尔爾]顿[·\s-]*凯恩斯|(?<![A-Za-z])MK\s+Dons\b", re.I)


def get_season(question):
    matches = list(SEASON.finditer(question))
    if len(matches) != 1:
        return None
    first, last = matches[0].groups()
    year = int(first)
    if len(first) == 2:
        year += 1900 if year >= 92 else 2000
    valid_end = int(last) == (year + 1 if len(last) == 4 else (year + 1) % 100)
    return season_name(year) if valid_end else None


def by_named_entity(question, aliases):
    return next((value for label, value in aliases.items() if label in question or value.casefold() in question.casefold()), None)


def mentioned_entities(question, records, subject, *, exclude=()):
    """Prefer the longest overlapping name and keep distinct mentions for context."""
    text = unicodedata.normalize("NFKC", question).casefold()
    excluded = []
    for entity in exclude:
        for name in {entity['original_name'], entity['chinese_name'], *entity['aliases'].split('|')} - {''}:
            normalized = unicodedata.normalize("NFKC", name).casefold()
            excluded.extend(match.span() for match in re.finditer(re.escape(normalized), text))
    hits = []
    for row in records:
        if row["subject"] != subject:
            continue
        names = {row["original_name"]}
        if row["status"] in {"已确认", "官方中文译名", "公开中文译名", "音译补充"}:
            names.update(row["aliases"].split("|"))
            names.add(row["chinese_name"])
        for raw in names - {""}:
            name = unicodedata.normalize("NFKC", raw).casefold()
            pattern = re.escape(name)
            if name.isascii() and name[0].isalnum():
                pattern = "(?<![a-z0-9])" + pattern
            if name.isascii() and name[-1].isalnum():
                pattern += "(?![a-z0-9])"
            hits.extend((match.start(), match.end(), row) for match in re.finditer(pattern, text))
    best = {}
    for left, right, row in sorted(hits, key=lambda hit: (-(hit[1]-hit[0]), hit[0])):
        if any(a <= left and right <= b and (a,b) != (left,right) for a,b in excluded):
            continue
        if any(a <= left and right <= b and (a,b) != (left,right) for a,b in best):
            continue
        best.setdefault((left,right), {})[row["entity_id"]] = row
    return list({key: row for values in best.values() for key, row in values.items()}.values())


def choose_metric(question, named_team, named_player):
    team_hint = named_team or any(part in question for part in ("球队", "哪支", "俱乐部", "队伍"))
    player_hint = named_player or any(part in question for part in ("球员", "守门员", "门将", "射手"))
    if any(part in question for part in ("积分", "冠军")) or re.search(r"积(?:了|有)?(?:多少|几)分", question):
        return "standings"
    for word in ("控球率", "拦截", "解围"):
        if word in question:
            return TEAM_STATS[word]
    for word in ("关键传球", "射正", "助攻", "射手"):
        if word in question:
            return PLAYER_STATS[word]
    for word in ("扑救", "进球"):
        if word in question and named_team and "球队" in question and not any(x in question for x in ("球员", "门将", "守门员")):
            return TEAM_STATS[word]
        if word in question and named_player:
            return PLAYER_STATS[word]
        if word in question and bool(team_hint) != bool(player_hint):
            return TEAM_STATS[word] if team_hint else PLAYER_STATS[word]
    if named_team and re.search(r"排名|排第", question):
        return "standings"
    return None


def lookup(delivery, league, season, metric, *, entity=None, top=1, allow_review=False):
    delivery = complete_batch(delivery)
    coverage = next((row for row in csv_rows(delivery / "覆盖矩阵.csv")
                     if (row["league"], row["season"], row["metric"]) == (league, season, metric)), None)
    manifest = delivery / MANIFEST
    batch = json.loads(manifest.read_bytes()).get("batch", delivery.name) if manifest.is_file() else delivery.name
    result = {"league": league, "season": season, "metric": metric, "batch": batch}
    if coverage is None:
        return {**result, "status": "out_of_coverage", "message": "交付范围内没有该赛季与指标。"}
    result["quality"] = coverage["status"]
    approved = coverage["status"] == "已通过"
    if not approved and (not allow_review or coverage["status"] != "部分核验"):
        return {**result, "status": "unverified", "message": f"暂无通过核验的{CHINESE[metric]}。",
                "reason": coverage["reason"]}
    if metric == "standings":
        filename, entity_column, rank_column = "球队积分榜.csv", "team", "position"
    else:
        subject = "球员" if metric.startswith("player_") else "球队"
        filename = ("" if approved else "待复核") + subject + "统计榜.csv"
        entity_column, rank_column = "entity", "rank"
    rows = [row for row in csv_rows(delivery / filename)
            if row["league"] == league and row["season"] == season and row.get("metric", metric) == metric]
    if entity is not None:
        selected = {entity.casefold()} if isinstance(entity, str) else {item.casefold() for item in entity}
        rows = [row for row in rows if selected & {
            row[entity_column].casefold(), (row.get("entity_id") or row["team_id"]).casefold()}]
        if len(rows) > 1:
            return {**result, "status": "ambiguous_entity", "message": "找到多个同名实体，请使用唯一 ID。"}
    else:
        rows = [row for row in rows if int(row[rank_column]) <= top]
    name_column = "player_name_zh" if metric.startswith("player_") else "team_name_zh"
    path = delivery / LEGACY_NAMES
    if rows and name_column in rows[0]:
        rows = [{**row, "chinese_entity": row[name_column]} for row in rows]
    elif path.is_file():
        labels = {r["entity_id"]: r["chinese_name"] for r in csv_rows(path)
                  if r["league"] == league and r["season"] == season and r["status"] == "已确认"}
        rows = [{**row, "chinese_entity": labels.get(row.get("entity_id") or row.get("team_id"), "")} for row in rows]
    return {**result, "status": ("ok" if approved else "review_only") if rows else "entity_missing", "rows": rows}


def ask(delivery, question, allow_review=False):
    delivery = complete_batch(delivery)
    if re.search(r"第\s*[0-9一二三四五六七八九十]+\s*轮|\d{4}年\d{1,2}月|\d{4}[-/]\d{1,2}[-/]\d{1,2}|截至|每\s*90\s*分钟|主客场|主场|客场|跨赛季|历史累计", question):
        return {"status": "unsupported_scope", "message": "当前只支持联赛赛季结束后的全季榜单。"}
    league_hits = {code for word, code in LEAGUE_ALIASES.items() if word.casefold() in question.casefold()}
    season = get_season(question)
    path = delivery / LEGACY_NAMES
    stored = manifest_names(delivery)
    has_local_names = stored is not None or path.is_file()
    teams, players = [], []
    if has_local_names:
        records = stored if stored is not None else csv_rows(path)
        league_hits.update(r["league"] for r in mentioned_entities(question, records, "league"))
        if stored is not None and season and league_hits:
            season_records = embedded_name_records(delivery, stored, season, league_hits)
        else:
            season_records = [r for r in records if r["season"] == season and r["league"] in league_hits]
        if season_records and "EPL" in league_hits and OTHER_WIMBLEDON.search(unicodedata.normalize("NFKC", question)):
            return {"status": "entity_missing", "season": season, "league": "EPL",
                    "message": "名称指向不同的俱乐部。该赛季英超仅有历史上的 Wimbledon FC 对应记录。"}
        teams = mentioned_entities(question, season_records, "team")
        players = mentioned_entities(question, season_records, "player")
        team = bool(teams)
        player = bool(players)
    else:
        team = by_named_entity(question, TEAM_ALIASES)
        player = by_named_entity(question, PLAYER_ALIASES)
    metric = choose_metric(question, team, player)
    if len(league_hits) != 1 or not season or not metric:
        return {"status": "needs_clarification", "message": "请明确联赛、赛季、指标和球员或球队范围。"}
    top_match = re.search(r"前\s*(\d+|[一二两三四五六七八九十])", question)
    if top_match:
        raw = top_match[1]
        top = int(raw) if raw.isdecimal() else ZH_NUMBERS[raw]
    else:
        top = 1
    if not 1 <= top <= 500:
        return {"status": "unsupported_scope", "message": "榜单名次范围需在 1 至 500 之间。"}
    league = next(iter(league_hits))
    if not has_local_names:
        return lookup(delivery, league, season, metric, entity=player if metric.startswith("player_") else team,
                      top=top, allow_review=allow_review)
    is_player = metric.startswith("player_")
    matches = players if is_player else teams
    if is_player and teams and players:
        ids = {r["entity_id"] for r in teams}
        matches = [r for r in players if ids.intersection(r["team_ids"].split(";"))]
        if not matches:
            return {"status": "entity_missing", "message": "该赛季球队与球员资料不匹配。"}
    groups = {}
    for row in matches:
        groups.setdefault(row["project_entity_id"], []).append(row)
    if len(groups) > 1:
        return {"status": "ambiguous_entity", "league": league, "season": season, "metric": metric,
                "candidates": [{"id": eid, "name": rows[0]["chinese_name"] or rows[0]["original_name"],
                                "team_ids": sorted({tid for r in rows for tid in r["team_ids"].split(";") if tid})}
                               for eid, rows in sorted(groups.items())],
                "message": "请用全名或补充球队确认要查的实体。"}
    if not groups and re.search(r"多少|几[次球分]|排第几|积分", question) and not re.search(r"最多|最高|冠军|榜|前\s*\d", question):
        return {"status": "needs_clarification", "message": "请明确要查询的球队或球员。"}
    entity = {row["entity_id"] for row in season_records if row["subject"] == ("player" if is_player else "team")
              and row["project_entity_id"] in groups} if groups else None
    result = lookup(delivery, league, season, metric, entity=entity, top=top, allow_review=allow_review)
    if groups:
        result["resolved_entity_id"] = next(iter(groups))
    return result


WORLD_CUP = ROOT / "世界杯"
LA_LIGA = ROOT / "西甲"
SERIE_A = ROOT / "意甲"
BUNDESLIGA = ROOT / "德甲"
LIGUE_1 = ROOT / "法甲"


def current_league_delivery():
    legacy = ROOT / "当前交付"
    return legacy if legacy.is_dir() else ROOT / "英超" / "审核资料"


class SpanishLeague:
    """Query final league data while keeping incomplete rows and ranks distinct."""

    league_code = 'ESP'
    league_name = '西甲'
    delivery_root = LA_LIGA
    attachments = SPANISH_ATTACHMENTS
    scope_file = SPANISH_INTAKE_SCOPE
    roster_file = SPANISH_ROSTER
    review_file = SPANISH_INTAKE_REVIEW
    broad_file = SPANISH_BROAD_ARCHIVE

    def __init__(self, delivery=None, audit=None):
        delivery = delivery or self.delivery_root / '当前交付' 
        self.boards = defaultdict(list)
        self.names = defaultdict(dict)
        self.audit = audit or delivery.parent / "审核资料"
        self.intake_scope = {(r['season'],r['metric']):r for r in csv_rows(self.audit / self.scope_file)
                             } if (self.audit / self.scope_file).is_file() else {}
        self.roster = {}
        self.intake_reviews = {}
        self.coverage = {(r['season'],r['metric']):r for r in csv_rows(self.audit / '覆盖矩阵.csv')}
        self.seasons = {r['赛季']:r['状态'] for r in csv_rows(self.audit / '赛季清单.csv',canonical=False)}
        for name,subject,ident,label in (
            ('球队积分榜.csv','team','team_id','team'), ('球队统计榜.csv','team','entity_id','entity'),
            ('球员统计榜.csv','player','entity_id','entity'),
        ):
            attachment = delivery / self.attachments[name]
            for row in csv_rows(attachment if attachment.is_file() else delivery / name):
                season = row['season']
                metric = row.get('metric','standings')
                self.boards[season,metric].append(row)
                entity = row[ident]
                alias = '|'.join((row.get(f'{subject}_aliases',''),row.get('english_name','')))
                record = self.names[season].setdefault((subject,entity),{
                    'subject':subject,'entity_id':entity,'original_name':row[label],
                    'chinese_name':row.get(f'{subject}_name_zh',''),'aliases':alias,
                    'status':row.get('name_status','已确认'),'birth_date':row.get('birth_date',''),
                    'project_id':row.get('name_project_id') or entity,'team_ids':'',
                })
                record['team_ids'] = ';'.join(sorted(
                    (set(record['team_ids'].split(';')) |
                     set((row.get('name_team_ids') or row.get('team_ids','')).split(';'))) - {''}))
        if self.intake_scope:
            from zipfile import ZipFile

            roster = csv_rows(self.audit / self.roster_file, canonical=False)
            source_to_project = {source:r['球员编号'] for r in roster for source in r['全部来源编号'].split(';')}
            self.roster = {r['球员编号']:{
                'subject':'player','entity_id':r['球员编号'],'project_id':r['球员编号'],'original_name':r['球员原文名'],
                'chinese_name':r['球员中文名'],'aliases':r['球员别名'],'status':r['译名状态'],
                'birth_date':r['出生日期'],'team_ids':'',
            } for r in roster}
            for row in csv_rows(self.audit / self.review_file, canonical=False):
                key = 'player', row['球员编号']
                self.intake_reviews[row['赛季'],row['指标代码'],row['球员编号']] = row
                self.names[row['赛季']][key] = dict(self.roster[row['球员编号']], team_ids=row['球队编号'])
            # Prior ranges help identify an outside name. Their values never enter the query index.
            if not self.broad_file:
                outside = self.audit / '名单外球员.csv'
                if outside.is_file():
                    for record in csv_rows(outside,canonical=False):
                        self.names[record['赛季']].setdefault(
                            ('player',record['entity_id']),dict(record,status='已确认')
                        )
                return
            filename = self.attachments['球员统计榜.csv']
            with ZipFile(self.audit / self.broad_file) as archive, io.TextIOWrapper(
                archive.open(filename),encoding='utf-8-sig',newline=''
            ) as stream:
                for row in csv_reader(stream, filename):
                    identity = row['name_project_id']
                    if identity in self.roster or row['entity_id'] in source_to_project:
                        continue
                    self.names[row['season']].setdefault(('player',identity),{
                        'subject':'player','entity_id':identity,'project_id':identity,'original_name':row['entity'],
                        'chinese_name':row['player_name_zh'],'aliases':row['player_aliases'],
                        'status':row['name_status'],'birth_date':row.get('birth_date',''),
                        'team_ids':row.get('name_team_ids') or row['team_ids'],
                    })

    def answer(self, question, allow_review=False):
        season = get_season(question)
        if self.league_code=='ESP' and season is None and re.search(r'(?<!\d)1929(?!\d)',question) and not SEASON.search(question):
            season = '1928/1929'
        if not season:
            return {'status':'needs_clarification','message':f'请提供{self.league_name}赛季，例如 2018/19。','rows':[]}
        base = {'league':self.league_code,'season':season}
        state = self.seasons.get(season)
        if state is None or state in ('未举办','已有赛季边界','战时非正式赛事'):
            return {**base,'status':'not_held' if state=='未举办' else 'out_of_coverage',
                    'message':f'{self.league_name}当季未举办。' if state=='未举办' else '历史批次范围内暂无该正式赛季榜单。','rows':[]}
        if re.search(r'第\s*[0-9一二三四五六七八九十]+\s*轮|截至|主客场|历史累计|每\s*90\s*分钟',question):
            return {**base,'status':'unsupported_scope','rows':[]}
        records = self.names[season].values()
        teams = mentioned_entities(question,records,'team')
        players = mentioned_entities(question,records,'player')
        if not players and re.search(r'[A-Za-z]',question):
            def strip_accents(value):
                return ''.join(c for c in unicodedata.normalize('NFKD',value) if not unicodedata.combining(c))
            aliases = [dict(r,original_name=strip_accents(r['original_name']),aliases=strip_accents(r['aliases'])) for r in records]
            players = mentioned_entities(strip_accents(question),aliases,'player')
            teams = teams or mentioned_entities(strip_accents(question),aliases,'team')
        if self.league_code == 'FRA' and players:
            teams = mentioned_entities(question, records, 'team', exclude=players)
        if not players and self.roster:
            absent = mentioned_entities(question,self.roster.values(),'player')
            if absent and choose_metric(question,bool(teams),True) in PLAYER_STATS.values():
                return {**base,'status':'entity_missing','message':f'该球员在此赛季没有已确认的{self.league_name}出场。','rows':[]}
        metric_question = question
        standing_field = None
        if re.search(r"失球|丢球|被进球|(?:丢|被进|被打进|被攻入)(?:了)?(?:多少|几|[0-9]+)(?:粒|个)?球",question):
            standing_field = 'goals_against'
        elif '净胜球' in question:
            standing_field = 'goal_difference'
        if re.search(r"(?:进|打进|攻进|攻入|打入)(?:了)?(?:多少|几|[0-9]+)(?:粒|个)?球",question) or (
            (players or teams) and re.search(r"(?:多少|几)(?:粒|个)?球",question)
        ):
            metric_question += "进球"
        metric = choose_metric(metric_question,bool(teams),bool(players))
        if standing_field:
            if not teams or players:
                return {**base,'status':'needs_clarification','message':f'请指定要查询进失球数据的{self.league_name}球队。','rows':[]}
            metric = 'standings'
            base['requested_field'] = standing_field
        if not metric and re.search(r'(?:进球|破门)最多(?:的是)?(?:哪位|谁)',question):
            metric = 'player_goals'
        if not metric and '扑救' in question:
            metric = 'team_saves' if '球队' in question else 'player_saves'
        if not metric and not players and re.search(r'积分榜|排名榜|冠军|排名',question):
            metric = 'standings'
        if not metric:
            return {**base,'status':'needs_clarification','rows':[]}
        base['metric'] = metric
        is_player = metric.startswith('player_')
        rows = self.selected_rows(base,metric,question)
        if metric=='standings' and '冠军' in question and self.seasons[season]=='冠军未授予':
            return {**base,'status':'title_unassigned','rows':[]}
        targets = players if is_player else teams
        if is_player and teams and players:
            team_ids = {r['entity_id'] for r in teams}
            targets = [p for p in players if set(p['team_ids'].split(';')) & team_ids]
            if not targets:
                return {**base,'status':'entity_missing','message':'从已取得的记录无法确认该球员当季效力于这支球队。','rows':[]}
        if is_player and len(targets)>1:
            available = {row['entity_id'] for row in rows}
            grouped = defaultdict(list)
            for target in targets:
                grouped[target['project_id']].append(target)
            targets = [candidate for group in grouped.values()
                       for candidate in ([p for p in group if p['entity_id'] in available] or group[:1])]
        if len(targets)>1:
            return {**base,'status':'ambiguous_entity','candidates':targets,'rows':[]}
        coverage = self.coverage[season,metric]
        base.update(quality=coverage['status'],scope=coverage['reason'],
                    match_count=coverage['matched_games'],expected_matches=coverage['expected_games'])
        rank_query = re.search(r'前\s*(\d+|[一二两三四五六七八九十])',question)
        wants_rank = not targets or bool(re.search(r'榜|排第|第几|名次|排名|排行|最多|最高',question))
        n = rank_query[1] if rank_query else '1'
        count = int(n) if n.isdecimal() else ZH_NUMBERS[n]
        if self.intake_scope and metric!='standings':
            return self.answer_intake(base,question,metric,targets,teams,rows,wants_rank,count)
        approved = coverage['status']=='已通过'
        ranked_prefix = int(coverage.get('verified_through_rank') or 0)
        if metric == 'player_goals' and not approved and not targets and 0 < count <= ranked_prefix:
            approved = True
            base.update(quality='已通过', leaderboard_quality=coverage['status'],
                        scope=f'已核实整季射手榜前 {ranked_prefix} 名及并列球员。')
        if not approved and not targets:
            return {**base,'status':'unverified','rows':[]}
        if targets:
            column = 'team_id' if metric=='standings' else 'entity_id'
            rows = [r for r in rows if r[column]==targets[0]['entity_id']]
            base['resolved_entity_id'] = targets[0]['entity_id']
            if standing_field and rows:
                base['requested_value'] = rows[0][standing_field]
            if is_player:
                base['resolved_project_entity_id'] = targets[0]['project_id']
                if teams and rows and re.search(r"(?<!认)为(?!什)|代表|效力|期间",question) and (
                    len(set(targets[0]['team_ids'].split(';'))) != 1
                    or rows[0].get('team_ids') not in {team['entity_id'] for team in teams}
                ):
                    return {**base,'status':'unsupported_scope',
                            'message':f'该球员的数据按{self.league_name}赛季汇总。球队分项需要核对逐场记录。','rows':[]}
                if rows and not approved and wants_rank and (
                    metric != 'player_goals' or not rows[0].get('rank')
                ):
                    return {**base,'status':'unverified','rows':[]}
                if rows and rows[0]['status']=='已通过' and not approved:
                    approved = True
                    base.update(quality='已通过',scope=rows[0]['scope'],match_count=rows[0]['match_count'],
                                leaderboard_quality=coverage['status'])
                if metric=='player_goals' and rows and not approved and (
                    not rows[0]['value'] or rows[0].get('method','').startswith('头部射手专项待核')
                ):
                    return {**base,'status':'unverified','scope':rows[0]['scope'],'rows':[]}
            elif wants_rank and not approved:
                return {**base,'status':'unverified','rows':[]}
        else:
            if not rank_query and re.search(r'多少|几次|几球',question) and not re.search(r'最多|最高|榜',question):
                return {**base,'status':'needs_clarification','rows':[]}
            rank = 'position' if metric=='standings' else 'rank'
            rows = [r for r in rows if r.get(rank) and int(r[rank])<=count]
            rows.sort(key=lambda row: int(row[rank]))
        return {**base,'status':('ok' if approved else 'review_only') if rows else 'entity_missing','rows':rows}

    def selected_rows(self, base, metric, question):
        return self.boards[base['season'],metric]

    def answer_intake(self, base, question, metric, targets, teams, rows, wants_rank, count):
        season = base['season']
        if targets:
            target = targets[0]
            identity = target['entity_id']
            base['resolved_entity_id'] = identity
            if metric.startswith('player_'):
                base['resolved_project_entity_id'] = target['project_id']
                if identity not in self.roster:
                    return {**base,'status':'out_of_player_scope','scope':f'本批{self.league_name}优先收录名单','rows':[]}
                if teams and len(target['team_ids'].split(';'))>1 and not re.search(r'整季|合计|一共|总计',question):
                    return {**base,'status':'unsupported_scope','scope':f'只提供球员{self.league_name}整季合计。','rows':[]}
                review = self.intake_reviews[season,metric,identity]
                if self.league_code in ('ITA', 'GER', 'FRA') and review['核验状态']=='不适用':
                    return {**base,'status':'not_applicable','rows':[]}
                base.update(quality=review['核验状态'],expected_matches=review['出场数'],
                            match_count=review['逐场核实出场'])
            selected = [r for r in rows if r['entity_id']==identity]
            if not selected or (wants_rank and not selected[0].get('rank')):
                return {**base,'status':'unverified','scope':'该赛季所问数值或联赛名次尚未通过核验。','rows':[]}
            if self.league_code in ('GER', 'FRA') and metric.startswith('team_'):
                base['expected_matches'] = selected[0]['match_count']
            return {**base,'status':'ok','quality':'已通过','scope':selected[0]['scope'],
                    'match_count':selected[0]['match_count'],'rows':selected}
        if re.search(r'多少|几次|几球',question) and not re.search(r'最多|最高|榜|前',question):
            return {**base,'status':'needs_clarification','rows':[]}
        through = int(self.intake_scope[season,metric]['可答全联赛连续名次截止'])
        if base.get('stage') and metric.startswith('team_'):
            through = max((int(row['rank']) for row in rows), default=0)
        if not 0<count<=through:
            return {**base,'status':'unverified','quality':'范围待核',
                    'scope':'正式表尚未覆盖该全联赛名次范围及并列边界。','rows':[]}
        ranked = sorted((r for r in rows if r.get('rank') and int(r['rank'])<=count),
                        key=lambda r:int(r['rank']))
        return {**base,'status':'ok','quality':'已通过','scope':'已核实的全联赛名次及并列球员。','rows':ranked}


class ItalianLeague(SpanishLeague):
    league_code = 'ITA'
    league_name = '意甲'
    delivery_root = SERIE_A
    attachments = ITALIAN_ATTACHMENTS
    scope_file = ITALIAN_SCOPE
    roster_file = ITALIAN_ROSTER
    review_file = ITALIAN_REVIEW
    broad_file = None

    def selected_rows(self, base, metric, question):
        rows = super().selected_rows(base,metric,question)
        if base['season']!='1945/1946' or metric not in ('standings','team_goals'):
            return rows
        stage = '北区' if re.search(r'北区|北部',question) else '中南区' if re.search(r'南区|南部',question) else '全国决赛阶段'
        base['stage'] = stage
        return [row for row in rows if row.get('stage')==stage]


class GermanLeague(SpanishLeague):
    league_code = 'GER'
    league_name = '德甲'
    delivery_root = BUNDESLIGA
    attachments = GERMAN_ATTACHMENTS
    scope_file = GERMAN_SCOPE
    roster_file = GERMAN_ROSTER
    review_file = GERMAN_REVIEW
    broad_file = None


class FrenchLeague(SpanishLeague):
    league_code = 'FRA'
    league_name = '法甲'
    delivery_root = LIGUE_1
    attachments = FRENCH_ATTACHMENTS
    scope_file = FRENCH_SCOPE
    roster_file = FRENCH_ROSTER
    review_file = FRENCH_REVIEW
    broad_file = None

    def answer(self, question, allow_review=False):
        season = get_season(question)
        if season in self.seasons and re.search(r'金靴|官方最佳射手|最佳射手奖', question):
            path = self.audit / '官方最佳射手.csv'
            awards = [dict(r, award='官方最佳射手') for r in csv_rows(path, canonical=False)
                      if r['赛季'] == season] if path.is_file() else []
            for row in awards:
                spoken = mentioned_entities(row['官方列出的球员'], self.roster.values(), 'player')
                if spoken:
                    row['已确认中文名'] = [p['chinese_name'] for p in spoken]
            return {'league':'FRA','season':season,'metric':'official_top_scorer_award',
                    'status':'ok' if awards else 'unverified','rows':awards}
        if season == '1932/1933' and re.search(r'积分榜|排名|积分', question):
            groups = re.search(r'[ABab]\s*组|[甲乙]组|冠军决赛', question)
            teams = mentioned_entities(question, self.names['1932/1933'].values(), 'team')
            if not groups and not teams:
                return {'league':'FRA','season':'1932/1933','status':'needs_clarification',
                        'message':'首届法甲分 A 组和 B 组，请指定小组。','rows':[]}
        return super().answer(question, allow_review)

    def selected_rows(self, base, metric, question):
        rows = super().selected_rows(base, metric, question)
        if base['season'] != '1932/1933' or metric not in ('standings','team_goals'):
            return rows
        if metric == 'standings' and re.search(r'冠军|冠军决赛', question):
            stage = '冠军决赛'
        elif re.search(r'[Aa]\s*组|甲组', question):
            stage = 'A组'
        elif re.search(r'[Bb]\s*组|乙组', question):
            stage = 'B组'
        elif metric == 'standings':
            return [row for row in rows if row['stage'] in ('A组','B组')]
        else:
            stage = '联赛全程'
        base['stage'] = stage
        return [row for row in rows if row['stage'] == stage]


NUMBER={'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'十':10}
METRIC_WORDS={
 'p_goal':('射手榜','进球榜','进球','射手','几球'), 'p_save':('扑救榜','扑救'), 'p_assist':('助攻榜','助攻'),
 'p_target':('射正榜','射正'), 'p_key':('关键传球榜','关键传球'),
 't_poss':('控球率','控球'), 't_int':('成功拦截','拦截'), 't_clear':('成功解围','解围'),
}
STAGE_WORDS={
 '决赛组':('决赛组','最终小组'),'第一阶段小组赛':('第一阶段','首轮小组'),'第二阶段小组赛':('第二阶段','复赛小组'),
 '四分之一决赛':('四分之一决赛','1/4决赛','八强'), '半决赛':('半决赛','四强'),
 '季军赛':('季军赛','三四名','第三名争夺'),'十六强':('十六强','16强','八分之一决赛','1/8决赛'),
 '决赛':('决赛',),'小组赛':('小组','组积分','初赛'),
}
def reduce_row(r,fields):
    return {k:r[k] for k in fields if r.get(k) not in ('',None)}

class Cup:
    def __init__(self,delivery=WORLD_CUP/'当前交付',audit=WORLD_CUP/'审核资料'):
        from 世界杯.core import METRICS, YEARS, norm

        self.metrics = METRICS
        self.years = YEARS
        self.normalize = norm
        self.ranks=csv_rows(delivery/'世界杯球队积分与名次.csv')
        self.t=csv_rows(delivery/'世界杯球队统计榜.csv')
        self.p=csv_rows(delivery/'世界杯球员统计榜.csv')
        self.m=csv_rows(audit/'逐场赛果与对照.csv')
        self.c=csv_rows(audit/'技术统计覆盖.csv')
        self.a=csv_rows(audit/'FIFA奖项与早期射手资料.csv')
        self.teams=self.index(self.ranks,'球队')
        self.players=self.index(self.p+self.a,'球员')

    def index(self, rows, subject):
        people=defaultdict(set)
        for r in rows:
            if not r.get(f'{subject}编号'): continue
            for term in [r[f'{subject}中文名'],r[f'{subject}原文名'],*r[f'{subject}别名'].split('；')]:
                term=self.normalize(term)
                if len(term)>=2: people[term].add((r['届次'],r[f'{subject}编号'],r['球队编号']))
        return people

    def mentions(self, index, text):
        question=self.normalize(text)
        hits=[]
        for alias,ids in index.items():
            if alias in question:
                for match in re.finditer(re.escape(alias),question):
                    hits.append((match.start(),match.end(),alias,ids))
        # A full name takes precedence over a surname contained in the same phrase.
        return [(a,b,ids) for a,b,s,ids in hits
                if not any(a<d and c<b and b-a<d-c for c,d,_,_ in hits)]

    def resolve(self, index, text, year):
        return {i for _,_,ids in self.mentions(index,text)
                for edition,i,_ in ids if year is None or edition==year}

    def has_unrecognized_subject(self, text, year, mentions):
        normalized=self.normalize(text)
        positions={i for a,b,_ in mentions for i in range(a,b)}
        rest=''.join(c for i,c in enumerate(normalized) if i not in positions)
        terms=(*[word for words in METRIC_WORDS.values() for word in words],
               'fifa','年世界杯','届世界杯','世界杯'+year,'世界杯','决赛圈','男子','年','届',
               '球员','球队','国家队','排名','排行','榜单','排名榜','名次','得了','进了','拿了','数据','次数','场次',
               '多少','几次','几球','有多少','是谁','哪位','谁','最多','最高','榜首','情况',
               '请问','查询','是多少','统计','第几名','第几','进了','进','球','队','名','吗','是','了','榜','和')
        for term in sorted(set(terms),key=len,reverse=True):
            rest=rest.replace(term,'')
        return bool(re.sub(r'(?:前|第)?(?:[0-9]+|[一二两三四五六七八九十]+)','',rest))

    def candidates(self, ids, edition=None):
        options={}
        for r in self.p+self.a:
            if r['球员编号'] not in ids or (edition and r['届次']!=edition):
                continue
            info=options.setdefault(r['球员编号'], reduce_row(r,(
                '球员编号','球员中文名','球员出生日期','国际足联档案出生日期','球队编号','球队中文名')))
            editions=info.setdefault('已收录届次',set())
            editions.add(r['届次'])
        for info in options.values():
            info['已收录届次']=sorted(info['已收录届次'])
        return [options[pid] for pid in sorted(options)]

    def answer(self,text):
        editions=list(dict.fromkeys(re.findall(r'(?<!\d)(19\d{2}|20\d{2})(?!\d)',text)))
        if len(editions)>1:
            return {'状态':'请一次指定一届世界杯','候选届次':editions}
        if not editions:
            possible=self.resolve(self.players,text,None)
            team_context=self.resolve(self.teams,text,None)
            if team_context:
                allowed={i for aliases in self.players.values() for yr,i,t in aliases if t in team_context}
                possible &= allowed
            if len(possible)>1:
                return {'状态':'存在同名候选','候选':self.candidates(possible)}
            return {'状态':'请提供世界杯届次'}
        y=editions[0]
        if int(y) in (1942,1946): return {'届次':y,'状态':'未举办'}
        if int(y) in (2022,2026): return {'届次':y,'状态':'已有届次，当前本地历史批次无该届副本'}
        if int(y) not in self.years: return {'届次':y,'状态':'本批范围外'}
        team_mentions=self.mentions(self.teams,text)
        t_ids={i for _,_,records in team_mentions for edition,i,_ in records if edition==y}
        unavailable_teams={i for _,_,records in team_mentions if not any(edition==y for edition,_,_ in records)
                           for _,i,_ in records}
        if unavailable_teams:
            teams={r['球队编号']:r['球队中文名'] for r in self.ranks}
            return {'届次':y,'状态':'所给球队未参加该届决赛圈',
                    '球队':[teams[i] for i in sorted(unavailable_teams)],'记录':[]}
        player_mentions=self.mentions(self.players,text)
        aliases={i for _,_,records in player_mentions for edition,i,_ in records if edition==y}
        candidates_any_year={i for _,_,records in player_mentions for _,i,_ in records}
        if len(aliases)>1:
            exact_mentions={next(iter(ids)) for _,_,records in player_mentions
                            if len(ids:={i for edition,i,_ in records if edition==y})==1}
            if len(exact_mentions)>1:
                return {'届次':y,'状态':'请一次查询一名球员','候选':self.candidates(exact_mentions,y),'记录':[]}
        history_rank=[r for r in self.ranks if r['届次']==y]
        stage_text=text.replace('决赛圈','')
        match_stage=next((s for s,words in STAGE_WORDS.items() if any(w in stage_text for w in words)),None)
        # Prefer a longer metric phrase when the question contains more than one keyword.
        matching=[(len(word),code) for code,words in METRIC_WORDS.items() for word in words if word in text]
        k=max(matching,default=(0,None))[1]
        if '金靴' in text:
            wanted='金靴奖' if int(y)>=1982 else '历届最佳射手'
            rows=[r for r in self.a if r['届次']==y and r['奖项']==wanted]
            if candidates_any_year and not aliases:
                return {'届次':y,'状态':'该球员无已收录记录','候选':self.candidates(candidates_any_year),'记录':[]}
            if len(aliases)>1:
                return {'届次':y,'状态':'存在同名候选','候选':self.candidates(aliases,y),'记录':[]}
            published=bool(rows)
            if aliases:
                rows=[r for r in rows if r['球员编号'] in aliases]
            if t_ids:
                rows=[r for r in rows if r['球队编号'] in t_ids]
            return {'届次':y,'状态':'有记录' if rows else '所给实体未获该奖项' if published else '未取得','榜单':wanted,
                    '记录':[reduce_row(r,('球员编号','球员中文名','球队中文名','记录性质','数据来源','核验状态')) for r in rows]}
        if not k and any(n in text for n in ('冠军','亚军','季军','夺冠')) and not any(n in text for n in ('比分','点球','加时','季军赛')):
            role=next((a for a in ('亚军','季军') if a in text),'冠军')
            if candidates_any_year:
                return {'届次':y,'状态':'请明确查询球队名次或球员荣誉','记录':[]}
            published=any(r.get('赛事结果')==role for r in history_rank)
            rows=[r for r in history_rank if r.get('赛事结果')==role and (not t_ids or r['球队编号'] in t_ids)]
            return {'届次':y,'状态':'已通过' if rows else '所给球队未获该名次' if published else '未取得',
                '记录':[reduce_row(r,
                ('球队编号','球队中文名','赛事结果','最终名次','阶段','名次依据','数据来源')) for r in rows]}
        normalized=self.normalize(text)
        against_opponent=any(normalized[:a].endswith('对') for a,_,_ in team_mentions)
        if k and (match_stage or against_opponent or any(v in text for v in (
                '点球大战','加时','对阵','迎战','逐场','每场','场均','单场','淘汰赛','附加赛','预选赛'))):
            return {'届次':y,'状态':'该查询入口只提供整届统计','记录':[]}
        if any(v in text for v in ('比分','点球大战','加时','重赛','加赛','对阵')) or (len(t_ids)>1 and match_stage):
            candidates=[r for r in self.m if r['届次']==y]
            if match_stage:
                possible={match_stage,'第一阶段小组赛'} if match_stage=='小组赛' else {match_stage}
                candidates=[r for r in candidates if r['阶段'] in possible]
            tids={t.split(':')[-1] for t in t_ids}
            candidates=[r for r in candidates if tids <= {r['球队甲编号'],r['球队乙编号']}]
            if '加时' in text: candidates=[r for r in candidates if r['是否加时']=='1']
            if '点球大战' in text: candidates=[r for r in candidates if r['点球甲']]
            if '重赛' in text: candidates=[r for r in candidates if r['是否重赛']=='1']
            if '加赛' in text: candidates=[r for r in candidates if r['小组加赛']=='1']
            return {'届次':y,'状态':'已通过' if candidates else '未找到比赛','记录':candidates}
        if not k and any(v in text for v in ('积分','小组','决赛组')):
            segment=re.search(r'([A-Ha-h1-6一二三四五六])\s*组',text)
            g=segment[1].upper() if segment else None
            if g in NUMBER: g=str(NUMBER[g])
            groups=[r for r in history_rank if r['表类型']=='小组积分']
            if not groups:
                return {'届次':y,'状态':'不适用','原因':'该届为纯淘汰赛'}
            if match_stage in ('决赛组','第一阶段小组赛','第二阶段小组赛'):
                groups=[r for r in groups if r['阶段']==match_stage]
            elif g:
                first=[r for r in groups if r['阶段'] in ('小组赛','第一阶段小组赛')]
                if any(r['小组']==g for r in first): groups=first
            if g: groups=[r for r in groups if r['小组']==g]
            if t_ids: groups=[r for r in groups if r['球队编号'] in t_ids]
            groups.sort(key=lambda r:(r['阶段'],r['小组'],int(r['组内名次'])))
            return {'届次':y,'状态':'已通过' if groups else '未找到小组',
                '记录':[reduce_row(r,('球队编号','球队中文名','阶段','小组','积分','场次','组内名次','晋级','进球','失球')) for r in groups]}
        if not k and any(w in text for w in ('最终名次','止步','排名第几','第几名')):
            rows=[r for r in history_rank if r['表类型']=='赛事最终名次' and (not t_ids or r['球队编号'] in t_ids)]
            return {'届次':y,'状态':'有记录' if rows else '未取得',
                '记录':[reduce_row(r,('球队编号','球队中文名','最终名次','止步阶段','核验状态','名次依据')) for r in rows]}
        if k and not candidates_any_year and self.has_unrecognized_subject(text,y,team_mentions):
            return {'届次':y,'状态':'请明确球队、球员或榜单','记录':[]}
        if k in ('p_goal','p_save') and ('球队' in text or t_ids and not candidates_any_year and '球员' not in text and '射手' not in text):
            k={'p_goal':'t_goal','p_save':'t_save'}[k]
        if not k: return {'届次':y,'状态':'请补充榜单、比赛或指标'}
        is_player=k.startswith('p_')
        if is_player and candidates_any_year and not aliases:
            return {'届次':y,'状态':'该球员无已收录记录','候选':self.candidates(candidates_any_year),'记录':[]}
        if is_player and aliases and t_ids:
            allowed={i for values in self.players.values() for yr,i,t in values if yr==y and t in t_ids}
            aliases &= allowed
            if not aliases:
                return {'届次':y,'状态':'球员与所给球队不匹配'}
        coverage=next(r for r in self.c if r['届次']==y and r['统计指标代码']==k)
        rows=[r for r in (self.p if is_player else self.t) if r['届次']==y and r['统计指标代码']==k]
        if is_player and len(aliases)>1:
            return {'届次':y,'状态':'存在同名候选','候选':self.candidates(aliases,y)}
        if is_player and aliases: rows=[r for r in rows if r['球员编号'] in aliases]
        if t_ids: rows=[r for r in rows if r['球队编号'] in t_ids]
        top=re.search(r'前\s*(\d+|[一二两三四五六七八九十])',text) or re.search(r'第\s*(\d+|[一二两三四五六七八九十])',text)
        first=any(word in text for word in ('最多','最高','榜首'))
        rank_request=top or first or any(term in text for term in ('第几','名次','排名','排行','榜'))
        coverage_fields=reduce_row(coverage,('取数场次','全届场次','收录范围'))
        if rank_request and coverage['核验状态']!='已通过':
            return {'届次':y,'状态':coverage['核验状态'],'原因':coverage['收录范围'],**coverage_fields,'记录':[]}
        if top:
            n=int(top[1]) if top[1].isdigit() else NUMBER[top[1]]
            rows=[r for r in rows if r['名次'] and (int(r['名次'])==n if top[0].startswith('第') else int(r['名次'])<=n)]
        elif first:
            rows=[r for r in rows if r['名次']=='1']
        elif is_player and not aliases and any(term in text for term in ('多少','几球','几次','第几')):
            return {'届次':y,'状态':'请明确球员姓名','记录':[]}
        rows.sort(key=lambda r:(-Decimal(r['统计值']),r.get('球员编号',r['球队编号'])))
        return {'届次':y,'状态':coverage['核验状态'] if rows or not aliases else '该球员无已收录记录',
                '榜单':self.metrics[k][0],'范围':coverage['收录范围'],**coverage_fields,
                '记录':[reduce_row(r,('球员编号','球员中文名','球队编号','球队中文名','统计值','单位','名次','核验状态','收录范围','数据来源')) for r in rows]}

def basketball_question(text):
    def season(m):
        a,b=map(int,m.groups())
        if (a+1)%100!=b:return m[0]
        return str((1900 if a>=46 else 2000)+a)+'-'+m[2]+'赛季'
    text=re.sub(r'(?<!\d)(\d{2})[/–-](\d{2})赛季',season,text)
    return text.replace('最新赛季','2026-27赛季').replace('本赛季','2026-27赛季')

def board_limit(text):
    match=re.search(r'前\s*(\d+|[一二三四五六七八九十]+)',text)
    if not match:return 10
    number=match[1]
    if number.isdigit():return int(number)
    a,t,b=number.partition('十')
    digit='零一二三四五六七八九'.find
    return (digit(a or '一')*10+digit(b)) if t else digit(a)

def basketball_name(value):
    normalized = unicodedata.normalize('NFKD', value.lower())
    return re.sub(r'[^a-z0-9一-鿿]', '', normalized)


def platform_board(text,delivery,league):
    import csv
    path=delivery.parent/'审核资料/平台指标.csv'
    if not path.exists() or re.search('总得分|累计|生涯|得分王|单场最高|冠军',text):return
    year=re.search(r'((?:19|20)\d\d)(?:[-—–/](\d{2,4}))?',text)
    if not year:return
    y=int(year[1])
    if year[2] and (y+1)%100!=int(year[2])%100:return {'状态':'赛季格式异常','记录':[]}
    stage=next((v for v in ['总决赛','季后赛','附加赛','杯赛决赛'] if v in text),'常规赛')
    board=bool(re.search(r'榜|排名|前\s*[0-9一二三四五六七八九十]',text))
    with path.open(encoding='utf-8-sig') as f:specs=list(csv.DictReader(f))
    metric=next((h for h in sorted({m['指标'] for m in specs},key=len,reverse=True) if h in text),None)
    if not metric:return
    kinds=[m['榜单'] for m in specs if m['指标']==metric]
    kind='球队' if '球队' in text else '球员' if '球员榜' in text or len(kinds)>1 else kinds[0]
    m=next((m for m in specs if m['指标']==metric and m['榜单']==kind),None)
    if not m:return {'状态':'该榜无此指标','记录':[]} if board else None
    if not board and m['代码'] not in 'pm at aper trbr orbr drbr efg ts usg ort drt toper tech ctech fbp fast offturn dd td mppg ftapg'.split():return
    season=f'{y}-{y+1}赛季'
    prefix=f'{league},{season},{stage},'
    rows=[]
    question = text.lower()
    with (delivery/(league+kind+'统计榜.csv')).open(encoding='utf-8-sig',newline='') as f:
        fields=next(csv.reader(f))
        for r in csv.DictReader((line for line in f if line.startswith(prefix)),fieldnames=fields):
            raw=r[m['原始字段']]
            if not raw:continue
            title=r[kind+'中文名']
            match=board or any(x and x.lower() in question for x in [title,r[kind+'原文名'],*r.get('球员别名','').split('|')])
            rows.append((float(raw),match,{'名称':title,'编号':r[kind+'编号'],'球队':r['球队中文名'],'数值':r[m['展示字段']],m['代码']:float(raw),'截止':r['数据截止日期']}))
    rows.sort(key=lambda x:x[0],reverse=m['排序']=='降序')
    records=[];prev=None
    if board:
        rows=rows[:board_limit(text)]
    for i,(value,match,r) in enumerate(rows,1):
        if value!=prev:rank=i
        prev=value
        if match:records.append(dict(r,名次=rank))
    return {'联赛':league,'赛季':season,'阶段':stage,'榜单':kind,'指标':metric,'单位':m['单位'],'说明':'按原值排名，不设出场门槛，缺项不补零。篮板率含估算。','状态':'有值' if records else '未取得或待核验','记录':records}

def nba_answer(text,delivery):
    text=basketball_question(text)
    response=platform_board(text,delivery,'NBA')
    if response is not None:return response
    board='得分榜' in text and '总得分' not in text
    if board and '场均' not in text:text=text.replace('得分榜','场均得分榜')
    if '榜' in text and '前' not in text:text+='前十'
    import csv
    audit=delivery.parent/'审核资料'
    def load(path):
        with path.open(encoding='utf-8-sig',newline='') as f:
            yield from csv.DictReader(f)
    year=re.search(r'((?:19|20)\d\d)(?:[-—–/](\d{2,4}))?',text)
    y=int(year[1])+int(bool(year[2]) or '赛季' in text) if year else None
    stage=next((s for s in ['总决赛','季后赛','附加赛','杯赛决赛'] if s in text),'常规赛')
    scope={'阶段':stage,'赛季':f'{y-1}-{y%100:02}' if y else '历季已核范围'}
    if y==2027 or not y:scope['资料截至']='2026-12-20 美东'
    def result(data):
        return {**scope,'状态':'已核范围' if data else '未取得或待核验','记录':data}
    q=basketball_name(text)
    def match(r):
        names = [r['zh'], r['en'], *r['aliases'].split('|')]
        return any(name and name in q for name in map(basketball_name, filter(None, names)))
    ids={r['uid']:r for r in load(audit/'全部球员名单.csv') if match(r)}
    if '得分王' in text:
        ls=[r for r in load(audit/'NBA历史得分王.csv') if r['核验状态']=='已通过' and (not y or r['赛季']==scope['赛季']) and (not ids or r['编号'] in ids)]
        if stage!='常规赛' or not ids and not year and '历届' not in text:return result([])
        return result([len(ls)] if ls and ('几次' in text or '多少次' in text) else ls)
    if '冠军' in text and y:
        return result([r['球队中文名'] for r in load(delivery/'NBA球队排名榜.csv') if r['赛季'][:4]==scope['赛季'][:4] and r['赛季结果']=='冠军'])
    terms={'场均得分':'ptspg','单场最高':'high','三分命中率':'thpct','三分':'th','罚球命中率':'ftpct','罚球':'ft','投篮命中率':'fgpct','投篮':'fg','篮板':'trb','助攻':'ast','盖帽':'blk','抢断':'stl','失误':'tov','出场':'g','赢':'w','胜场':'w','负场':'l','失分':'lost','得分':'pts','多少分':'pts'}
    for r in load(audit/'指标映射.csv'):terms[r['中文']]=r['代码']
    terms.update({'两分命中率':'twpct','进攻篮板':'orb','防守篮板':'drb','场均进攻篮板':'orbpg','场均防守篮板':'drbpg','场均篮板':'trbpg','场均三分命中数':'thpg','场均罚球命中数':'ftpg','正负值':'pm'})
    m=next((terms[k] for k in sorted(terms,key=len,reverse=True) if k in text),None)
    if not m or len(ids)>1:return result([])
    top=re.search(r'前\s*(\d+|十)',text)
    data=[]
    for r in load(audit/'查询索引.csv'):
        if y and int(r['y'])!=y or stage!=r['s'] or not r.get(m):continue
        if ids:
            if r['uid'] not in ids:continue
        elif top and y:
            if r['kind']!='球员':continue
        elif not y or r['kind']!='球队' or not (r['zh'] in text or r['zh'][-2:] in text or r['en'].lower() in text.lower()):continue
        data.append({'名称':r['zh'],'编号':r['uid'],'结束年':int(r['y']),m:float(r[m])})
    if top and not ids:
        n=10 if top[1]=='十' else int(top[1])
        scope['排序']='已核值降序，未应用官方出场门槛'
        data=sorted(data,key=lambda x:-x[m])[:n]
    if not y and ids and data and m in ('pts','th','fg','ft','trb','ast','stl','blk','g'):
        scope['已核赛季数']=len(data)
        return result([sum(r[m] for r in data)])
    return result(data)


def cba_answer(text,delivery):
    text=basketball_question(text)
    response=platform_board(text,delivery,'CBA')
    if response is not None:return response
    if '得分榜' in text and '总得分' not in text and '场均' not in text:text+='场均'
    import csv
    audit=delivery.parent/'审核资料'
    def load(name):
        with (audit/(name+'.csv')).open(encoding='utf-8-sig') as f:
            yield from csv.DictReader(f)
    for term,meaning in [('regular season','常规赛'),('finals','总决赛'),('playoffs?','季后赛'),('career','生涯'),('all.time','历史'),('three.pointers? made|3pm','三分命中'),('rebounds?|rpg','篮板'),('assists?|apg','助攻'),('per game|ppg|rpg|apg','场均'),('wins?','胜场'),('championships?','冠军'),('top 10','前十'),('single.game high','单场最高')]:
        if re.search(r'\b(?:'+term+r')\b',text,re.I):text+=' '+meaning
    q=basketball_name(text)
    year=re.search(r'((?:19|20)\d\d)(?:[-—–/](\d{2,4}))?',text)
    y=int(year[1]) if year else None
    season=f'{y}-{(y+1)%100:02}' if y else ''
    stage=next((s for s in ('总决赛','季后赛','常规赛') if s in text),None)
    stages=[stage] if stage else ['常规赛','季后赛'] if not y and re.search('生涯|一共|累计|历史',text) else ['常规赛']
    def result(data,note='已核小计，缺项不补零，排名仅限已核记录'):
        if not season or season=='2026-27':note+='。2026-27 赛季仅截至 2026-12-21'
        if stage=='总决赛':note+='。总决赛已包含在季后赛内，缺出场分母时不计场均'
        if not data:note+='。无可确认记录，不能据此认定为零'
        return {'联赛':'CBA','截至':'2026-12-21','赛季':season or '1995-96 至 2026-27','阶段':stages,'说明':note,'记录':data}
    def identify(name,fields,key):
        found=[]
        for r in load(name):
            for f in fields:
                for a in r[f].split('|'):
                    w=basketball_name(a)
                    if len(w)>1 and w in q:found.append((len(w)*10+int(f in ('中文名','英文候选')),r[key]))
        return {i for l,i in found if l==max(x[0] for x in found)}
    ids=identify('全部球员名单',['中文名','英文候选','官网别名','新浪名称'],'uid')
    clubs=identify('全部球队及历史名称映射',['官网显示名','简称','历史名称','英文简称候选'],'球队ID')
    if '冠军' in text and clubs and len(clubs)>1:return result([],'请补充球队全名')
    if '冠军' in text:
        with (delivery/'CBA球队排名榜.csv').open(encoding='utf-8-sig') as f:
            wins=[(r['赛季'],r['球队中文名']) for r in csv.DictReader(f) if r['赛季结果']=='冠军' and (not clubs or r['球队编号'] in clubs) and (not season or season[:4]==r['赛季'][:4])]
        return result([len(wins),wins] if wins else [],'按已结束赛季的总决赛冠军统计')
    if '得分王' in text:
        return result([r for r in load('历史得分王核验') if (not season or r['赛季']==season) and r['阶段'] in stages],'场均及总分领先者分别列出，未核实评选门槛的不能认定为得分王')
    if '单场最高' in text and not ids:
        a=[r for r in load('单场得分纪录') if (not season or season==r['赛季']) and r['阶段'] in stages]
        return result(sorted(a,key=lambda r:-int(r['得分']))[:1],'限已核逐场，可能缺场')
    team=bool(clubs and not ids)
    if len(ids)>1 or team and len(clubs)>1:return result([],'同名候选，请补充全名或球队')
    metric=next((m for t,m in [('两分命中率','twpct'),('进攻篮板','orb'),('防守篮板','drb'),('三分命中率','thpct'),('三分出手','tha'),('三分','th'),('罚球命中率','ftpct'),('罚球','ft'),('投篮命中率','fgpct'),('投篮','fg'),('篮板','trb'),('助攻','ast'),('抢断','stl'),('失误','tov'),('盖帽','blk'),('赢','w'),('胜场','w'),('负场','l'),('失分','lost'),('出场','g'),('单场最高','high')] if t in text),'pts')
    ranking=bool(re.search('排名|前十|前10|榜|总决赛|情况',text))
    if not team and not ids and not ranking:return result([],'未匹配球员或球队')
    values=defaultdict(list)
    for r in load('查询核验索引'):
        if r['类别']!=('T' if team else 'P') or r['阶段'] not in stages or season and r['赛季']!=season:continue
        if (clubs if team else ids) and r['编号'] not in (clubs if team else ids):continue
        if r.get(metric) and ('场均' not in text or r.get('g')):values[r['编号']].append(r)
    rows=[]
    for uid,a in values.items():
        x=sum(float(r[metric]) for r in a) if metric.endswith("pct") else sum(int(r[metric]) for r in a)
        if metric.endswith('pct'):
            base=metric[:-3];den=sum(int(r[base+'a']) for r in a)
            if not den:continue
            x=round(sum(int(r[base]) for r in a)*100/den,4)
        elif metric=='high':x=max(int(r[metric]) for r in a)
        elif '场均' in text:
            den=sum(int(r['g'] or 0) for r in a)
            if not den:continue
            x=round(x/den,4)
        rows.append({'名称':a[-1]['名称'],'编号':uid,'指标':('场均' if '场均' in text else '')+metric,'数值':x,'已核赛季':sorted({r['赛季'] for r in a})})
    return result(sorted(rows,key=lambda r:-r['数值'])[:board_limit(text)] if '情况' not in text else sorted(rows,key=lambda r:-r['数值']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--delivery", type=Path)
    parser.add_argument("--audit", type=Path, help="override the World Cup audit directory")
    parser.add_argument("--worldcup", action="store_true", help="use the World Cup index")
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    if not args.worldcup and (re.search(r'CBA|中国男子篮球职业联赛',args.question,re.I) or (not re.search('NBA|世界杯|中超|法甲|英超|西甲|德甲|意甲',args.question,re.I) and re.search('朱芳雨|易建联|郭艾伦|王治郅|马布里|周琦|广东队|辽宁队|Stephon Marbury',args.question,re.I))):
        result=cba_answer(args.question,args.delivery or Path(__file__).resolve().parent/'CBA'/'当前交付')
    elif re.search(r'NBA|姚明|库里|科比|勒布朗|迈克尔·乔丹|约基奇|字母哥|东契奇|金州勇士|洛杉矶湖人',args.question,re.I) and not args.worldcup:
        result=nba_answer(args.question,args.delivery or Path(__file__).resolve().parent/'NBA'/'当前交付')
    elif re.search(r'中超|Chinese Super League|\bCSL\b|山东鲁能|山东泰山|艾克森|埃尔克森', args.question, re.I) and not args.worldcup:
        import historical_csl
        result = historical_csl.answer(args.question,args.delivery or historical_csl.OUT/'当前交付')
    elif args.worldcup or "世界杯" in args.question:
        delivery = args.delivery or WORLD_CUP / "当前交付"
        result = Cup(delivery, args.audit or delivery.parent / "审核资料").answer(args.question)
    elif re.search(r'西甲|La\s*Liga|Primera\s+División',args.question,re.I):
        result = SpanishLeague(args.delivery or LA_LIGA / '当前交付',args.audit).answer(args.question,args.review)
    elif re.search(r'意甲|Serie\s*A',args.question,re.I) and (
            (args.delivery or SERIE_A / '当前交付') / ITALIAN_ATTACHMENTS['球队积分榜.csv']).is_file():
        result = ItalianLeague(args.delivery,args.audit).answer(args.question,args.review)
    elif re.search(r'德甲|Bundesliga',args.question,re.I) and (
            (args.delivery or BUNDESLIGA / '当前交付') / GERMAN_ATTACHMENTS['球队积分榜.csv']).is_file():
        result = GermanLeague(args.delivery,args.audit).answer(args.question,args.review)
    elif re.search(r'法甲|Ligue\s*1|Division\s+nationale',args.question,re.I):
        result = FrenchLeague(args.delivery,args.audit).answer(args.question,args.review)
    else:
        result = ask(args.delivery or current_league_delivery(), args.question, args.review)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
