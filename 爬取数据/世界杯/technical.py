"""World Cup technical statistics with match-level source and identity checks."""
from 世界杯.core import *
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from zipfile import ZipFile

OPEN_MATCH = 'https://github.com/kjytay/FIFA-world-cup-2018/blob/master/Data/World_cup_2018_matches.csv'
STATS_NOTE = 'https://github.com/statsbomb/open-data/tree/master/doc'
ON_TARGET_OUTCOMES = {97, 100, 116}
# The early event files use legal names for these players, while the roster uses mononyms.
HISTORIC_BRAZIL_IDS = {
    39712:'P-38906', 397689:'P-46080', 397683:'P-07056',
    397690:'P-45310', 397703:'P-76740', 397688:'P-82525',
}
WYS_ROSTER_ALIASES = {
    'Mathias Jattah-Njie Jørgensen':'P-61976', 'Raheem Shaquille Sterling':'P-21553',
    'Hattan Bahbir':'P-84563', 'Mohammed Kanno':'P-91268',
}
SAVES = {'Shot Saved','Penalty Saved','Shot Saved to Post'}
TEAM_METRIC = {'Interception':'t_int','Clearance':'t_clear'}
GUARDIAN = 'https://www.theguardian.com/news/datablog/2010/jul/09/world-cup-2010-statistics'
FIT = 'https://img.fifa.com/image/upload/evdvpfdkueqrdlbbrrus.pdf'
THIRD_OBSERVATIONS = '第三方历史统计原值.csv'
THIRD_INVENTORY = '第三方历史统计取数.csv'
THIRD_SNAPSHOTS = '第三方历史统计快照.zip'


def verify_sporting_life(archive, rows, matches):
    """Cross-check adopted Sporting Life observations against the original page data."""
    match_index = {m['比赛编号']: m for m in matches}
    pages = defaultdict(list)
    for row in rows:
        if row['来源上游']=='Sporting Life／Opta':
            page_id = re.search(r'/live/(\d+)/',row['来源'])[1]
            pages[page_id].append(row)
    if not pages:
        return
    with ZipFile(archive) as snapshots:
        for page_id,entries in pages.items():
            page = json.loads(snapshots.read(f'sporting-life/{page_id}.json'))
            match = page['match']
            game = match_index[entries[0]['比赛编号']]
            y = int(game['届次'])
            team_ids = {TEAMBK[team_name(match['team_score_'+s]['team']['name'],y)]:s for s in 'ab'}
            assert match['match_reference']['id']==int(page_id) and match['match_date'][:10]==game['比赛日期']
            assert team_ids.keys()=={game['球队甲编号'],game['球队乙编号']}
            assert all(row['比赛编号']==game['比赛编号'] for row in entries)
            players = {s:{str(p['player']['player_reference']['id']):p['player'] for p in (match.get('lineup_'+s) or [])} for s in 'ab'}
            events = {str(e['match_event_reference']['id']):e for e in page['events']['match_event']}
            for row in entries:
                k,side,ref = row['指标代码'],team_ids[row['球队编号']],row['记录编号']
                value = Decimal(row['统计值'])
                if k=='t_poss':
                    assert value==Decimal(str(match['team_statistics_'+side]['possession'])), row
                elif k=='p_target':
                    assert value==players[side][ref]['shots_ot'], row
                else:
                    e = events[ref]
                    label = e['event']['event_type']['event_type']
                    assert value==1 and e['match_period']['id']<5, row
                    if k in ('p_save','t_save'):
                        assert label=='SHOT_SAVED', row
                    else:
                        assert k=='p_key' and label in ('SHOT_SAVED','SHOT_BLOCKED','SHOT_MISSED','UNKNOWN')
                        assert 'Assisted by' in e['event']['comment'], row


