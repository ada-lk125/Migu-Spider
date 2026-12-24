"""Read the public source snapshots and recompute World Cup results."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import re
import unicodedata

from sources import csv_rows

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / '审核资料'
RAW = AUDIT / '原始快照'
YEARS = (2018, 2014, 2010, 2006, 2002, 1998, 1994, 1990, 1986, 1982, 1978, 1974, 1970,
         1966, 1962, 1958, 1954, 1950, 1938, 1934, 1930)
EXPECTED = dict(zip(reversed(YEARS), (18, 17, 18, 22, 26, 35, 32, 32, 32, 38, 38, 52, 52,
                                    52, 52, 64, 64, 64, 64, 64, 64)))
CHAMPIONS = dict(zip(reversed(YEARS), ('Uruguay', 'Italy', 'Italy', 'Uruguay', 'West Germany',
    'Brazil', 'Brazil', 'England', 'Brazil', 'West Germany', 'Argentina', 'Italy', 'Argentina',
    'West Germany', 'Brazil', 'France', 'Brazil', 'Italy', 'Spain', 'Germany', 'France')))
FIFA = 'https://www.fifa.com/en/tournaments/mens/worldcup'
FORMAT = FIFA + '/articles/world-cup-format-evolution-change-history-1930-2026'
CHAMPIONS_URL = 'https://www.fifa.com/es/articles/todos-los-mundiales-de-la-historia-campeones-sedes-y-mejores-jugadores'
FIFA_3 = 'https://inside.fifa.com/tournaments/mens/worldcup/2018russia/news/94-days-to-go-usa-brings-world-cup-history-2932016'
FJ = 'https://raw.githubusercontent.com/jfjelstul/worldcup/35a8667f518b07469182ae16d35574dd0e7a00fb/data-csv/'
FIFA_MIRROR = 'https://raw.githubusercontent.com/stiles/world-cup/main/data/processed/all/'
MART = 'https://github.com/martj42/international_results'
SB = 'https://github.com/statsbomb/open-data'
TSG = 'https://inside.fifa.com/tournaments/mens/worldcup/2018russia/news/fifa-technical-study-group-publishes-2018-fifa-world-cup-russia-report'
TEAM_LINK = 'https://www.fifa.com/zh/member-associations'
STAGES = {'group stage':'小组赛','first group stage':'第一阶段小组赛',
          'first round':'第一阶段小组赛','second group stage':'第二阶段小组赛','final round':'决赛组',
          'round of 16':'十六强','quarter-finals':'四分之一决赛',
          'semi-finals':'半决赛','third-place match':'季军赛','final':'决赛'}
PLAYOFFS = {('1954-06-23','West Germany','Turkey'),('1954-06-23','Switzerland','Italy'),
            ('1958-06-17','Northern Ireland','Czechoslovakia'),('1958-06-17','Wales','Hungary'),
            ('1958-06-17','Soviet Union','England')}
TEAM_TRANSLATIONS = '''
Algeria|阿尔及利亚
Angola|安哥拉
Argentina|阿根廷
Australia|澳大利亚|澳洲
Austria|奥地利
Belgium|比利时
Bolivia|玻利维亚
Bosnia and Herzegovina|波黑|波斯尼亚和黑塞哥维那
Brazil|巴西
Bulgaria|保加利亚
Cameroon|喀麦隆
Canada|加拿大
Chile|智利
China|中国|中国队
Colombia|哥伦比亚
Costa Rica|哥斯达黎加
Croatia|克罗地亚
Cuba|古巴
Czech Republic|捷克|捷克共和国
Czechoslovakia|捷克斯洛伐克
Denmark|丹麦
Dutch East Indies|荷属东印度|荷属东印度群岛
East Germany|民主德国|东德
Ecuador|厄瓜多尔
Egypt|埃及
El Salvador|萨尔瓦多
England|英格兰
France|法国
Germany|德国|德国队
Ghana|加纳
Greece|希腊
Haiti|海地
Honduras|洪都拉斯
Hungary|匈牙利
Iceland|冰岛
Iran|伊朗
Iraq|伊拉克
Israel|以色列
Italy|意大利
Ivory Coast|科特迪瓦|象牙海岸
Jamaica|牙买加
Japan|日本
Kuwait|科威特
Mexico|墨西哥
Morocco|摩洛哥
Netherlands|荷兰
New Zealand|新西兰
Nigeria|尼日利亚
North Korea|朝鲜|朝鲜民主主义人民共和国
Northern Ireland|北爱尔兰
Norway|挪威
Panama|巴拿马
Paraguay|巴拉圭
Peru|秘鲁
Poland|波兰
Portugal|葡萄牙
Republic of Ireland|爱尔兰|爱尔兰共和国
Romania|罗马尼亚
Russia|俄罗斯
Saudi Arabia|沙特阿拉伯|沙特
Scotland|苏格兰
Senegal|塞内加尔
Serbia|塞尔维亚
Serbia and Montenegro|塞尔维亚和黑山|塞黑
Slovakia|斯洛伐克
Slovenia|斯洛文尼亚
South Africa|南非
South Korea|韩国|大韩民国
Soviet Union|苏联|苏维埃社会主义共和国联盟
Spain|西班牙
Sweden|瑞典
Switzerland|瑞士
Togo|多哥
Trinidad and Tobago|特立尼达和多巴哥|特多
Tunisia|突尼斯
Turkey|土耳其
Ukraine|乌克兰
United Arab Emirates|阿联酋|阿拉伯联合酋长国
United States|美国|美利坚合众国
Uruguay|乌拉圭
Wales|威尔士
West Germany|联邦德国|西德
Yugoslavia|南斯拉夫
Zaire|扎伊尔
'''
TEAM_CHINESE = {r[0]: r[1:] for line in TEAM_TRANSLATIONS.strip().splitlines() if (r := line.split('|'))}
TEAM_ALIASES = {
 'germanyfr':'West Germany','germanydr':'East Germany','germandr':'East Germany','chinapr':'China','frg':'West Germany','gdr':'East Germany',
 'germandemocraticrepublic':'East Germany','germanyfrg':'West Germany','westgermanyfrg':'West Germany',
 'unitedstatesofamerica':'United States','usa':'United States','us':'United States','holland':'Netherlands',
 'ireland':'Republic of Ireland','republicofireland':'Republic of Ireland','czechia':'Czech Republic',
 'korearepublic':'South Korea','republicofkorea':'South Korea','koreadpr':'North Korea','dprkorea':'North Korea',
 'iriran':'Iran','islamicrepublicofiran':'Iran','ussr':'Soviet Union','russianfederation':'Russia',
 'cotedivoire':'Ivory Coast','serbiaandmontenegro':'Serbia and Montenegro','serbiamontenegro':'Serbia and Montenegro','tuerkiye':'Turkey',
 'bosniaherzegovina':'Bosnia and Herzegovina',

 'turkiye':'Turkey','congodr':'Zaire','drcongo':'Zaire','democraticrepublicofthecongo':'Zaire',
 'trinidadtobago':'Trinidad and Tobago','turkeyturkiye':'Turkey',
}
METRICS = {
 'p_goal': ('球员进球','球员','次'), 'p_save': ('球员扑救','球员','次'), 'p_assist': ('球员助攻','球员','次'),
 'p_target': ('球员射正','球员','次'), 'p_key': ('球员关键传球','球员','次'), 't_goal': ('球队进球','球队','次'),
 't_save': ('球队扑救','球队','次'), 't_poss': ('球队控球率','球队','%'),
 't_int': ('球队成功拦截','球队','次'), 't_clear': ('球队成功解围','球队','次'),
}

def csv_read(name):
    path = name if isinstance(name, Path) else RAW / name
    if not path.exists():
        return []
    return csv_rows(path, canonical=False)

def fj(name):
    return csv_read(f'fjelstul-{name}.csv')

def json_read(name, default=None):
    path = RAW / name
    return json.loads(path.read_bytes()) if path.exists() else default

def year(row):
    return int(row['tournament_id'][3:]) if row['tournament_id'].startswith('WC-') else 0

def scope(name):
    return [r for r in fj(name) if year(r) in EXPECTED]

def scalar(value):
    return '' if value in ('', 'not applicable', 'unknown', None) else value

def norm(value):
    x = unicodedata.normalize('NFKD', value.casefold().replace('ß', 'ss').replace('ł', 'l').replace('ø', 'o'))
    return ''.join(c for c in x if c.isalnum() and not unicodedata.combining(c))

def full_name(r):
    return ' '.join(scalar(r[k]) for k in ('given_name','family_name')).strip()

def team_name(name, y):
    spelling = norm(name)
    val = TEAM_ALIASES.get(spelling, name)
    if norm(val) == 'germany' and 1950 <= y <= 1990:
        return 'West Germany'
    if norm(val) == 'serbia' and y == 2006:
        return 'Serbia and Montenegro'
    if norm(val) == 'russia' and y <= 1990:
        return 'Soviet Union'
    return {norm(k): k for k in TEAM_CHINESE}.get(norm(val), val)

TEAMS = {r['team_id']:r for r in fj('teams') if r['mens_team']=='1'}
TEAMBK = {r['team_name']:k for k,r in TEAMS.items()}
PLAYERS = {r['player_id']:r for r in fj('players') if r['female']=='0'}
SQUADS = {(year(r),r['player_id']):r for r in scope('squads')}
QUALIFIED = {(year(r),r['team_id']):r for r in scope('qualified_teams')}

def with_team(tid, y):
    info = TEAMS[tid]
    original = info['team_name']
    labels = TEAM_CHINESE[original]
    history_link = { 'West Germany':'https://zh.wikipedia.org/zh-cn/德国国家足球队',
        'East Germany':'https://zh.wikipedia.org/zh-cn/东德国家足球队',
        'Soviet Union':'https://zh.wikipedia.org/zh-cn/苏联国家足球队',
        'Czechoslovakia':'https://zh.wikipedia.org/zh-cn/捷克斯洛伐克国家足球队',
        'Yugoslavia':'https://zh.wikipedia.org/zh-cn/南斯拉夫国家足球队',
        'Serbia and Montenegro':'https://zh.wikipedia.org/zh-cn/塞尔维亚和黑山国家足球队',
        'Zaire':'https://zh.wikipedia.org/zh-cn/刚果民主共和国国家足球队',
        'Dutch East Indies':'https://zh.wikipedia.org/zh-cn/印度尼西亚国家足球队',
    }
    return {'球队编号':f'fjwc:{tid}','球队原文名':original,'球队中文名':labels[0],
            '球队别名':'；'.join(dict.fromkeys([*labels[1:], info['team_code']])),
            '球队名称状态':'公开中文译名',
            '球队译名依据':history_link.get(original, f'https://zh.wikipedia.org/zh-cn/{labels[0]}国家足球队'),
            '球队来源编号':f'fjelstul:{tid}'}

def pair(team_a, team_b, goals_a, goals_b):
    return ((team_a,team_b),(int(goals_a),int(goals_b))) if team_a < team_b else (
        (team_b,team_a),(int(goals_b),int(goals_a)))

def score_key(a,b):
    return tuple(sorted((a,b)))

def date_iso(v):
    return v[:10]

def archive_rows():
    out = defaultdict(list)
    schedule = {r['id_match']:r for r in csv_read('fifa归档-schedule.csv')}
    codes = {(int(r['year']),r['abbreviation']):r['team_name'] for r in csv_read('fifa归档-teams.csv')}
    for r in csv_read('fifa归档-results.csv'):
        y = int(r['year'])
        if y not in EXPECTED or not r['home_score'] or not r['away_score']:
            continue
        r['home_name'] = team_name(r['home_name'] or codes.get((y,r['home_team']),'') or codes.get((y,schedule.get(r['id_match'],{}).get('home_team')),''), y)
        r['away_name'] = team_name(r['away_name'] or codes.get((y,r['away_team']),'') or codes.get((y,schedule.get(r['id_match'],{}).get('away_team')),''), y)
        r['local_date'] = schedule.get(r['id_match'], {}).get('local_date') or r['date_utc']
        out[y, score_key(r['home_name'],r['away_name'])].append(r)
    return out

def independent_results():
    out = defaultdict(dict)
    for r in csv_read('international-scores.csv'):
        y = int(r['date'][:4])
        if r['tournament'] != 'FIFA World Cup' or y not in EXPECTED:
            continue
        key, score = pair(team_name(r['home_team'],y),team_name(r['away_team'],y),r['home_score'],r['away_score'])
        out[(y,r['date'],key)]['Jürisoo'] = score
    for y in YEARS:
        for r in json_read(f'of-{y}.json',{}).get('matches',[]):
            score = r.get('score')
            if isinstance(score, dict):
                score = score.get('et') or score.get('ft')
            if not score or not isinstance(r['team1'],str):
                continue
            key, score = pair(team_name(r['team1'],y),team_name(r['team2'],y),*score[:2])
            out[y,r['date'],key]['OpenFootball'] = score
    return out

def match_rows():
    archive = archive_rows()
    other = independent_results()
    goal_events = defaultdict(list)
    for g in scope('goals'):
        goal_events[g['match_id']].append(g)
    matches, differences = [], []
    for m in sorted(scope('matches'), key=lambda r:(-year(r),r['match_date'],r['match_id'])):
        y = year(m)
        key, fj_score = pair(m['home_team_name'],m['away_team_name'],m['home_team_score'],m['away_team_score'])
        options = archive.get((y,key),[])
        a = next((r for r in options if r['local_date']==m['match_date']),None)
        if a is None and len(options)==1:
            a = options[0]
        if a is None:
            # FIFA legacy country codes sometimes map to modern labels and historical team aliases.
            spelling = {x: set(map(norm,[m[f'{x}_team_code'], *{
                'DEU':['GER','FRG'],'DDR':['GDR'],'CSK':['TCH'],'IDN':['INH'],'COD':['ZAI'],'NLD':['NED'],'CHE':['SUI'],'DNK':['DEN'],'URY':['URU'],'SAU':['KSA'],'HRV':['CRO'],'ESP':['ESP'],'CRI':['CRC'],'PRT':['POR'],'IRN':['IRN'],'RUS':['RUS'],'FRA':['FRA'],'ISL':['ISL'],'BRA':['BRA'],'AUS':['AUS'],'CHN':['CHN'],'SWE':['SWE'],'MAR':['MAR'],'ARG':['ARG'],'SRB':['SRB'],'EGY':['EGY'],
            }.get(m[f'{x}_team_code'],[])])) for x in ('home','away')}
            candidates = [r for (ay,_),arr in archive.items() if ay==y for r in arr
                          if r['local_date']==m['match_date'] and
                          ((norm(r['home_team']) in spelling['home'] and norm(r['away_team']) in spelling['away'])
                           or (norm(r['away_team']) in spelling['home'] and norm(r['home_team']) in spelling['away']))]
            if len(candidates)==1:
                a=candidates[0]
                if norm(a['home_team']) in spelling['home']:
                    a={**a,'home_name':m['home_team_name'],'away_name':m['away_team_name']}
                else:
                    a={**a,'away_name':m['home_team_name'],'home_name':m['away_team_name']}
        official = pair(a['home_name'],a['away_name'],a['home_score'],a['away_score'])[1] if a else None
        corroboration = other.get((y,m['match_date'],key),{})
        events = goal_events[m['match_id']]
        reg = Counter(g['team_name'] for g in events if not g['match_period'].startswith('extra time'))
        extra = Counter(g['team_name'] for g in events if g['match_period'].startswith('extra time'))
        event_score = tuple(reg[t]+extra[t] for t in key)
        adopted = official or fj_score
        for source,v in {**corroboration,'Fjelstul逐球':event_score,'Fjelstul赛果':fj_score}.items():
            if tuple(v)!=adopted:
                differences.append({'届次':y,'比赛编号':m['match_id'],'字段':'加时后比分','来源':source,
                    '来源值':str(v),'采用值':str(adopted),'结论':'采用 FIFA 档案' if a else '待核',
                    '说明':f'{m["match_date"]} {key[0]} – {key[1]}',
                    '证据':FIFA_MIRROR+'results.csv' if a else FJ+'matches.csv'})
        if a and a['local_date']!=m['match_date']:
            differences.append({'届次':y,'比赛编号':m['match_id'],'字段':'比赛日期','来源':'FIFA 档案',
                '来源值':a['local_date'],'采用值':m['match_date'],'结论':'已取得双方球队及比分，日期差异单记',
                '说明':m['match_name'],'证据':FIFA_MIRROR+'schedule.csv'})
        hs,vs = adopted if m['home_team_name']==key[0] else adopted[::-1]
        sp = (m['home_team_score_penalties'],m['away_team_score_penalties']) if m['penalty_shootout']=='1' else ('','')
        if a and m['penalty_shootout']=='1' and a['home_penalties'] and a['away_penalties']:
            fa = tuple(str(int(float(a[k]))) for k in ('home_penalties','away_penalties'))
            fa = fa if a['home_name']==m['home_team_name'] else fa[::-1]
            if sp!=fa:
                differences.append({'届次':y,'比赛编号':m['match_id'],'字段':'点球大战比分','来源':'Fjelstul',
                    '来源值':str(sp),'采用值':str(fa),'结论':'采用 FIFA 档案','说明':m['match_name'],
                    '证据':FIFA_MIRROR+'results.csv'})
            sp=fa
        winner = m['home_team_id'] if hs>vs or sp[0] and sp[1] and int(sp[0])>int(sp[1]) else (
                 m['away_team_id'] if hs<vs or sp[0] and sp[1] and int(sp[1])>int(sp[0]) else '')
        stage = STAGES[m['stage_name']]
        if stage=='小组赛' and y in (1950,1974,1978,1982):
            stage='第一阶段小组赛'
        group = '1' if stage=='决赛组' else scalar(m['group_name']).removeprefix('Group ')
        if y==1982 and stage=='第二阶段小组赛':
            group='ABCD'[int(group)-1]
        info={'届次':y,'比赛编号':m['match_id'],'FIFA比赛编号':a['id_match'] if a else '',
              '比赛日期':m['match_date'],'阶段':stage,'小组':group,
              '球队甲':m['home_team_name'],'球队乙':m['away_team_name'],
              '球队甲中文名':TEAM_CHINESE[m['home_team_name']][0],'球队乙中文名':TEAM_CHINESE[m['away_team_name']][0],
              '球队甲编号':m['home_team_id'],'球队乙编号':m['away_team_id'],
              '90分钟甲':reg[m['home_team_name']] if adopted==event_score else '',
              '90分钟乙':reg[m['away_team_name']] if adopted==event_score else '',
              '完赛甲':hs,'完赛乙':vs,'点球甲':sp[0],'点球乙':sp[1],
              '胜方编号':winner,'是否加时':m['extra_time'],'是否重赛':m['replay'],
              '小组加赛':int((m['match_date'],m['home_team_name'],m['away_team_name']) in PLAYOFFS),
              'FIFA比分核对':'一致' if official == fj_score else ('已采用 FIFA 修正' if official else '未匹配'),
              'FIFA状态码':a['match_status'] if a else '',
              '附加来源':'；'.join(s for s,v in corroboration.items() if v==adopted),
              '逐球对账':'一致' if adopted==event_score else '待核'}
        matches.append(info)
    assert Counter(r['届次'] for r in matches)==EXPECTED
    assert len({r['比赛编号'] for r in matches})==len(matches)
    fifa_ids = [r['FIFA比赛编号'] for r in matches if r['FIFA比赛编号']]
    assert len(fifa_ids)==len(set(fifa_ids))
    return matches, goal_events, differences

def team_totals(matches, grouped=False):
    totals = defaultdict(Counter)
    for m in matches:
        if grouped and (not m['小组'] or m['小组加赛']):
            continue
        for a,b in [('甲','乙'),('乙','甲')]:
            key=(m['届次'],m['球队'+a+'编号'])
            if grouped:
                key += (m['阶段'],m['小组'])
            x,y=m['完赛'+a],m['完赛'+b]
            totals[key].update({'场次':1,'胜':int(x>y),'平':int(x==y),'负':int(x<y),'进球':x,'失球':y,'净胜球':x-y})
    return totals

def standings(matches):
    sums=team_totals(matches, True)
    totals=team_totals(matches)
    editions = {year(r):r for r in scope('tournaments')}
    assert {y:r['winner'] for y,r in editions.items()} == CHAMPIONS
    rows, exceptions = [], []
    for g in scope('group_standings'):
        y,tid,stage,group=year(g),g['team_id'],STAGES[g['stage_name']],g['group_name'].removeprefix('Group ')
        x=sums[y,tid,stage,group]
        fields={'场次':'played','胜':'wins','平':'draws','负':'losses','进球':'goals_for','失球':'goals_against','净胜球':'goal_difference'}
        calc={k:x[k] for k in fields}
        calc['积分']=x['胜']*(3 if y>=1994 else 2)+x['平']
        places = int(g['position'])
        wrong={k:(v,int(g[fields.get(k,k if k!='积分' else 'points')])) for k,v in calc.items()
               if v!=int(g[fields.get(k,k if k!='积分' else 'points')])}
        if wrong:
            exceptions.append({'届次':y,'球队编号':tid,'阶段':stage,'小组':group,'差异':str(wrong)})
        next_stage={'小组赛':('十六强','四分之一决赛','半决赛','季军赛','决赛'),
            '第一阶段小组赛':('第二阶段小组赛','决赛组'),'第二阶段小组赛':('半决赛','季军赛','决赛')}
        advanced = stage!='决赛组' and any(m['届次']==y and tid in (m['球队甲编号'],m['球队乙编号'])
                           and m['阶段'] in next_stage[stage] for m in matches)
        if stage!='决赛组' and advanced != (g['advanced']=='1'):
            exceptions.append({'届次':y,'球队编号':tid,'阶段':stage,'小组':group,'差异':'晋级标志不同'})
        rows.append({'赛事编号':'FIFA-MWC','届次':y,'表类型':'小组积分','阶段':stage,'小组':group,
                     **with_team(tid,y),**calc,'组内名次':places,'晋级':('是' if advanced else '否') if stage!='决赛组' else '不适用',
                     '核验状态':'部分核验' if wrong else '已通过','名次依据':'历史小组表及当届晋级路径',
                     '数据来源':FJ+'group_standings.csv | '+FORMAT})
    places_by_year=defaultdict(list)
    for r in scope('tournament_standings'):
        places_by_year[year(r)].append(r)
    for y in YEARS:
        known={r['team_id']:int(r['position']) for r in places_by_year[y]}
        for tid in sorted((team for yr,team in QUALIFIED if yr==y), key=lambda t:(known.get(t,99),TEAMS[t]['team_name'])):
            if (y,tid) not in QUALIFIED: continue
            x=totals.get((y,tid))
            if not x: continue
            pos=known.get(tid,99)
            q=QUALIFIED[y,tid]
            stage = STAGES[q['performance']]
            verified = pos<=4 and not (y==1930 and pos==4)
            display = pos if verified else ''
            if pos==1 or pos==2:
                if y!=1950:
                    finals=[m for m in matches if m['届次']==y and m['阶段']=='决赛']
                    assert len(finals)==1 and tid in (finals[0]['球队甲编号'],finals[0]['球队乙编号'])
                    assert (finals[0]['胜方编号']==tid)==(pos==1)
                else:
                    assert any(g['届次']==y and g['阶段']=='决赛组' and
                               g['球队编号']==f'fjwc:{tid}' and g['组内名次']==pos for g in rows)
            if y!=1930 and y!=1950 and pos in (3,4):
                third=[m for m in matches if m['届次']==y and m['阶段']=='季军赛']
                assert len(third)==1 and tid in (third[0]['球队甲编号'],third[0]['球队乙编号'])
                assert (third[0]['胜方编号']==tid)==(pos==3)
            medal = {1:'冠军',2:'亚军',3:'季军',4:'第四名'}.get(pos,'') if verified else ''
            rows.append({'赛事编号':'FIFA-MWC','届次':y,'表类型':'赛事最终名次','阶段':'全届',
                **with_team(tid,y),**x,'最终名次':display,'赛事结果':medal,'止步阶段':stage,
                '积分适用性':'不适用（纯淘汰赛）' if y in (1934,1938) else '见适用阶段积分',
                '核验状态':'已通过' if verified else '部分核验',
                '名次依据':('FIFA 回顾认定第三；无季军赛' if y==1930 and pos==3 else '决赛组／决赛或季军赛成绩') if verified else '止步阶段已记录；未取得可核的官方最终序位',
                '数据来源':FIFA_MIRROR+'results.csv | '+CHAMPIONS_URL+' | '+FJ+'qualified_teams.csv'+(' | https://www.fifa.com/pt/tournaments/mens/worldcup/articles/copa-mundo-1930-estados-unidos-semifinal' if y==1930 and pos==3 else '')})
        assert any(r['届次']==y and r.get('赛事结果')=='冠军' and r['球队原文名']==CHAMPIONS[y] for r in rows)
    return rows, exceptions