def third_party_totals(rows, matches):
    """Validate source observations against the tournament and aggregate matching scopes."""
    match_index = {m['比赛编号']: m for m in matches}
    by_entity = defaultdict(list)
    seen = set()
    for row in rows:
        y, k = int(row['届次']), row['指标代码']
        ident, tid, mid = (row[c] for c in ('实体编号','球队编号','比赛编号'))
        assert (y, tid) in QUALIFIED and k in METRICS, row
        if k.startswith('p_'):
            assert SQUADS[y, ident]['team_id'] == tid, row
        else:
            assert ident == tid, row
        if mid:
            game = match_index[mid]
            assert int(game['届次']) == y and tid in (game['球队甲编号'], game['球队乙编号']), row
        assert row['来源'].startswith('https://') and row['原始依据'], row
        identity = y, k, ident, mid, row['记录编号']
        assert identity not in seen, row
        seen.add(identity)
        val = Decimal(row['统计值'])
        assert val.is_finite() and val >= 0 and (val <= 100 if k == 't_poss' else val == int(val)), row
        by_entity[y,k,ident].append(row)

    totals = {}
    for key, entries in by_entity.items():
        scope = {r['范围性质'] for r in entries}
        assert len(scope) == 1 and (all(r['比赛编号'] for r in entries) or len(entries) == 1), key
        values = [Decimal(r['统计值']) for r in entries]
        total = sum(values)
        if key[1] == 't_poss':
            assert len({r['比赛编号'] for r in entries}) == len(entries), key
            total = (total / len(values)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        else:
            total = int(total)
        totals[key] = total
    return totals, by_entity

def candidate_index(matches):
    out = defaultdict(list)
    for m in matches:
        out[m['届次'],m['比赛日期'],score_key(m['球队甲'],m['球队乙'])].append(m)
    return out

def match_candidate(idx,y,date,a,b):
    matches=idx.get((y,date,score_key(team_name(a,y),team_name(b,y))),[])
    return matches[0] if len(matches)==1 else None

def statsbomb(matches, differences):
    appearance=defaultdict(set)
    for row in scope('player_appearances'):
        appearance[row['match_id'],row['team_id']].add(row['player_id'])
    roster=defaultdict(list)
    for (y,p),r in SQUADS.items():
        roster[y,r['team_id']].append(p)
    idx=candidate_index(matches)
    cache, source_players, player_links, inventory = {}, {}, [], []
    reviewed_2018 = {
        6139:'Felipe Baloy',5558:'Rafael Márquez',5717:'Diego Laxalt',5713:'Mohamed Kanno',
        5688:'Carlos Bacca',5504:'Éver Banega',5985:'Jesús Corona',6354:'Aleksandr Yerokhin',
        5176:'Muhannad Assiri',
    }
    line_totals=defaultdict(Counter)
    lines=[]
    for y in YEARS:
        for entry in json_read(f'sb-{y}-matches.json',[]):
            mid=entry['match_id']
            events=json_read(f'sb-event-{mid}.json',[])
            h,a=entry['home_team']['home_team_name'],entry['away_team']['away_team_name']
            m=match_candidate(idx,y,entry['match_date'],h,a)
            if not m and y==1970 and mid==3889217:
                m=match_candidate(idx,y,'1970-06-10',h,a)
                if m:
                    differences.append({'届次':y,'比赛编号':m['比赛编号'],'字段':'比赛日期','来源':'StatsBomb',
                        '来源值':entry['match_date'],'采用值':m['比赛日期'],'结论':'采用 FIFA 档案日期，事件按球队及比分对应',
                        '说明':f'{h} – {a}','证据':FIFA_MIRROR+'schedule.csv'})
            if not m or not events:
                inventory.append({'届次':y,'StatsBomb比赛编号':mid,'状态':'比赛待匹配或无事件','说明':f'{h} – {a}'})
                continue
            rows=set()
            sidmap={entry[f'{side}_team'][f'{side}_team_id']:TEAMBK[team_name(name,y)]
                    for side,name in [('home',h),('away',a)]}
            match_players={}
            for e in events:
                if e['type']['name']!='Starting XI': continue
                tid=sidmap[e['team']['id']]
                for l in e['tactics']['lineup']:
                    match_players[tid,l['player']['id']]=l['jersey_number']
            def load_player(e,tid):
                p=e['player']
                skey=y,tid,p['id']
                if skey in cache:
                    return cache[skey]
                name=norm(p['name'])
                participants=appearance.get((m['比赛编号'],tid),set())
                options=roster[y,tid]
                exact=[pid for pid in options if norm(full_name(PLAYERS[pid]))==name]
                shirt=match_players.get((tid,p['id']))
                by_shirt=[pid for pid in options if shirt is not None and y>=1954
                          and str(shirt)==scalar(SQUADS[y,pid]['shirt_number'])]
                token=set(norm(x) for x in p['name'].split() if len(norm(x))>2)
                overlapping=[pid for pid in options if token & set(norm(x) for x in full_name(PLAYERS[pid]).split() if len(norm(x))>2)]
                likely=[pid for pid in overlapping if pid in participants] if participants else overlapping
                confirmed_shirt=[pid for pid in by_shirt if pid in overlapping or pid in participants]
                alias = [pid for pid in options if norm(full_name(PLAYERS[pid]))==norm(reviewed_2018.get(p['id'],''))] if y==2018 else []
                if y==2018 and p['id'] in reviewed_2018 and not alias:
                    alias=[pid for pid in options if norm(PLAYERS[pid]['family_name']) in norm(reviewed_2018[p['id']])
                           and norm(PLAYERS[pid]['family_name'])]
                historical = HISTORIC_BRAZIL_IDS.get(p['id'])
                if historical and y in (1958,1962,1966,1970):
                    assert historical in options, (y,tid,p,historical)
                    if shirt is not None:
                        assert historical in by_shirt, (y,p,shirt,by_shirt)
                else:
                    historical = None
                try_groups=[([historical] if historical else [],'巴西历史名单法律名与常用名；当届国家队，首发号码可得时逐场核对'),(alias,'原文异写、当届同队名单及对应出生资料'),(exact,'原文名及当届国家队'),(confirmed_shirt,'比赛号码及姓名或出场名单'),
                            (likely,'同场出场及名称对应' if participants else '同队名单唯一姓名对应')]
                chosen, how = next(((pids[0],ways) for pids,ways in try_groups if len(pids)==1),
                                   (f"statsbomb:{p['id']}",'待匹配历史名单'))
                if chosen.startswith('statsbomb:'):
                    source_players[chosen]={'given_name':'','family_name':p['name'],'team_id':tid}
                cache[skey]=chosen
                player_links.append({'届次':y,'比赛编号':m['比赛编号'],'StatsBomb球员编号':p['id'],
                    'StatsBomb球员原文名':p['name'],'球队编号':tid,'项目球员编号':chosen,'匹配依据':how})
                return chosen
            seen_goal=Counter()
            event_index={e['id']:e for e in events}
            for e in events:
                label=e['type']['name']
                tid=sidmap.get(e.get('team',{}).get('id'))
                if tid is None: continue
                part=e['period']
                values=set()
                if label=='Shot':
                    result=e['shot']['outcome']['name']
                    if result=='Goal' and part!=5: seen_goal[tid]+=1
                    if e['shot']['outcome']['id'] in ON_TARGET_OUTCOMES and part!=5:
                        values.add('p_target')
                if label=='Pass' and part!=5:
                    attrs=e['pass']
                    if attrs.get('goal_assist'): values.add('p_assist')
                    elif attrs.get('shot_assist'):
                        linked=event_index[attrs['assisted_shot_id']]
                        assert linked['type']['name']=='Shot' and linked['period']!=5
                        assert linked['shot']['outcome']['name']!='Goal'
                        values.add('p_key')
                if label=='Goal Keeper':
                    kind=e['goalkeeper']['type']['name']
                    if kind in SAVES:
                        values.update(('p_save','t_save') if part!=5 else ('shootout_save',))
                if label=='Own Goal For' and part!=5:
                    seen_goal[tid]+=1
                if part!=5 and label in TEAM_METRIC:
                    values.add(TEAM_METRIC[label])
                if part!=5 and label=='Pass' and e['pass'].get('type',{}).get('name')=='Interception':
                    values.add('t_int')
                if values:
                    for metric in sorted(values):
                        player=load_player(e,tid) if metric.startswith('p_') or metric=='shootout_save' else ''
                        key=player or tid
                        line_totals[y,metric][key]+=1
                        lines.append({'届次':y,'比赛编号':m['比赛编号'],'StatsBomb比赛编号':mid,
                            '事件编号':e['id'],'统计指标代码':metric,'球员编号':player,'球队编号':tid,
                            '比赛时段':part,'标注类型':label,
                            '原始事件标签':(e['shot']['outcome']['name'] if label=='Shot' else
                                e['goalkeeper']['type']['name'] if label=='Goal Keeper' else
                                'goal_assist' if metric=='p_assist' else 'shot_assist' if metric=='p_key' else label),
                            '统计值':1})
                        rows.add(metric)
            for s in ('甲','乙'):
                tid=m[f'球队{s}编号']
                if seen_goal[tid]!=m[f'完赛{s}']:
                    differences.append({'届次':y,'比赛编号':m['比赛编号'],'字段':'事件重算球队进球','来源':'StatsBomb',
                        '来源值':seen_goal[tid],'采用值':m[f'完赛{s}'],'结论':'按 FIFA 正式比分',
                        '说明':TEAMS[tid]['team_name'],'证据':f'{SB}/blob/master/data/events/{mid}.json'})
            inventory.append({'届次':y,'比赛编号':m['比赛编号'],'StatsBomb比赛编号':mid,'状态':'比赛已对照',
                '事件数':len(events),'涉及指标数':len(rows),'说明':f'{h} – {a}'})
    return line_totals, source_players, player_links, inventory, lines

def open_possession(matches,differences):
    idx=candidate_index(matches)
    all_values=defaultdict(list)
    audit=[]
    for r in csv_read('kjytay-2018.csv'):
        m=match_candidate(idx,2018,r['Date'],r['Home'],r['Away'])
        if not m or not r['Home_possession'] or not r['Away_possession']: continue
        assert int(r['Home_possession'])+int(r['Away_possession'])==100
        for side in ('Home','Away'):
            tid=TEAMBK[team_name(r[side],2018)]
            all_values[tid].append(int(r[side+'_possession']))
            audit.append({'届次':2018,'比赛编号':m['比赛编号'],'球队编号':tid,'统计值':int(r[side+'_possession']),
                '原始精度':'整数百分比','来源':OPEN_MATCH})
    values={t:(Decimal(sum(samples))/len(samples)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            for t,samples in all_values.items()}
    return values,audit

def official_controls(matches,differences,metrics):
    """Recorded FIFA report samples, with exact squad IDs and explicit bounds."""
    verified=defaultdict(set)
    official=csv_read('fifa-2018-tsg-extract.csv')
    out=[]
    for row in official:
        metric=row['code']
        key=row['id']
        if metric not in {'p_save','t_save','p_assist','t_poss'}:
            continue
        val=Decimal(row['value']) if metric=='t_poss' else int(row['value'])
        old=metrics[2018,metric].get(key)
        if old is None and metric in ('p_assist','p_save'):
            old=0
        if old is not None and old!=val:
            differences.append({'届次':2018,'字段':METRICS[metric][0],'实体编号':key,'来源':'原复算供应商',
                '来源值':old,'采用值':val,'结论':'采用 FIFA 技术报告值','说明':row['ref'],'证据':row['url']})
        metrics[2018,metric][key]=val
        verified[2018,metric].add(key)
        out.append({'届次':2018,'统计指标代码':metric,'实体编号':key,'来源值':val,
                    '原复算值':old if old is not None else '', '结论':'一致' if old==val else '采用官网值',
                    '来源':row['url'],'位置':row['ref']})
    return verified,out

def guardian_controls(metrics, differences):
    """Use Opta 2010 published pre-final whole player table as partial evidence."""
    from html.parser import HTMLParser
    class StatsTable(HTMLParser):
        def __init__(self):
            super().__init__(); self.rows=[]; self.current=None; self.cell=None
        def handle_starttag(self,tag,attrs):
            if tag=='tr': self.current=[]
            if tag in ('th','td') and self.current is not None: self.cell=[]
        def handle_data(self,data):
            if self.cell is not None: self.cell.append(data)
        def handle_endtag(self,tag):
            if tag in ('th','td') and self.cell is not None:
                self.current.append(''.join(self.cell).strip()); self.cell=None
            if tag=='tr' and self.current is not None:
                if self.current: self.rows.append(self.current)
                self.current=None
    path=RAW/'guardian-2010.html'
    if not path.exists(): return []
    t=StatsTable(); t.feed(path.read_text())
    gks=[]
    appeared={r['player_id'] for r in scope('player_appearances') if year(r)==2010}
    for row in t.rows:
        if len(row)!=8: continue
        name,team,position,*rest=row
        if position!='Goalkeeper' or not rest[-1].isdigit(): continue
        team=team_name(team,2010)
        if team not in TEAMBK: continue
        tid=TEAMBK[team]
        choices=[pid for (y,pid),x in SQUADS.items() if y==2010 and x['team_id']==tid
            and (PLAYERS[pid]['goal_keeper']=='1' or x['position_code']=='GK') and pid in appeared and
            (norm(name) in (norm(PLAYERS[pid]['family_name']),norm(full_name(PLAYERS[pid]))) or
            norm(name) in norm(full_name(PLAYERS[pid])) or
             norm(name)==norm(PLAYERS[pid]['family_name']+' '+PLAYERS[pid]['given_name']))]
        if len(choices)!=1: continue
        pid=choices[0]
        value=int(rest[-1])
        gks.append({'届次':2010,'球员编号':pid,'球队编号':tid,'原姓名':name,'扑救次数':value,
                    '实际范围':'首62场（2010-07-09）','来源':GUARDIAN})
        metrics[2010,'p_save'][pid]=value
        metrics[2010,'t_save'][tid]+=value
    return gks

WYS = 'https://github.com/nkmwicz/worldcup2018data/blob/main/cleaned_events_world_cup2018.csv'
WYS_GLOSS = 'https://dataglossary.wyscout.com/shot/'
KAGGLE = 'https://github.com/aashalkamdar/Fifa_dataset/blob/master/FIFA%202018%20Statistics.csv'

def shooting_controls(matches, bridges, event_lines, metrics, names):
    """Cross-check 2018 shot counts with Wyscout and a separate team archive."""
    import ast
    roster=defaultdict(lambda:defaultdict(set))
    for (y,p),r in SQUADS.items():
        if y!=2018: continue
        for n in (full_name(PLAYERS[p]),names.identity(2018,p)['国际足联原文名']):
            if n: roster[r['team_id']][norm(n)].add(p)
    for br in bridges:
        if br['届次']==2018:
            roster[br['球队编号']][norm(br['StatsBomb球员原文名'])].add(br['项目球员编号'])
    idx={}
    for m in matches:
        if m['届次']==2018:
            key,sc=pair(m['球队甲'],m['球队乙'],m['完赛甲'],m['完赛乙'])
            idx[key,sc]=m
    appearance=defaultdict(set)
    for r in scope('player_appearances'):
        if year(r)==2018:
            appearance[r['match_id'],r['team_id']].add(r['player_id'])
    aliases={norm(raw):pid for raw,pid in WYS_ROSTER_ALIASES.items()}
    seen={}
    candidates=Counter()
    observed=set()
    w_events=[]
    raw_map={}
    unlinked=Counter()
    team_wy=Counter()
    w_rows=csv_read('wyscout2018-events.csv')
    for r in w_rows:
        label=r['matchId']
        if label not in seen:
            m=re.fullmatch(r'(.+?) - (.+?),\s*(\d+) - (\d+).*',label)
            if not m: continue
            a,b,x,z=m.groups()
            key,sc=pair(team_name(a,2018),team_name(b,2018),x,z)
            seen[label]=idx[key,sc]
        if r['matchPeriod']=='P' or not (r['eventName']=='Shot' or r['subEventName'] in ('Free kick shot','Penalty')):
            continue
        tags=ast.literal_eval(r['tags'])
        accurate='Accurate' in tags
        m=seen[label]
        tn=team_name(r['teamId'],2018)
        tid=TEAMBK[tn]
        raw=re.sub(r'\\u([0-9A-Fa-f]{4})',lambda m:chr(int(m[1],16)),r['playerId'])
        variants=roster[tid]
        raw_key=norm(raw)
        exact=set(variants.get(raw_key,set()))
        alias=aliases.get(raw_key)
        if alias:
            assert alias in appearance[m['比赛编号'],tid], (m['比赛编号'],raw,alias)
            exact={alias}
        if not exact:
            words={norm(x) for x in raw.split() if len(norm(x))>2}
            long=[(len(alias),ids) for alias,ids in variants.items() if len(alias)>=5 and
                  (alias in norm(raw) or (alias in words and len(alias)>=5))]
            if long:
                largest=max(n for n,_ in long)
                exact=set(i for n,ids in long if n==largest for i in ids)
        if accurate:
            team_wy[m['比赛编号'],tid]+=1
        if len(exact)==1:
            pid=next(iter(exact))
            assert pid in appearance[m['比赛编号'],tid], (m['比赛编号'],raw,pid)
            observed.add(pid)
            if accurate:
                candidates[pid]+=1
            raw_map[pid]=raw
            w_events.append({'届次':2018,'比赛编号':m['比赛编号'],'球员编号':pid,'球队编号':tid,
                '事件编号':r['id'],'时段':r['matchPeriod'],'原始时钟秒':r['eventSec'],'来源':'Wyscout','原始标注':r['subEventName']+' | '+r['tags'],
                '计入射正':int(accurate),'证据':WYS})
        elif accurate:
            unlinked[tid,raw]+=1
    if w_rows:
        assert len(seen)==64 and len({m['比赛编号'] for m in seen.values()})==64
    row_checks=[]
    shot_events=defaultdict(list)
    for event in w_events:
        shot_events[event['球员编号']].append(event)
    for r in event_lines:
        if r['届次']!=2018 or r['统计指标代码']!='p_target':
            continue
        shot_events[r['球员编号']].append({'届次':2018,'比赛编号':r['比赛编号'],'球员编号':r['球员编号'],
            '球队编号':r['球队编号'],'事件编号':r['事件编号'],'时段':r['比赛时段'],'来源':'StatsBomb',
            '原始标注':r['原始事件标签'],'计入射正':1,
            '证据':f"{SB}/blob/master/data/events/{r['StatsBomb比赛编号']}.json"})
    for pid in sorted(candidates.keys() | metrics[2018,'p_target'].keys()):
        w=candidates.get(pid,0) if pid in observed else None
        s=metrics[2018,'p_target'].get(pid,0)
        events=shot_events[pid]
        wc=Counter(e['比赛编号'] for e in events if e['来源']=='Wyscout' and e['计入射正'])
        sc=Counter(e['比赛编号'] for e in events if e['来源']=='StatsBomb' and e['计入射正'])
        assert s==sum(sc.values()) and (w is None or w==sum(wc.values()))
        games=sorted(mid for mid in wc.keys()|sc.keys() if wc[mid]!=sc[mid])
        detail=('已定位单场射正数不同' if games else '逐场计数一致')
        if w is None:
            detail='Wyscout 未取得可匹配的射门事件；未知值留空'
        elif w==0:
            detail='Wyscout 有可匹配的射门事件，Accurate 标记为零'
        row_checks.append({'届次':2018,'球员编号':pid,'Wyscout原文名':raw_map.get(pid,''),
            'Wyscout射正':w if w is not None else '','StatsBomb射正':s,
            '两源均为正值':int(bool(w and s)),'两源数值一致':int(w==s) if w is not None else '',
            '逐场差异比赛编号':'；'.join(games),'差异定位':detail,'采用值':s or '', '核验状态':'部分核验',
            '口径':'Wyscout Accurate 射门、任意球射门、点球；StatsBomb 结局按编号，均排除点球大战',
            '来源':WYS+' | '+WYS_GLOSS+' | '+SB})
    for (tid,raw),value in sorted(unlinked.items()):
        row_checks.append({'届次':2018,'Wyscout原文名':raw,'球队编号':tid,'Wyscout射正':value,
                           '核验状态':'待匹配身份','来源':WYS})
    different_matches={r['球员编号']:set(r['逐场差异比赛编号'].split('；')) for r in row_checks
                       if r.get('逐场差异比赛编号')}
    detailed=defaultdict(lambda:defaultdict(list))
    for event in w_events:
        pid,mid=event['球员编号'],event['比赛编号']
        if mid in different_matches.get(pid,set()):
            detailed[pid,mid]['Wyscout'].append(event)
    source_to_project={(r['球队编号'],r['StatsBomb球员编号']):r['项目球员编号'] for r in bridges if r['届次']==2018}
    match_by_sb={e['StatsBomb比赛编号']:e['比赛编号'] for e in event_lines if e['届次']==2018}
    wanted={mid for mids in different_matches.values() for mid in mids}
    periods={1:'1H',2:'2H',3:'E1',4:'E2'}
    for entry in json_read('sb-2018-matches.json',[]):
        sbid=entry['match_id']
        mid=match_by_sb.get(sbid)
        if mid not in wanted:
            continue
        for event in json_read(f'sb-event-{sbid}.json',[]):
            if event['type']['name']!='Shot' or event['period']==5:
                continue
            tid=TEAMBK[team_name(event['team']['name'],2018)]
            pid=source_to_project.get((tid,event['player']['id']))
            if mid not in different_matches.get(pid,set()):
                continue
            h,m,sec=event['timestamp'].split(':')
            timestamp=3600*int(h)+60*int(m)+float(sec)
            detailed[pid,mid]['StatsBomb'].append({'届次':2018,'比赛编号':mid,
                '球员编号':pid,'球队编号':tid,'事件编号':event['id'],'时段':periods[event['period']],
                '原始时钟秒':timestamp,'来源':'StatsBomb','原始标注':event['shot']['outcome']['name'],
                '计入射正':int(event['shot']['outcome']['id'] in ON_TARGET_OUTCOMES),
                '证据':f'{SB}/blob/master/data/events/{sbid}.json'})
    shot_proof=[]
    candidate_games=defaultdict(set)
    for (pid,mid),src in sorted(detailed.items()):
        unique={}
        for event in src['StatsBomb']+src['Wyscout']:
            other='Wyscout' if event['来源']=='StatsBomb' else 'StatsBomb'
            near=[(abs(float(peer['原始时钟秒'])-float(event['原始时钟秒'])),peer)
                  for peer in src[other] if peer['时段']==event['时段']
                  and abs(float(peer['原始时钟秒'])-float(event['原始时钟秒']))<=8]
            if len(near)==1:
                unique[event['事件编号']]=near[0]
            shot_proof.append(event)
        for event in src['StatsBomb']+src['Wyscout']:
            guess=unique.get(event['事件编号'])
            if guess:
                dt,peer=guess
                reverse=unique.get(peer['事件编号'])
                if reverse and reverse[1]['事件编号']==event['事件编号']:
                    event['对照候选事件编号']=peer['事件编号']
                    event['原始时钟差秒']=round(dt,3)
                    if peer['计入射正']!=event['计入射正']:
                        event['差异说明']='同半场时钟互相唯一近邻，射正标签不同；事件配对待视频核验'
                        candidate_games[pid].add(mid)
            if not event.get('对照候选事件编号'):
                event['差异说明']='另一来源未找到唯一时钟近邻；事件覆盖或时间戳待确证'
    for row in row_checks:
        pid=row.get('球员编号')
        if pid in different_matches:
            row['候选标签差异场次']='；'.join(sorted(candidate_games[pid]))
            row['逐场未能定位标签原因场次']='；'.join(sorted(different_matches[pid]-candidate_games[pid]))
            row['差异定位']+='；赛事时钟关联仅用于定位待核事件'

    result=[]
    kdata=csv_read('kaggle2018-team-stats.csv')
    sb_team=Counter((r['比赛编号'],r['球队编号']) for r in event_lines if r['届次']==2018 and r['统计指标代码']=='p_target')
    match_index=candidate_index(matches)
    for r in kdata:
        d=r['Date'].split('-')
        date='-'.join(d[::-1])
        m=match_candidate(match_index,2018,date,r['Team'],r['Opponent'])
        if not m and date=='2018-06-17' and {r['Team'],r['Opponent']}=={'Croatia','Nigeria'}:
            m=match_candidate(match_index,2018,'2018-06-16',r['Team'],r['Opponent'])
        if not m: continue
        tid=TEAMBK[team_name(r['Team'],2018)]
        key=(m['比赛编号'],tid)
        a=int(r['On-Target'])
        b=sb_team[key]
        result.append({'届次':2018,'比赛编号':key[0],'球队编号':key[1],'StatsBomb射正':b,
                       'Wyscout射正':team_wy[key],'归档球队射正':a,'归档比赛日期':date,'国际足联日期':m['比赛日期'],
                       'StatsBomb与归档一致':int(a==b),'来源':KAGGLE+' | '+SB+' | '+WYS})
    return row_checks,result,shot_proof

ESPN_SOURCE = 'https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/summary'
ESPN_TEAM_METRICS = {'saves':'t_save','interceptions':'t_int','totalClearance':'t_clear','possessionPct':'t_poss'}


def espn_controls(matches, archive):
    """Use only full match boxes and link players by the edition, squad and shirt."""
    from zipfile import ZipFile

    if not archive.is_file():
        return {}, [], []
    roster=defaultdict(list)
    for (y,pid),row in SQUADS.items():
        roster[y,row['team_id'],scalar(row['shirt_number'])].append(pid)
    by_pair=defaultdict(list)
    for m in matches:
        by_pair[m['届次'],frozenset((m['球队甲编号'],m['球队乙编号']))].append(m)
    appearance=defaultdict(set)
    for row in scope('player_appearances'):
        appearance[row['match_id'],row['team_id']].add(row['player_id'])
    proof=[]
    inventory=[]
    with ZipFile(archive) as z:
        for filename in sorted(z.namelist()):
            y=int(filename.split('-')[0])
            raw=json.loads(z.read(filename))
            head=raw['header']['competitions'][0]
            source=f"{ESPN_SOURCE}?event={head['id']}"
            inventory_row={'届次':y,'ESPN比赛编号':head['id'],'报道状态':head.get('boxscoreSource',''),
                           '球队': '；'.join(x['team']['displayName'] for x in head['competitors']),'来源':source}
            inventory.append(inventory_row)
            if head.get('boxscoreSource')!='full':
                inventory_row['核对结论']='比分或名单页；详细统计未提供，忽略占位零值'
                continue
            sides={r['team']['id']:TEAMBK.get(team_name(r['team']['displayName'],y)) for r in head['competitors']}
            dates=head['date'][:10]
            game_scores={sides[r['team']['id']]:int(r['score']) for r in head['competitors']}
            options=[m for m in by_pair[y,frozenset(sides.values())]
                     if game_scores[m['球队甲编号']]==m['完赛甲'] and game_scores[m['球队乙编号']]==m['完赛乙']]
            exact=[m for m in options if m['比赛日期']==dates]
            if exact:
                options=exact
            assert len(options)==1, (y,head['id'],game_scores,dates)
            m=options[0]
            mid=m['比赛编号']
            inventory_row['核对结论']='球队与完赛比分匹配；使用实际详细字段'
            inventory_row['比赛编号']=mid

            def found(tid,k,value,raw_field,**identity):
                proof.append({'届次':y,'比赛编号':mid,'FIFA比赛编号':m['FIFA比赛编号'],'球队编号':tid,
                    '指标代码':k,'原始字段':raw_field,'统计值':value,
                    'ESPN比赛编号':head['id'],'来源':source,**identity})

            boxes={sides[x['team']['id']]:{f['name']:f['displayValue'] for f in x.get('statistics',[])}
                   for x in raw.get('boxscore',{}).get('teams',[])}
            unusable={field for field in ('totalClearance','interceptions','saves') if len(boxes)==2 and
                      all(box.get(field)=='0' for box in boxes.values())}
            if unusable:
                inventory_row['球队占位字段']='；'.join(sorted(unusable))
            for tid,box in boxes.items():
                for field,metric in ESPN_TEAM_METRICS.items():
                    value=box.get(field,'')
                    if field not in unusable and value.isdigit():
                        found(tid,metric,int(value),field)
            match_players=[]
            missing=[]
            played_names=defaultdict(lambda:defaultdict(set))
            player_goals=Counter()
            for side in raw['rosters']:
                tid=sides[side['team']['id']]
                taken=set()
                start=len(proof)
                for row in side['roster']:
                    stats={s['name']:s['value'] for s in row.get('stats',[])}
                    if stats.get('appearances')!=1:
                        continue
                    person=row['athlete']
                    name=person['displayName']
                    shirt=str(row.get('jersey','')).strip()
                    options=roster[y,tid,shirt]
                    if len(options)!=1 or options[0] not in appearance[mid,tid]:
                        exact=[pid for pid in appearance[mid,tid] if norm(full_name(PLAYERS[pid]))==norm(name)]
                        if len(exact)==1:
                            options=exact
                    if len(options)!=1 or options[0] not in appearance[mid,tid]:
                        missing.append(f'{name}（{shirt}）')
                        continue
                    pid=options[0]
                    if pid in taken:
                        missing.append(f'球员编号重复：{name}（{pid}）')
                        continue
                    taken.add(pid)
                    if y==2014:
                        for spelling in (name,person.get('fullName',''),full_name(PLAYERS[pid])):
                            if spelling:
                                played_names[tid][norm(spelling)].add(pid)
                        player_goals[tid]+=int(stats.get('totalGoals',0))
                    assert 'shotsOnTarget' in stats and 0<=stats['shotsOnTarget']<=stats['totalShots']
                    fields=[('p_target','shotsOnTarget')]
                    if row.get('position',{}).get('abbreviation')=='G' or (SQUADS[y,pid]['position_code']=='GK' and 'saves' in stats):
                        assert 'saves' in stats
                        fields.append(('p_save','saves'))
                    for metric,field in fields:
                        value=stats[field]
                        assert value==int(value) and value>=0
                        found(tid,metric,int(value),field,球员编号=pid,ESPN球员编号=person['id'],ESPN原文姓名=name,出场号码=shirt)
                match_players.extend(proof[start:])
                del proof[start:]
                if taken!=appearance[mid,tid]:
                    missing.extend(sorted(taken^appearance[mid,tid]))
            all_keepers={pid for tid in sides.values() for pid in appearance[mid,tid]
                         if SQUADS[y,pid]['position_code']=='GK'}
            keeper_rows=[r for r in match_players if r['指标代码']=='p_save']
            actual_keepers=[r['球员编号'] for r in keeper_rows]
            if all_keepers and set(actual_keepers)==all_keepers and len(actual_keepers)==len(all_keepers):
                proof.extend(keeper_rows)
                if 'saves' in unusable:
                    for tid in sides.values():
                        value=sum(r['统计值'] for r in keeper_rows if r['球队编号']==tid)
                        found(tid,'t_save',value,'saves（同一ESPN门将统计按队相加）')
                    inventory_row['球队扑救备用']='球队双零占位；按完整门将记录汇总'
            if len(raw['rosters'])==2 and not missing:
                target_rows=[r for r in match_players if r['指标代码']=='p_target']
                proof.extend(target_rows)
                if y==2014:
                    attempts=Counter()
                    key_events=[]
                    ambiguous=False
                    for event in raw.get('commentary',[]):
                        txt=event.get('text','')
                        shot=re.match(r'^(?:Attempt (?:saved|missed|blocked)|Penalty (?:saved|missed))[.!]\s+.+?\(([^()]+)\)',txt)
                        if not shot:
                            continue
                        tid=TEAMBK.get(team_name(shot[1],y))
                        if tid not in boxes:
                            ambiguous=True
                            continue
                        attempts[tid]+=1
                        mark=re.search(r'\bAssisted by (.+?)(?= with | following | after | before |$)',txt)
                        if not mark:
                            continue
                        named=played_names[tid].get(norm(mark[1]),set())
                        if len(named)!=1:
                            ambiguous=True
                            continue
                        key_events.append((tid,next(iter(named)),event))
                    if not ambiguous and len(boxes)==2 and all(box.get('totalShots','').isdigit() and
                            attempts[tid]+player_goals[tid]==int(box['totalShots']) and attempts[tid]>0
                            for tid,box in boxes.items()):
                        confirmed=defaultdict(list)
                        for tid,pid,event in key_events:
                            confirmed[tid,pid].append(event)
                        for (tid,pid),events in confirmed.items():
                            found(tid,'p_key',len(events),'Attempt ... Assisted by',球员编号=pid,
                                ESPN文字事件编号='；'.join(str(e.get('sequence','')) for e in events),
                                比赛时刻='；'.join(e.get('time',{}).get('displayValue','') for e in events))
                        inventory_row['关键传球范围']='未进球射门逐队计数与箱分对应；收录明确指出传球队员的事件'
                for tid,box in boxes.items():
                    shots=box.get('shotsOnTarget','')
                    total=sum(r['统计值'] for r in target_rows if r['球队编号']==tid)
                    if shots.isdigit():
                        found(tid,'t_target',int(shots),'shotsOnTarget',球员射正合计=total,
                              统计差值=total-int(shots))
            else:
                inventory_row['球员统计缺口']='ESPN出场名单或详细记录不完整：'+'；'.join(missing)

    counts=defaultdict(set)
    values=defaultdict(Counter)
    used=defaultdict(Counter)
    team_fields=defaultdict(set)
    keeper_sums=Counter()
    for r in proof:
        y,k,tid,mid=(r[f] for f in ('届次','指标代码','球队编号','比赛编号'))
        pid=r.get('球员编号')
        counts[y,k].add(mid)
        used[y,k][pid or tid]+=1
        if not pid:
            team_fields[y,k,mid].add(tid)
        elif k=='p_save':
            keeper_sums[mid,tid]+=r['统计值']
        values[y,k][pid or tid]+=r['统计值']
    boards={}
    for (y,k),totals in values.items():
        if k.startswith('t_'):
            assert all(len(team_fields[y,k,mid])==2 for mid in counts[y,k])
        if k=='t_save':
            mismatches=[r for r in proof if r['届次']==y and r['指标代码']==k and r['统计值']!=keeper_sums[r['比赛编号'],r['球队编号']]]
            for row in mismatches:
                row['门将扑救合计']=keeper_sums[row['比赛编号'],row['球队编号']]
                row['门将对照说明']='球队采用公布的球队字段；球员数据覆盖和统计定义另核'
        if k=='t_poss':
            assert all(0<v<100*used[y,k][tid] for tid,v in totals.items())
            totals={tid:(Decimal(v)/used[y,k][tid]).quantize(Decimal('.01'),rounding=ROUND_HALF_UP) for tid,v in totals.items()}
        if k=='p_target':
            totals={pid:v for pid,v in totals.items() if v>0}
        boards[y,k]=(dict(totals),len(counts[y,k]))
    return boards,proof,inventory

HUFFPOST_2014 = 'https://data.huffingtonpost.com/2014/world-cup/statistics'


def huffpost_team_controls(path):
    """Read published Opta tournament totals from the archived Team tables."""
    from html import unescape

    if not path.is_file():
        return []
    page=path.read_text(encoding='utf-8')
    expected={tid for y,tid in QUALIFIED if y==2014}
    rows=[]
    for caption,metric in (('Interceptions','t_int'),('Saves','t_save')):
        pattern=rf'<h3>{caption}</h3>\s*<table>\s*<tr>\s*<th>Team</th>(.*?)</table>'
        tables=re.findall(pattern,page,re.S)
        assert len(tables)==1 and 'Source: Opta' in page
        values={}
        for name,value in re.findall(r'<td><span [^>]+></span>([^<]+)</td>\s*<td class="stat">(\d+)</td>',tables[0]):
            name=unescape(name.strip())
            team={'Bosnia-Herz.':'Bosnia and Herzegovina'}.get(name,name)
            tid=TEAMBK[team_name(team,2014)]
            assert tid not in values
            values[tid]=int(value)
            rows.append({'届次':2014,'指标代码':metric,'球队编号':tid,'来源球队名':name,
                '来源字段':caption,'来源值':int(value),'来源':HUFFPOST_2014,'上游':'Opta'})
        assert values.keys()==expected
    return rows
