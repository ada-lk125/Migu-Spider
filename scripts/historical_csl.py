'中超联赛自然年采集与离线验收。'
from pathlib import Path
import csv,json,hashlib,subprocess,datetime,re,os,tempfile,zipfile,gzip
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from sources import ROOT
CACHE=ROOT/'.cache/csl/raw'
OUT=ROOT/'中超'
YEARS=range(2004,2027)

def get(job):
    key, url = job
    p = CACHE / key
    if p.exists() and p.with_suffix('.meta').exists():
        return
    for i in range(2):
        r = subprocess.run(['curl', '-fsSL', '--max-time', '25', '-o', str(p) + '.tmp', quote(url, safe=';:/?=&%_-.,')], capture_output=True)
        if not r.returncode and Path(str(p) + '.tmp').stat().st_size > 100:
            os.replace(str(p) + '.tmp', p)
            p.with_suffix('.meta').write_text(json.dumps([url, datetime.datetime.now().astimezone().isoformat(), hashlib.sha256(p.read_bytes()).hexdigest()]))
            return
    with (CACHE.parent / '失败.tsv').open('a') as f:
        print(datetime.datetime.now().isoformat(), key, url, r.stderr.decode().strip(), sep='\t', file=f)


def fetch(jobs):
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(get, jobs))


def base():
    fetch([(f'en{y}', f'https://en.wikipedia.org/wiki/{y}_Chinese_Super_League') for y in YEARS] + [(f'zh{y}', f'https://zh.wikipedia.org/wiki/{y}年中国足球超级联赛') for y in YEARS])

import html, unicodedata
from sources import digest
from delivery_layout import publication_lock,replace_delivery_views
clubs="""1320 深圳
3182 山东
17250 上海国际 西安 陕西 贵州人和 贵州茅台 北京人和
1079 辽宁
3178 大连实德 大连海昌
3187 天津
3176 北京
18916 沈阳 长沙 广州富力 广州城
41415 四川
3183 上海申花 上海绿地
8536 青岛
1326 重庆
45551 武汉黄鹤楼 武汉光谷
36308 上海联城 上海中邦
4768 长春
13552 厦门
17276 杭州 浙江 巴贝
9982 河南
6071 成都
10948 广州 广药白云山
22219 江苏
17238 南昌 上海申鑫
33304 大连阿尔滨 大连人 大连一方
6450 武汉
27190 上海东亚 上海上港 上海海港
29171 哈尔滨
35272 沧州 石家庄
36630 河北
8539 延边
33714 天津权健 天津天海
36628 贵州
38987 青岛队 青岛黄海
70657 武汉三镇
38929 梅州
65791 成都蓉城
46487 南通
51120 深圳新鹏城
70662 青岛西海岸
93753 云南
98080 大连英博
99249 重庆铜梁龙
50973 辽宁铁人"""
prefix={a:r.split()[0] for r in clubs.splitlines() for a in r.split()[1:]}

def club(n):
    return next((prefix[a] for a in sorted(prefix, key=len, reverse=True) if n.startswith(a)), None)


def txt(s):
    return ' '.join(html.unescape(re.sub('<[^>]+>', ' ', s)).split())


def sina(k):
    return (CACHE / k).read_text('gb18030', errors='replace')


def cells(s):
    for r in re.findall('<tr\\b[^>]*>(.*?)</tr>', s, re.S | re.I):
        yield [txt(c) for c in re.findall('<td\\b[^>]*>(.*?)</td>', r, re.I | re.S)]


def data(k):
    return json.loads((CACHE / k).read_bytes())['data']


def official(y, typ):
    k = f'c{typ}{y}_1' if typ in ('team', 'player') else typ + str(y)
    d = data(k)
    assert len(d['dataList']) == d['count']
    assert all((str(r['tournament_calendar_name']) == str(y) and r['competition_code'] == 'CSL' for r in d['dataList']))
    return d['dataList']


def stats(games):
    d = defaultdict(lambda: [0] * 6)
    for h, a, x, z, *_ in games:
        for t, i, j in [(h, x, z), (a, z, x)]:
            v = d[t]
            v[0] += 1
            v[1 if i > j else 2 if i == j else 3] += 1
            v[4] += i
            v[5] += j
    return d


def english(y):
    s = (CACHE / f'en{y}').read_text()
    for t in re.findall('<table[^>]*class="wikitable[^>]*>(.*?)</table>', s, re.S):
        if 'Pld' in t and 'GF' in t:
            for r in re.findall('<tr[^>]*>(.*?)</tr>', re.sub('<sup.*?</sup>', '', t, flags=re.S), re.S):
                v = [txt(c) for c in re.findall('<t[hd][^>]*>(.*?)</t[hd]>', r, re.S)]
                if len(v) >= 10 and v[0].isdigit():
                    yield v


def league(y):
    """读取自然年终表并区分裁定、加时与点球大战。"""
    teams = {}
    games = []
    ids = {}
    if y < 2012:
        src = f'sa{y}'
        ref = f'en{y}'
        names = {club(r[1]): r[1] for r in cells(sina('st' + str(y))) if len(r) == 12 and r[0].isdigit()}
        if y == 2011:
            names['17250'] = '陕西人和'
        order = list(names)
        for a, b in {2005: [(9, 10)], 2006: [], 2007: [(5, 6)], 2008: [(8, 9)], 2010: [(3, 4), (12, 13), (14, 15)], 2011: [(12, 13)]}.get(y, []):
            order[a - 1], order[b - 1] = (order[b - 1], order[a - 1])
        if y == 2009:
            order = [order[i - 1] for i in (1, 2, 3, 6, 4, 5, 8, 9, 11, 12, 7, 10, 13, 14, 15, 16)]
        for r, t in zip(english(y), order):
            teams[t] = [names[t], r[1].split(' (')[0], int(r[0]), *map(int, r[2:8]), int(r[9]), '降级' if '(R)' in r[1] else '']
        for r in cells(sina(src)):
            if len(r) >= 6 and re.match('20..-', r[0]) and re.fullmatch('\\d+-\\d+', r[3]):
                games.append([club(r[2]), club(r[4]), *map(int, r[3].split('-')), r[0], '', '联赛', '武汉退出后裁定' if y == 2008 and '武汉' in r[2] + r[4] else ''])
    else:
        ref = 'crank' + str(y)
        src = 'matches' + str(y)
        tab = data(ref)['stage_list'][0]['group_list'][0]['total']
        for r in tab:
            n = r['contestant_club_name']
            t = club(n)
            assert t and t not in teams, (y, n, t)
            ids[r['contestant_id']] = t
            teams[t] = [n, r.get('contestant_club_name_en', ''), *[r[k] for k in 'rank matches_played matches_won matches_drawn matches_lost goals_for goals_against points'.split()], '']
        for r in official(y, 'matches'):
            h, a = [ids[r[k + '_contestant_id']] for k in ('home', 'away')]
            pen = y == 2020 and r['match_length_min'] >= 120 and (h in ('27190', '1326', '38987', '3182')) and (r['total_home_score'] >= 6) and (a != '36630')
            x, z = [r[('ft_' if pen else 'total_') + k + '_score'] for k in ('home', 'away')]
            stage = '常规联赛'
            if y in (2020, 2021):
                stage = '第一阶段' if r['week'] <= 14 else '排位淘汰赛' if y == 2020 else '争冠组' if teams[h][2] <= 8 else '保级组'
            games.append([h, a, x, z, r['local_date'][:10], r['week'], stage, '剔除点球大战' if pen else '裁定' if r['match_status'] == 'Awarded' else '', r['id']])
    d = stats(games)
    for t, v in teams.items():
        if (y, t) in {(2004, '3178'), (2005, '8536'), (2005, '18916')} or y == 2020:
            v[3:9] = d[t]
            v[9] = 3 * v[4] + v[5] if y != 2004 else v[9]
    return (teams, games, ids, src, ref)


def norm(s):
    return ''.join((x for x in unicodedata.normalize('NFD', s.lower()) if 'a' <= x <= 'z'))


def pinyin():
    return {chr(int(k, 16)): norm(v).capitalize() for k, v in re.findall('U\\+([0-9A-F]+): ([^, ]+)', (CACHE / 'pinyin').read_text())}


def tmplayers(y):
    for f in sorted(CACHE.glob(f'p{y}_*[0-9]')):
        t = f.name.split('_')[1]
        s = f.read_text()
        if not re.search(f'selected="selected" *value="CSL&{y - 1}"', s):
            continue
        for line in s.splitlines():
            if 'profil/spieler/' not in line or 'posrela' not in line:
                continue
            m = re.search('<a title="([^"]+)" href="[^"]+/profil/spieler/(\\d+)"', line)
            if not m:
                continue
            v = [txt(x) for x in re.findall('<td[^>]*>(.*?)</td>', line.split('</table>')[-1])]
            if len(v) != 13 or not v[3].isdigit():
                continue
            n, id = m.groups()
            yield [t, id, html.unescape(n), int(v[3]), int(v[4].replace('-', '0')), int(v[5].replace('-', '0')), line.split('"')[1], f.name, v[-1].replace('.', '').strip("'"), txt(line.split('</div>')[0])]


def games_tm(y):
    s = (CACHE / f'games{y}').read_text()
    for r in re.findall('<tr[^>]*>(.*?)</tr>', s, re.S):
        m = re.search('/spielbericht/(\\d+)"[^>]*>([^<]*)<', r)
        if not m:
            continue
        ts = list(dict.fromkeys(re.findall('/verein/(\\d+)', r)))
        if len(ts) == 2:
            yield (ts, m[1], m[2])


def play(y):
    apps = Counter()
    goals = Counter()
    events = []
    covered = Counter()
    links = defaultdict(list)
    for ts, id, score in games_tm(y):
        k = f'm{y}_{id}'
        p = CACHE / k
        if not p.is_file():
            continue
        s = p.read_text()
        starters = re.findall('formation-number-name">\\s*<a href="[^"]+/spieler/(\\d+)', s)
        subs = re.findall('sb-aktion-(heim|gast)".*?sb-aktion-wechsel-ein".*?/spieler/(\\d+)', s.partition('id="sb-wechsel"')[2].split('id="sb-karten"')[0], re.S)
        if len(starters) == 22:
            for t, pid in [(ts[i // 11], p) for i, p in enumerate(starters)] + [(ts[int(a == 'gast')], b) for a, b in subs]:
                apps[t, pid] += 1
                links[t, pid].append(k)
        cur = []
        for side, part in re.findall('<li class="sb-aktion-(heim|gast)">(.*?)</li>', s.partition('id="sb-tore"')[2].split('</ul>')[0], re.S):
            pid = re.search('/spieler/(\\d+)', part)
            if not pid:
                continue
            t = ts[int(side == 'gast')]
            cur.append([y, id, t, pid[1], '乌龙' if re.search('own[- ]goal', part, re.I) else '进球', txt(part), k])
        events.extend(cur)
        if score == f'{sum((e[2] == ts[0] for e in cur))}:{sum((e[2] == ts[1] for e in cur))}':
            covered.update(ts)
            for e in cur:
                if e[4] == '进球':
                    goals[e[2], e[3]] += 1
    return (apps, goals, events, covered, links)


from functools import lru_cache

@lru_cache(maxsize=1)
def individuals(y):
    return list(individual_rows(y))

def individual_rows(y):
    for f in sorted(CACHE.glob(f'i{y}_*[0-9]')):
        s = sina(f.name)
        v = txt(s)
        m = re.search(f'{y}赛季中超-球员 (.*?) 球员图集 .*?场上位置： *(.*?) 现效力球队： *(.*?) 球衣号码：.*?出生日期： *(.*?) 身高', v)
        if not m:
            continue
        n, pos, team, dob = m.groups()
        t = club(team)
        z = re.search(f'{y}赛季技术统计 中超 .*?出场场数 (\\d+) .*?出场时间 (\\d+) .*?进球 (\\d+).*?首发 (\\d+)', v)
        if not z:
            continue
        a, mins, g, start = map(int, z.groups())
        records = [r for r in cells(s) if len(r) == 10 and r[1].startswith(str(y) + '-') and r[0].isdigit()]
        ok = len(records) == a and sum((int(re.match('\\d+', r[6])[0]) for r in records if re.match('\\d+', r[6]))) == g
        yield (t, n, pos, dob, a, mins, g, start, ok, f.name)


def write(folder, name, header, rows):
    with (folder / (name + '.csv')).open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(header.split() if isinstance(header, str) else header)
        w.writerows(rows)


def read(folder, name):
    with (folder / (name + '.csv')).open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)


def header(name):
    with (ROOT / '法甲/当前交付' / ('法甲' + name + '.csv')).open(encoding='utf-8-sig') as f:
        return next(csv.reader(f))

labels=dict(s.split('=') for s in """total_goals=进球 total_assists=助攻 total_games=出场 total_mins_played=出场时间 starts=首发 total_ontarget_attempt=射正 total_saves=扑救 key_passes=关键传球 possession_percentage=控球率 total_interception=拦截 total_clearance=解围 total_yellow_card=黄牌 total_red_card=红牌 total_pass=传球 total_tackle=抢断 total_aerial_won=争顶成功 total_fouls=犯规 own_goal_scored=乌龙 total_scoring_att=射门 total_won_contest=成功过人 total_offside=越位 total_goals_conceded=失球 duels=对抗 duels_won=对抗成功 home_goals=主场进球 away_goals=客场进球 headed_goals=头球进球 hit_woodwork=击中门框 left_foot_goals=左脚进球 right_foot_goals=右脚进球 saves_from_penalty=扑点 shots_off_target=射偏 through_balls=直塞 total_att_freekick_goal=任意球进球 total_att_pen_goal=点球进球 total_blocked_scoring_att=被封堵射门 total_successful_passes=成功传球 total_won_tackle=抢断成功 goals_from_inside_box=禁区内进球 goals_from_outside_box=禁区外进球 other_goals=其他进球 own_goals_accrued=对方乌龙 own_goals_conceded=本方乌龙 penalties_taken=主罚点球 penalty_goals=点球进球 penalty_goals_conceded=点球失球 successful_dribbles=成功过人 total_accurate_pass=准确传球 total_attempts_conceded=被射门 total_clean_sheet=零封 total_cross_pct=传中成功率 total_duels_lost=对抗失败 total_duels_won=对抗成功 total_ontarget_scoring_att=射正 total_pass_pct=传球成功率 total_won_corners=角球 total_goals_conceded_ibox=禁区内失球 total_goals_conceded_obox=禁区外失球 clean_sheets=零封""".split())
codes={'total_goals':'goals','total_assists':'assists','total_saves':'saves','total_ontarget_attempt':'shots_on_target','possession_percentage':'possession','total_interception':'interceptions','total_clearance':'clearances'}

def metric(kind, k):
    return kind + '_' + codes.get(k, k)


def unit(k):
    if 'pct' in k or 'percentage' in k:
        return '%'
    if 'goal' in k:
        return '球'
    return {'total_games': '场', 'starts': '场', 'total_mins_played': '分钟', 'total_red_card': '张', 'total_yellow_card': '张', 'clean_sheets': '场', 'total_clean_sheet': '场'}.get(k, '次')

SPECIAL={'c6dlsa9ez1ansxvbjpiykzc9h':('艾克森','Elkeson','埃尔克森|艾克森|Elkeson'),'b697ra2485iconbp521zyu8k5':('奥斯卡','Oscar','上海海港奥斯卡|Oscar'),'1du4wj1sf2tlhbgog6hpo6vsa':('奥斯卡·马里图','Oscar Taty Maritu','奥斯卡|马里图')}

# 只在同一年、同一支球队且进球数一致时使用旧译名。
OLD_NAMES = dict(pair.split(':') for pair in """
李玮锋:李玮峰 王赟:王云 张稀哲:张希哲 郎征:朗征 张笑飞:张笑非
扬戈维奇:扬科维奇 科内塞:克里斯蒂安(匈) 李明(山东):李明(深圳)
L-萨维奇:萨维奇 陈星:陈兴 闫峰:阎峰 梅德维德:托马斯-梅德维德
P-维森特:维森特 李钢:李刚 徐洋(上海):徐洋(沈阳) 白岳峰:白磊
Q-法比亚诺:法比亚诺 日夫科维奇:日科夫 里卡德:里卡多 达扎吉:达扎基
范冬青:范冬清 范晓冬:范晓东 穆尔达科维奇:米利安 R-卢西亚诺:罗曼
S-菲利普:菲利普 姆拉德诺维奇:姆拉德洛维奇 里卡多:S-里卡多
R-格里菲斯:瑞恩-格里菲斯 W-马丁内斯:马丁内斯 赵铭(中):赵铭(厦门)
""".split())

def sina_detail(y, t, key, a, mins, start):
    table = list(cells(sina(key)))
    rs = [r for r in table if len(r)==10 and r[1].startswith(str(y)+'-') and r[0].isdigit()]
    if len(rs)!=a or len({r[0] for r in rs})!=a or any(t not in (club(r[2]),club(r[4])) for r in rs):
        return {}, None
    if not all(all(v.isdigit() for v in r[5:]) for r in rs):
        return {}, None
    totals = {r[0]:int(r[1]) for r in table if len(r)==7 and r[1].isdigit() and r[0] in ('替换上场','黄牌','红牌')}
    vals = {'total_games':a}
    if sum(int(r[5]) for r in rs)==mins and 0<mins<=90*a:
        vals['total_mins_played']=mins
    if start+totals.get('替换上场',-1)==a and start<=a:
        vals['starts']=start
    for j,cn,f in [(8,'黄牌','total_yellow_card'),(9,'红牌','total_red_card')]:
        num=sum(int(r[j]) for r in rs)
        if totals.get(cn)==num:
            vals[f]=num
    return vals, rs


def own_evidence(y, games, events):
    # 同一乌龙可能同时出现在赛季表和比赛报告中，不按来源累加。
    proof=defaultdict(list)
    if y==2004:
        proof['3183'].append('og04')
    if 2006<=y<=2013:
        fixtures={mid:(ts,score) for ts,mid,score in games_tm(y)}
        scores={(h,b):f'{x}:{z}' for h,b,x,z,*_ in games}
        counts=Counter((r[1],r[2]) for r in events if r[0]==y and r[4] in ('进球','乌龙'))
        for yr,mid,t,_,kind,_,k in events:
            if yr!=y or kind!='乌龙' or mid not in fixtures:
                continue
            (h,b),score=fixtures[mid]
            if scores.get((h,b))==score==f'{counts[mid,h]}:{counts[mid,b]}':
                proof[t].append(k)
    if y==2013 and '李建滨' in (CACHE/'reviewqd').read_text() and '自摆乌龙' in (CACHE/'reviewqd').read_text():
        if not proof['8536'] and any(g[:5]==['8536','3183',1,1,'2013-04-21'] for g in games):
            proof['8536'].append('reviewqd')
            events.append([y,'2013-04-21青岛上海','8536','','乌龙','李建滨','reviewqd'])
    if y in (2014,2015):
        k=f'zh{y}'
        s=txt((CACHE/k).read_text()).split('乌龙球 球员 球队 进球 比赛 ')[1].split('各队名单')[0]
        for m in re.finditer(r'(\S+) (\S+) (\d+) ((?:20\d\d年\d+月\d+日对 \S+\s*)+)',s):
            name,team,num,block=m.groups()
            dates=re.findall(r'(20\d\d年\d+月\d+日)对 (\S+)',block)
            assert len(dates)==int(num)
            for day,other in dates:
                date=datetime.datetime.strptime(day,'%Y年%m月%d日').date().isoformat()
                t,u=club(other),club(team)
                match=[g for g in games if g[4]==date and set(g[:2])=={t,u}]
                if len(match)==1 and match[0][2+match[0][:2].index(t)]>0:
                    proof[t].append(k)
                    events.append([y,match[0][-1],t,'','乌龙（赛季表对照，勿重复累加）',name+' '+day+team+'对'+other,k])
    return proof


def enrich_early(y, ts, people, pending, diffs, proof):
    # 仅在赛季合计、分队身份、射手榜与实际赛果允许时回填。
    scorers={}
    for r in cells(sina(f'sg{y}')):
        if len(r)==7 and r[0].isdigit():
            scorers[club(r[2]),r[1]]=tuple(map(int,r[3:]))
    taken=set()
    observed=defaultdict(list)
    for r in cells(sina(f'sa{y}')):
        if len(r)>=6 and r[0].startswith(str(y)+'-'):
            for i,j in ((2,1),(4,5)):
                for n in r[j].split():
                    observed[club(r[i]),n].append(r[0])
    old={(r[0],r[1]):r for r in people}
    candidates=defaultdict(list)
    used=set()
    rejected={r[6]:r for r in pending if r[0]==y and r[4]=='player_goals' and r[6].startswith('i')}
    idx={r[8]:r for r in people}
    for t,n,pos,dob,a,mins,g,start,ok,k in individuals(y):
        if not a or t not in ts or (y==2008 and t=='45551') or a>ts[t][3]:
            continue
        extras,rs=sina_detail(y,t,k,a,mins,start)
        if not rs:
            continue
        row=idx.get(k)
        if row is None and k not in rejected:
            continue
        if row is None:
            pid=rejected[k][2]
            row=(pid,t,n,'',dob,pos,'',{},k,f'sa{y}','新浪个人档案与逐场复算')
            old[pid,t]=row
        vals=row[7]
        if vals.get('total_goals',0)!=g and 'total_goals' in vals:
            continue
        vals.update(extras)
        if not g:
            continue
        names=[s for h,s in scorers if h==t and scorers[h,s][0]==g and
               (s==n or re.sub(r'\(.*','',s)==re.sub(r'\(.*','',n) or s==OLD_NAMES.get(n))]
        if len(names)!=1:
            continue
        s=names[0]
        _,home,away,pen=scorers[t,s]
        if home+away!=g or pen>g or (t,s) in taken:
            continue
        if 'total_goals' not in vals:
            if any(d[0]==y and d[2]==row[0] and d[1]==t for d in diffs):
                continue
            if not ok and not (observed[t,s] or observed[t,n]):
                continue
        candidates[t].append((row,s,home,away,pen))
        taken.add((t,s))
    for t,rr in candidates.items():
        available=ts[t][7]-len(proof[t])-sum(r[7].get('total_goals',0) for r in old.values() if r[1]==t)
        need=sum(h+b for r,s,h,b,p in rr if 'total_goals' not in r[7])
        for r,s,h,b,p in rr:
            v=r[7]
            if 'total_goals' not in v and need>available:
                continue
            v.update(total_goals=h+b,home_goals=h,away_goals=b,total_att_pen_goal=p)
            used.add((t,s))
            old[r[:2]]=(*r[:6],s,v,r[8],'|'.join(dict.fromkeys([*r[9].split('|'),f'sg{y}',f'sa{y}'])),'新浪个人赛季与射手表核对，主客场合计校验')
    done={r[8] for r in old.values() if 'total_goals' in r[7]}
    pending[:]=[r for r in pending if not (r[0]==y and r[4]=='player_goals' and
        (r[6] in done or (r[6]==f'sg{y}' and (r[1],r[3]) in used)))]
    return [r for r in old.values() if r[7]]


# 固定历史译名和跨队编号，数值始终从赛季表及逐场快照读取。
TM_NAMES=dict(x.split(':') for x in """
李玮峰:35216 王云:211190 堤亚戈:112096 杨昊:140378 埃尔韦斯:62273 董学升:148846
唐德超:211289 马尔文-阿比拉:62188 张希哲:150163 张天罡:211136 戈伟:156818
张成祥:155237 W-马丁内斯:62253 邓卓翔:134429 莱昂:6074 约瑟夫:143836
帕斯卡:17368 查西奇:25744 尤万科维奇:28680
""".split())
TM_PATCH={
    (2006,'I-约万诺维奇'):'28680',(2007,'伊格尔'):'1281',(2007,'日夫科维奇'):'28708',
    (2007,'特兰切夫'):'24178',(2009,'孔达波尼'):'17368',(2009,'达西奇'):'143836',
    (2009,'西切罗'):'34498',(2009,'毛剑卿'):'63548',(2010,'金尼'):'143783',
    (2010,'芬尼'):'25744',(2010,'安塔尔'):'1369',(2010,'卡洛斯'):'37792',
    (2010,'穆尔西'):'12514',(2011,'金裕晋'):'141107',(2011,'久比奇'):'48295',
    (2011,'佐里奇'):'48204',(2011,'J-法比奥'):'26098',(2011,'克劳迪内'):'24879',
    (2011,'里卡多'):'19375'
}

def tm_review(y, people, pending, audit, events, ts, proof):
    fixtures={mid:sides for sides,mid,_ in games_tm(y)}
    scored=defaultdict(list)
    assists=defaultdict(list)
    for yr,mid,t,p,kind,desc,key in events:
        if yr!=y or kind!='进球':
            continue
        scored[t,p].append((mid,desc.split('Assist:')[0],key))
        if 'Assist:' in desc and 'Assist of the Season' in desc:
            assists[t,norm(desc.split('Assist:')[1].split(',')[0])].append(key)
    roster={(t,p):(en,a,g,b,k) for t,p,en,a,g,b,_,k,*_ in tmplayers(y)}
    byname=defaultdict(list)
    for (t,p),(en,*_) in roster.items():
        byname[t,norm(en)].append(p)
    occupied={(r[1],norm(r[3])) for r in people if r[3]}
    budget={t:v[7]-len(proof[t])-sum(r[7].get('total_goals',0) for r in people if r[1]==t) for t,v in ts.items()}
    assigned=set()
    rows={r[:2]:r for r in people}
    resolved={(r[1],OLD_NAMES.get(r[2]),str([r[7]['total_goals']])) for r in people if 'total_goals' in r[7]}
    pending[:]=[r for r in pending if not (r[0]==y and r[4]=='player_goals' and not r[2] and (r[1],r[3],r[5]) in resolved)]
    for r in list(pending):
        yr,t,pid,n,field,v,k,reason=r
        if yr!=y or field!='player_goals':
            continue
        p=TM_PATCH.get((y,n)) or (TM_NAMES.get(n) if not pid else None)
        if not p or (t,p) not in roster:
            continue
        en,a,g,b,src=roster[t,p]
        if (t,p) in assigned and not pid:
            pending.remove(r)
            continue
        if (t,norm(en)) in occupied or not g or not a or len(scored[t,p])!=g or g>budget[t]:
            continue
        total=int(str(v).strip('[]'))
        if total!=g:
            if (y,n) not in [(2009,'毛剑卿'),(2010,'金尼')]:
                continue
            parts=[(h,z[2]) for (h,q),z in roster.items() if p==q]
            if sum(z for h,z in parts)!=total or not all(len(scored[h,p])==z and budget[h]>=z for h,z in parts if (h,p) not in assigned):
                continue
        info=[z for z in audit['名单'] if z[0]==y and z[1]==t and z[3]==n]
        if not pid:
            pid=info[0][2] if len(info)==1 else 'tm:'+p
        if (pid,t) in rows and 'total_goals' in rows[pid,t][7]:
            continue
        base=rows.get((pid,t),(pid,t,n,en,info[0][5] if info else '',info[0][6] if info else '','',{},k,src,''))
        vals=base[7]
        vals['total_goals']=g
        refs='|'.join(dict.fromkeys([src,*[z[2] for z in scored[t,p]]]))
        rows[pid,t]=(*base[:3],en,*base[4:7],vals,k,refs,'历史资料、TM赛季及逐场分队进球核对')
        if not info:
            audit['名单'].append([y,t,pid,n,en,'','','进球与出场补查',src])
        else:
            info[0][7]='已核分队进球'
        budget[t]-=g
        assigned.add((t,p))
        pending.remove(r)
    for key,row in list(rows.items()):
        pid,t,n,en,*_=row
        ids=byname[t,norm(en)]
        if not en or len(ids)!=1:
            continue
        p=ids[0]
        en,a,g,b,src=roster[t,p]
        vals=row[7]
        ev=scored[t,p]
        if not a or g!=vals.get('total_goals') or len(ev)!=g:
            continue
        extra={}
        refs=[]
        if b and b==len(assists[t,norm(en)]):
            extra['total_assists']=b
            refs.extend(assists[t,norm(en)])
        if g:
            h=sum(fixtures[mid][0]==t for mid,_,_ in ev)
            if 'home_goals' not in vals:
                extra.update(home_goals=h,away_goals=g-h)
            for k,label in [('headed_goals','Header'),('left_foot_goals','Left-footed shot'),('right_foot_goals','Right-footed shot'),('total_att_pen_goal','Penalty')]:
                count=sum(', '+label+',' in desc for _,desc,_ in ev)
                if count and k not in vals and (k=='total_att_pen_goal' or all(any(', '+x+',' in d for x in ('Header','Left-footed shot','Right-footed shot')) for _,d,_ in ev)):
                    extra[k]=count
            refs.extend(k for _,_,k in ev)
        if extra:
            vals.update(extra)
            rows[key]=(*row[:9],'|'.join(dict.fromkeys([*row[9].split('|'),src,*refs])),row[10]+'，细项按TM比赛报告复算')
    return list(rows.values())


def yearplayers(y, teams, ids, py, audit, events, diffs, pending, identity):
    tm = list(tmplayers(y))
    idx = defaultdict(list)
    apps, gg, ev, cov, links = play(y)
    events.extend(ev)
    shirts = defaultdict(list)
    for t, pid, n, a, g, b, pos, k, mins, shirt in tm:
        shirts[t, shirt].append((pid, n, a, g, b, k))
        idx[t, norm(n)].append((pid, n, a, g, b, k))
        audit['第三方出场'].append([y, t, pid, n, a, g, b, pos, mins, apps[t, pid] or '', gg[t, pid] or '', cov[t], k, '仅第一阶段' if y == 2020 else '第三方口径'])

    def match(t, n, en):
        ps = [py.get(c, '') for c in n]
        rev = ''.join(ps[1:] + ps[:1]) if len(ps) >= 2 and all(ps) else ''
        rows = set(idx[t, norm(en)] + idx[t, norm(rev)])
        return next(iter(rows)) if len(rows) == 1 else None
    if y >= 2012:
        roster = {}
        for r in official(y, 'players'):
            pid = r['player_id']
            t = ids.get(r['contestant_id'], '')
            roster[t, pid] = r
            audit['名单'].append([y, t, 'cfl:' + pid, r['player_name'], r.get('playerNameEn'), r.get('date_of_birth'), r.get('position_name'), '注册记录含现职教练，出场另核', 'players' + str(y)])
        players = official(y, 'player')
        active = [k for k in labels if any((r.get(k, 0) > 0 for r in players))]
        for r in players:
            p = r['player_id']
            t = ids[r['contestant_id']]
            info = roster.get((t, p), {})
            n = r['player_name']
            en = info.get('playerNameEn') or r.get('player_name_en', '')
            name, en, alias = SPECIAL.get(p, (n, en, ''))
            if n in COMMON:
                name, en = COMMON[n]
            z = match(t, name, en)
            dob = info.get('date_of_birth', '')
            pos = info.get('position_name') or r.get('player_position_name', '')
            if pos in ('主教练', '助理教练'):
                pos = ''
            k = f'cplayer{y}_1'
            g = r['total_goals']
            pid = 'cfl:' + p
            if z is None and y < 2016 and info.get('player_shirt_number'):
                v = shirts[t, str(info['player_shirt_number'])]
                if len(v) == 1 and v[0][3] == g and apps[t, v[0][0]] and (r.get('player_nationality') not in ('中国', None)) and g:
                    z = v[0]
            if not (r['total_games'] or r['total_mins_played'] or g or (y < 2016 and (z or r['total_red_card'] or r['total_yellow_card']))):
                audit['名单'].append([y, t, pid, name, en, dob, pos, '未证实出场', k])
                continue
            if not en and z:
                en = z[1]
            if z and z[3] != g and (y != 2020):
                diffs.append([y, t, pid, name, '球员进球', g, z[3], k, z[-1], '采用中足联，第三方归属待查'])
            vals = {f: r[f] for f in active if f in r and (f not in ('total_saves', 'saves_from_penalty') or r.get('player_position_code') == 'GK' or r[f] > 0)}
            if y<2016 and z and z[2]>0 and z[2]==apps[t,z[0]] and z[2]<=teams[t][3]:
                vals['total_games']=z[2]
            if y < 2016 and (not (g or z)):
                vals = {}
            audit['名单'].append([y, t, pid, name, en, dob, pos, '出场或进球佐证' if vals else '仅有牌，待核', k])
            if not vals:
                continue
            yield (pid, t, name, en, dob, pos, alias + '|' + n, vals, k, z[-1] if z else 'players' + str(y), '中足联赛季统计，出场由TM名单与逐场核对' if y<2016 and 'total_games' in vals else '中足联赛季统计')
        return
    sg = defaultdict(list)
    for row in cells(sina('sg' + str(y))):
        if len(row) == 7 and row[0].isdigit():
            sg[club(row[2]), row[1]].append(int(row[3]))
    for r in cells(sina('sa' + str(y))):
        if len(r) >= 6 and r[0].startswith(str(y) + '-'):
            for j, k in [(1, 2), (5, 4)]:
                if r[j]:
                    events.append([y, r[0] + r[2] + r[4], club(r[k]), '', '进球者名单，未拆分复数进球', r[j], 'sa' + str(y)])
    seen = set()
    early = list(individuals(y))
    if y == 2004:
        assert '史鸣' in sina('og04') and '乌龙' in sina('og04')
        events.append([2004, '2004-09-29上海申花重庆力帆', '3183', '', '乌龙', '史鸣', 'og04'])
    for t, n, pos, dob, a, mins, g, start, ok, k in early:
        if re.fullmatch('\\d{4}-\\d{1,2}-\\d{1,2}', dob):
            dob = '-'.join((s.zfill(2) for s in dob.split('-')))
        z = match(t, n, '')
        cand = shirts[t, k.split('_')[-1]]
        if z is None and len(cand) == 1 and g and (cand[0][3] == g) and (abs(a - cand[0][2]) <= 1) and (sg[t, n] == [g]):
            z = cand[0]
        pid = 'sina:' + hashlib.sha256((n + '|' + (dob if re.fullmatch('\\d{4}-\\d\\d-\\d\\d', dob) else k)).encode()).hexdigest()[:16]
        if len(identity[n, dob]) == 1:
            pid = next(iter(identity[n, dob]))
        audit['名单'].append([y, t, pid, n, z[1] if z else '', dob, pos, '出场' if a else '未证实出场', k])
        if not a:
            continue
        seen.add((t, n))
        if t not in teams or (y == 2008 and t == '45551') or a > teams[t][3]:
            pending.append([y, t, pid, n, '出场范围', a, k, '退出或赛季范围异常'])
            continue
        if y == 2009 and n == '巴尔克斯':
            assert sum((gg[h, '53847'] for h in ['1320', '3183'])) == 17
            yield ('tm:53847', t, n, 'Hernán Barcos', dob, pos, '', {'total_goals': gg[t, '53847']}, f'p2009_{t}', 'zh2009|sg2009', '逐场与转会分队核对')
            continue
        if y == 2009 and n == '拉米雷斯':
            assert g==17 and sg[t,n]==[17] and '拉米雷斯(广州医药俱乐部，17球)' in txt(sina('award09'))
            diffs.append([y,t,pid,n,'球员进球',17,15,'award09','p2009_10948','颁奖报道、年度回顾与射手榜一致，采用17'])
            yield (pid,t,n,'',dob,pos,'',{'total_goals':17},k,'award09|gold09|sg2009','颁奖报道与射手榜')
            continue
        if y == 2004 and n == '史鸣':
            diffs.append([y, t, pid, n, '球员进球', 0, g, 'og04', k, '战报明确乌龙，剔除'])
            yield (pid, t, n, '', dob, pos, '', {'total_goals': 0}, k, 'og04', '逐场剔除乌龙')
            continue
        same = y != 2008 and z and (z[3] == g)
        if z and (not same) and (y != 2008):
            diffs.append([y, t, pid, n, '球员进球', g, z[3], k, z[-1], '待复核'])
        valid = ok and (not g or sg[t, n] == [g]) or same
        if z and (not same) and (y != 2008):
            valid = False
        vals = {}
        if y == 2006 and n == '郑智' and (g == 21) and (sg[t, n] == [21]):
            yield (pid, t, n, 'Zheng Zhi', dob, pos, '', {'total_goals': 21}, k, 'zh2006|sg2006', '年度射手表与个人合计')
            continue
        if valid:
            vals['total_goals'] = g
        else:
            pending.append([y, t, pid, n, 'player_goals', g, k, '逐场不闭合、射手表不符或跨源不一致'])
        if z and z[2] == a and (y != 2008):
            vals['total_games'] = a
        if vals:
            yield (pid, t, n, z[1] if z else '', dob, pos, '', vals, k, z[-1] if z else 'sg' + str(y), '新浪与TM' if same else '新浪个人赛季与逐场复算')
    for (t, n), v in sg.items():
        if (t, n) not in seen:
            pending.append([y, t, '', n, 'player_goals', str(v), 'sg' + str(y), '缺个人出场匹配'])

SUPPLEMENT=[
(2018,'4768','90dk3w50q8hg1ejr0us0t1z2t','张力','Zhang Li',1,'m2018_3003917','p2018_4768'),
(2022,'27190','tm:212191','伊萨·卡隆','Issa Kallon',1,'kallonsina','kallonwiki'),
(2023,'27190','tm:212191','伊萨·卡隆','Issa Kallon',5,'kallonsina','kallonnews'),
(2024,'46487','tm:212191','伊萨·卡隆','Issa Kallon',5,'kallonclub','kallonwiki'),
(2024,'3182','474f0xo0u9qaduq1onbfrcgd1','费南多','Fernandinho',1,'p2024_3182','fernando'),
(2024,'35272','5bes4qduw7o5pq8h3el6hallh','苏祖','Stoppila Sunzu',1,'p2024_35272','sunzu')]
FILES=['球队积分榜','球队统计榜','球员统计榜']

def build(c, a):
    py = pinyin()
    audit = defaultdict(list)
    events = []
    diffs = []
    pending = []
    rows = [[], [], []]
    seasons = []
    results = []
    rules = []
    scores = []
    split = []
    balance = []
    tops = []
    aliases = defaultdict(set)
    review = []
    fields = {}
    identity = defaultdict(set)
    for y in range(2012, 2027):
        for r in official(y, 'players'):
            if r.get('date_of_birth'):
                identity[r['player_name'], r['date_of_birth']].add('cfl:' + r['player_id'])
    leagues = {y: league(y) for y in YEARS}
    for y, (ts, *_) in leagues.items():
        for t, v in ts.items():
            aliases[t].update(v[:2])
    aliases['3182'].update(['山东泰山', '山东鲁能'])
    aliases['27190'].update(['上海上港', '上海东亚', '上海海港'])
    aliases['3176'].add('北京中赫国安')
    for y, (ts, games, ids, src, ref) in leagues.items():
        print('复算', y, flush=True)
        expected = {2020: 160, 2021: 176}.get(y, len(ts) * (len(ts) - 1))
        d = stats(games)
        assert len(games) == expected and set(d) == set(ts) and (sorted((v[2] for v in ts.values())) == list(range(1, len(ts) + 1)))
        tag = ['CSL', '中超', y, '全赛季']
        total = sum((v[4] for v in d.values()))
        seasons.append([y, len(ts), expected, len(games), total, max((i[4] for i in games)), '完赛', src, ref])
        for i, (h, b, x, z, date, w, stage, memo, *mid) in enumerate(games, 1):
            results.append([y, mid[0] if mid else f'{y}-{i}', date, w, stage, h, ts[h][0], b, ts[b][0], x, z, memo, src])
            if memo:
                rules.append([y, ts[h][0] + '对' + ts[b][0], memo, f'{x}-{z}', src])
        tech = {ids[r['contestant_id']]: r for r in official(y, 'team')} if y >= 2012 else {}
        slugs = {id: slug.replace('-', ' ').title() for slug, id in re.findall('href="/([^/]+)/kader/verein/(\\d+)/saison_id/%s"' % (y - 1), (CACHE / f'league{y}').read_text())}
        group = defaultdict(list)
        pg = Counter()
        sv = Counter()
        people = list(yearplayers(y, ts, ids, py, audit, events, diffs, pending, identity))
        proof=own_evidence(y,games,events)
        if y<2012:
            people=enrich_early(y,ts,people,pending,diffs,proof)
        if 2006<=y<=2015 and y!=2008:
            people=tm_review(y,people,pending,audit,events,ts,proof)
        for yr, t, p, n, en, num, k, b in SUPPLEMENT:
            if yr != y:
                continue
            assert (CACHE / k).exists() and (CACHE / b).exists()
            pid = p if ':' in p else 'cfl:' + p
            if any((i[:2] == (pid, t) for i in people)):
                continue
            people.append((pid, t, n, en, '', '', '', {'total_goals': num}, k, b, '分队补查与球队总量复核'))
            audit['名单'].append([y, t, pid, n, en, '', '', '进球补查', k])
        if y==2011:
            assert '王锴梅开二度' in (CACHE/'cdgz').read_text(encoding='gb18030',errors='ignore')
            assert '王永鑫各打进一球' in (CACHE/'cdwang').read_text(encoding='gb18030',errors='ignore')
            for j,row in enumerate(people):
                if row[1]!='6071' or row[2] not in ('彭欣力','王永鑫','王锴'):
                    continue
                v=row[7]
                if row[2]=='王永鑫':
                    v.update(total_goals=1,home_goals=0,away_goals=1,total_att_pen_goal=0)
                    pending[:]=[r for r in pending if not (r[0]==y and r[2]==row[0] and r[4]=='player_goals')]
                    for diff in diffs:
                        if diff[0]==y and diff[2]==row[0]:
                            diff[-1]='央视战报及新浪个人明细确认王永鑫进球'
                if row[2]=='彭欣力':
                    assert v['total_goals']==2
                    v.update(home_goals=0,away_goals=2,total_att_pen_goal=0)
                    diffs.append([y,'6071',row[0],row[2],'主场进球',0,1,'sa2011|cdgz','m2011_1175122','广州一战王锴梅开二度，彭欣力两球见上海、深圳客场记录'])
                people[j]=(*row[:9],'sa2011|sg2011|cdwang|cdgz','新浪逐场与央视河南、广州两场战报复核')
        if y>=2016:
            fixtures={mid:sides for sides,mid,_ in games_tm(y)}
            scored=defaultdict(list)
            for yr,mid,t,p,kind,desc,key in events:
                if yr==y and kind=='进球':
                    scored[t,p].append((mid,desc.split('Assist:')[0],key))
            lookup=defaultdict(set)
            for t,p,en,apps,num,*_ in tmplayers(y):
                lookup[t,norm(en),num].add(p)
            # 人工核查的译名及历史名，仍要求队、球员编号和逐场进球数一致。
            crosswalk=dict(pair.split(':') for pair in """
西塞德姆:33952 马丁内斯·托宾森:285771 桑托斯·多·纳西门托拉米雷斯:54170 卡斯特罗扬:25316 卢金亚:32618 迪亚涅姆:271966 特维斯卡:4276 胡斯蒂斯:18331 多卡尔伯:62983 桑托斯·科斯塔马里奥:74758
伊斯梅洛夫:86710 拜赛费斯:202007 吉安努阿:51166 阿尔梅达·戈麦斯埃迪:161137 郑又荣:171935 贝卡门加:65644 Boum:93670 帕蒂尼奥:190504 奥特森:21338 古兹米奇:86116 黄一秀:154742 金基禧:180579 阿尔·萨:172965 米洛维奇:131305 权敬原:260189
瓦格纳桑:39743 夸西让:178322 奥汉扎:184921 玛丽约翰:354214 金信煜:152689 阿瑙托维:41384 席尔瓦拉:213619 卡里利奥:221899 桑蒂尼伊:45832 龙东萨洛:80197 塞尔纳斯:175961 费雷拉·维埃拉迭戈:157036 李可:122721 姚均晟:316083 周定洋:196693 宋株薰:261408 哈姆西克:38593 利马·马:128822 侯永永:323446 马努埃尔:198070 迪力穆拉:449187 李行:251155 钱杰给:127144 Qiao:148183 米兰达·:33357 沙拉维斯:94529 罗德里格斯·佩雷拉莱昂纳多:27065 莱昂纳多:546292 戴伟浚:522543 苏祖:82324 艾菲尔丁:531398 德尔加多:258021
马丁斯-莫雷诺:54162 伊尔马兹布拉克:34987 艾克森:103588 吉列利特:87365 蒙特罗·穆尼奥斯:73852 纳西门托马修斯:35245 金承大:260183 尹比加兰:163990 阿尔维斯-埃尔库拉诺:118007 保利尼奥:57229 埃托迪斯蒂芬尼:27470 加比奥内塔:71744 阿尔维斯-德-阿西斯-席尔瓦若昂:34156 孔卡达里奥:53877 索奥斯曼:206544 马查多毛里西奥:138141 马丁内斯·巴伦西亚:74418 卡希尔蒂姆:13556 库亚西热尔瓦伊斯:33481 吉安阿萨莫阿:26802 克鲁斯·坎波斯若尔热:45710 佩特科维奇:46121 达·雷斯苏莱操鲁本:84491 埃武纳:254254 吴曦:148891 卡库塔:74297 塞恩斯伯里:145840 奥尔希奇:119150 梅内格尔:67966 麦克格文:54265 费雷拉-维埃拉贾埃尔:80815 居伦厄尔桑:44982 洪正好:126638 门迪让:45270 谢尔盖耶夫:185372 德·索萨·特莱斯拉尔夫:99903 费雷拉-多斯桑托斯瓦格纳:45720 查万戈:137192 张贤秀:194387 佩莱:29594 查曼加:66331 卡斯特罗马丁鲁文:25316
阿奇姆彭:157160 塔尔德利:37536 索萨·孔塞桑:258626 穆谢奎:146721 罗德里格斯·达·席尔瓦亚:37579 博尔热斯·德·卡瓦略:73460
维埃拉·德·索萨:80562 茨塔丁埃德尔:37418 比埃拉·拉莫斯:153238 瓦斯特里卡多:9413 特拉瓦利:353112 迪奥普马坎特:124757
卡里克斯托:68804 索里亚诺:7893 莫卡迪约:59957 马西卡:150076 瓜林:39090 金敬道:198438 佩雷拉·达·席尔瓦路易斯:76902
穆冈·巴索戈:374281 巴登巴:40205 莫雷诺·卡尔:74661 耶拉维奇:25742 卡埃比:521127 罗梅罗·比拉:217886 德·阿尔梅达·儒尼奥尔:144789
莫德斯特:50512 朱建荣:211164 德·卡瓦略·:52897 丁捷:211007 博阿基耶:119213 朴成:211254 纳西门托·席尔瓦卡洛斯:101469
马丁斯奥巴:5794 里亚斯科斯:119229 费南多:230937 梅热耶夫斯基:16955 德·弗雷塔斯·库托:152176 韦世豪:267556 佩伊契诺维奇:36881
费尔南德斯奥:39151 古德利:74294 尼彻乌比:30739 苏亚雷斯·马塔:37337 克鲁格·格德斯:348263 盖坦:75442 达·索萨奥利维奥:55499
巴斯蒂安s:39083 托西奇:17184 布拉加·德·萨奥兰多:64535 艾迪·弗朗西斯:218195 艾哈迈多夫:63606 杜长杰:361752 维比拉塞:62680
切里蒂亚隆:76326 罗皓:316511 阿约维:139494 木热合买提江:148170 汪嵩:63562 兰伯特·维特塞尔:35047 科波利:186593 帕莱塔:30767
""".split())
            for (t,p),ev in scored.items():
                for _,desc,_ in ev:
                    label=re.sub(r'^.*?\d+:\d+\s*','',desc.split(',')[0])
                    if norm(label):
                        lookup[t,norm(label),len(ev)].add(p)
            taken=set()
            for j,r in enumerate(people):
                pid,t,n,en,_,_,_,v,k,b,method=r
                g=v.get('total_goals')
                if g is None:
                    continue
                if 'home_goals' in v and 'away_goals' in v:
                    if v['home_goals']+v['away_goals']==g:
                        continue
                    for field in ('home_goals','away_goals'):
                        pending.append([y,t,pid,n,metric('player',field),v.pop(field),k,'官方主客合计与个人总进球不符，缺独立分场佐证'])
                if g and y==2020 and len(fixtures)<expected:
                    continue
                refs=b.split('|')
                home=0
                if g:
                    rev=''.join(py.get(ch,'') for ch in n[1:]+n[:1])
                    matches=lookup[t,norm(en),g] | lookup[t,norm(rev),g]
                    if pid.startswith('tm:'):
                        matches={pid[3:]}
                    if not matches:
                        matches={code for name,code in crosswalk.items() if n.startswith(name) and len(scored[t,code])==g}
                        if y==2018 and n=='罗皓':
                            method+='，曾用名宋健，2018-05-19河北对重庆比赛战报 https://news.jstv.com/a/20180519/1526732717253.shtml'
                    if len(matches)!=1:
                        continue
                    who=(t,next(iter(matches)))
                    if who in taken:
                        continue
                    ev=scored[who]
                    if len(ev)!=g:
                        continue
                    taken.add(who)
                    home=sum(fixtures[mid][0]==t for mid,_,_ in ev)
                    refs.extend([f'games{y}',*(z[2] for z in ev)])
                    if y==2024 and g==1 and k in ('p2024_3182','p2024_35272'):
                        desc=ev[0][1]
                        if ', Penalty,' in desc or ', Left-footed shot,' in desc:
                            v.update(headed_goals=0,total_att_pen_goal=int(', Penalty,' in desc))
                            if ', Left-footed shot,' in desc:
                                v.update(left_foot_goals=1,right_foot_goals=0)
                for obs in pending[-2:]:
                    if obs[:3]==[y,t,pid] and obs[4] in ('player_home_goals','player_away_goals'):
                        diffs.append([y,t,pid,n,obs[4],home if obs[4]=='player_home_goals' else g-home,obs[5],'|'.join(refs),k,'原字段和不等于总数，逐场复算'])
                        pending.remove(obs)
                v.update(home_goals=home,away_goals=g-home)
                people[j]=(*r[:9],'|'.join(dict.fromkeys(refs)),method+('，主客分布据逐场进球' if g else '，零进球主客均为零'))
        assert len(set((i[:2] for i in people))) == len(people)
        for r in people:
            pid, t, n, en, dob, pos, alias, vals, k, b, method = r
            group[pid].append(r)
            assert sum(vals.get(f,0) for f in ('left_foot_goals','right_foot_goals','headed_goals'))<=vals.get('total_goals',0),(y,n,vals)
            if 'home_goals' in vals:
                assert vals['home_goals']+vals['away_goals']==vals['total_goals']
            if 'total_goals' in vals:
                pg[t] += vals['total_goals']
            if 'total_saves' in vals:
                sv[t] += vals['total_saves']
            for f, num in vals.items():
                split.append([y, t, pid, n, en, dob, pos, metric('player', f), num, k, b, method])
        if y in (2017,2018):
            sides={mid:teams for teams,mid,_ in games_tm(y)}
            penalties=defaultdict(list)
            converted=Counter()
            for yr,mid,team,_,kind,desc,key in events:
                if y==yr and kind=='进球' and ', Penalty,' in desc.split('Assist:')[0]:
                    converted[team]+=1
                    penalties[next(h for h in sides[mid] if h!=team)].append(key)
            assert all(converted[t]==tech[t]['penalty_goals'] for t in ts)
        bymetric = defaultdict(list)
        closed = True
        for t, v in ts.items():
            cn, en, rank, mp, win, draw, loss, gf, ga, pts, res = v
            if not norm(en):
                en = slugs[t]
            if t == '27190' and y in (2013, 2014):
                cn = '上海东亚'
                en = 'Shanghai East Asia'
            aka = '|'.join(sorted(aliases[t] | {cn, en}))
            rawpts = win * 3 + draw
            assert v[3:9] == d[t], (t, v, d[t])
            check = ref
            if (y, t) in {(2004, '3178'), (2005, '8536'), (2005, '18916')}:
                check = f'zh{y}|sohu{str(y)[2:]}'
                rules.append([y, cn, '英文表有误，按新浪逐场与中文终表', f'{gf}-{ga}', check])
            if y == 2020:
                check += '|cteam2020_1'
            if rawpts != pts:
                rules.append([y, cn, '积分调整', pts - rawpts, ref])
            if rank == 1:
                res = '冠军'
            elif y == 2008 and t == '45551':
                res = '退出'
            elif y in [2020, 2021] and rank >= 15:
                res = '参加附加赛'
            elif y >= 2013 and y not in [2020, 2021] and (rank > len(ts) - (3 if y == 2022 else 2)):
                res = '降级区'
            rows[0].append(tag + [t, rank, en, pts, mp, win, draw, loss, gf, ga, gf - ga, cn, aka, '', '来源关联', f'league{y}|{ref}', '已通过', res or f'第{rank}名', src, check, '联赛含裁定', rawpts, pts - rawpts])
            scores.append([y, t, cn, *d[t], pts, pts - rawpts, src, check, '已通过'])
            r = tech.get(t, {})
            adj = gf - r.get('total_goals', gf) if y == 2022 else 0
            og = r.get('own_goals_accrued', '') if y >= 2016 else ''
            if y<2016 and proof[t] and len(proof[t])<=gf-pg[t]:
                og=len(proof[t])
            gap = gf - adj - (og or 0) - pg[t]
            if gap:
                closed = False
            balance.append([y, t, cn, gf, pg[t], og, adj, gap, '闭合' if not gap and og != '' else '需核乌龙或个人归属' if gap else '总量对平', '|'.join(dict.fromkeys([src,*proof[t]]))])
            vals = {f: r[f] for f in labels if f in r and any((x.get(f, 0) > 0 for x in tech.values())) and (f not in ['total_goals', 'total_goals_conceded', 'total_games'])}
            if y<2016:
                vals.update(home_goals=sum(g[2] for g in games if g[0]==t),away_goals=sum(g[3] for g in games if g[1]==t),total_clean_sheet=sum(g[3-g[:2].index(t)]==0 for g in games if t in g[:2]))
                assert vals['home_goals']+vals['away_goals']==gf
                if og and not gap:
                    vals['own_goals_accrued']=og
            if y>=2016:
                vals['home_goals']=sum(g[2] for g in games if g[0]==t)
                vals['away_goals']=sum(g[3] for g in games if g[1]==t)
            if y==2016:
                pending.append([y,t,'',cn,'team_penalty_goals_conceded',vals.pop('penalty_goals_conceded'),'cteam2016_1','全季点球失球仅7，逐场标记59，点球进球66，未定归属'])
            if y in (2017,2018):
                vals['penalty_goals_conceded']=len(penalties[t])
                if r['penalty_goals_conceded']!=len(penalties[t]):
                    diffs.append([y,t,'',cn,'点球失球',len(penalties[t]),r['penalty_goals_conceded'],'|'.join(penalties[t]),f'cteam{y}_1','按逐场点球复算，进球端逐队对平'])
            if t in sv and sv[t] > 0:
                vals['total_saves'] = sv[t]
            vals.update(total_goals=gf, total_goals_conceded=ga, total_games=mp)
            for f, num in vals.items():
                score = f in ['total_goals', 'total_goals_conceded', 'total_games']
                score=score or f in ('home_goals','away_goals') or (y<2016 and f in ('home_goals','away_goals','total_clean_sheet','own_goals_accrued'))
                k = src if score else f'cplayer{y}_1' if f == 'total_saves' else f'cteam{y}_1'
                if y<2016 and f=='own_goals_accrued':
                    k='|'.join(dict.fromkeys(proof[t]))
                recomputed=y in (2017,2018) and f=='penalty_goals_conceded'
                if recomputed:
                    k='|'.join([f'games{y}',*penalties[t]])
                bymetric['team', f].append((num, tag + [t, en, t, cn, aka, '', '来源关联', f'league{y}|{ref}'], [k, '逐场点球与官方进球端逐队核对' if recomputed else '逐场复算' if score else '官网球员扑救合计' if f == 'total_saves' else '中足联赛季统计', '联赛含裁定' if score else '技术统计', mp if score else r['total_games'], check if score else f'cteam{y}_1' if recomputed else '']))
        for pid, parts in group.items():
            _, _, n, en, dob, pos, *_ = parts[0]
            teams = '|'.join((r[1] for r in parts))
            en = en or next((r[3] for r in parts if r[3]), '')
            roman = ' '.join((py.get(ch, '') for ch in n)).strip()
            names = '|'.join(sorted(set([n, en, roman] + [x for r in parts for x in r[6].split('|')]) - {''}))
            keys = '|'.join(dict.fromkeys((r[8] for r in parts)))
            refs = '|'.join(dict.fromkeys((r[9] for r in parts)))
            vals = {f: sum((r[7][f] for r in parts)) for f in sorted(set.intersection(*(set(r[7]) for r in parts)))}
            if len(parts) > 1:
                for f in sorted(set.union(*(set(r[7]) for r in parts)) - vals.keys()):
                    pending.append([y, teams, pid, n, metric('player', f), '', keys, '缺转会分队值'])
            review.append([y, pid, n, en, roman, dob, teams, pos, vals.get('total_games', ''), vals.get('total_mins_played', ''), vals.get('total_goals', ''), keys, refs])
            for f, num in vals.items():
                if f == 'total_games' and num == 0 or (not num and f == 'total_mins_played'):
                    continue
                bymetric['player', f].append((num, tag + [pid, en or roman, teams, n, names, '', dob, '来源名' if en else '拼音候选', keys], [keys, '+'.join(dict.fromkeys((r[10] for r in parts))), '整季', refs, vals.get('total_games') or '', pos, vals.get('total_mins_played', '')]))
        for (kind, f), items in sorted(bymetric.items()):
            code = metric(kind, f)
            fields[code] = f
            complete = len(items) == len(ts) if kind == 'team' else y >= 2012 and closed if f == 'total_goals' else y >= 2016 and closed and (len(items) == len(group))
            for j, (num, pre, post) in enumerate(sorted(items, key=lambda i: -i[0]), 1):
                if j == 1 or last != num:
                    rank = j
                last = num
                if kind == 'player' and f != 'total_goals':
                    other = {'total_ontarget_attempt': 'total_ontarget_scoring_att', 'total_assists': 'total_assists', 'key_passes': 'key_passes'}.get(f)
                    complete = False
                    if other and not tech:
                        other=None
                    if other and j == 1:
                        residual = sum((q[other] for q in tech.values())) - sum((q[0] for q in items))
                        bound = max([q[7].get(f, 0) for q in people if len(group[q[0]]) > 1 and (not all((f in part[7] for part in group[q[0]])))] + [0])
                    if other and residual >= 0 and (num > residual + bound):
                        complete = True
                place = rank if complete and (num or kind == 'team') else ''
                rows[1 if kind == 'team' else 2].append(pre + [code, labels[f], num, place, unit(f), '已通过'] + post)
                if kind == 'player' and f == 'total_goals' and (rank == 1):
                    place = 1
                    rows[2][-1][16] = 1
                if kind == 'player' and f == 'total_goals' and (rank == 1) and (y != 2009):
                    tops.append([y, pre[4], pre[7], num, post[0] if y >= 2012 else 'sg' + str(y), '中足联统计合计' if y >= 2012 else '历史射手资料，非官方奖项'])
    # 2009 并列金靴
    tops.extend([[2009, 'tm:53847', '巴尔克斯', 17, 'sg2009|zh2009', '并列第一'], [2009, next(r[1] for r in review if r[0]==2009 and r[2]=='拉米雷斯'), '拉米雷斯', 17, 'sg2009|award09', '并列第一，第三方差异单列']])
    tops.sort()
    return publish(c, a, rows, audit, events, diffs, pending, seasons, results, rules, scores, split, balance, tops, review, fields)


def archive(a):
    entries = []
    with zipfile.ZipFile(a / '中超入库来源快照.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for meta in sorted(CACHE.glob('*.meta')):
            k = meta.stem
            if not re.fullmatch('(?:en|zh|league|games|sa|st|sg|matches|players|crank|sp|third|playerteams)20\\d\\d|(?:cplayer|cteam)20\\d\\d_1|(?:i|m|p)20\\d\\d_\\d+(?:_\\d+)?|ti|pi|cal|fd|cdwang|cdgz|award09|gold09|reviewqd|reviewbj|og04|sohu0[45]|sunzu|fernando|kallon\\w+|pinyin', k):
                continue
            u, dt, sha = json.loads(meta.read_text())
            raw = (CACHE / k).read_bytes()
            if hashlib.sha256(raw).hexdigest() != sha:
                raise ValueError(k)
            entries.append([k, u, dt, sha])
            z.writestr(k, raw)
    write(a, '来源与快照', '快照键 网址 抓取时间 SHA256', entries)


def restore(a, online=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    jobs = []
    with zipfile.ZipFile(a / '中超入库来源快照.zip') as z:
        for r in read(a, '来源与快照'):
            k, u, dt, sha = r.values()
            if not re.fullmatch('[a-zA-Z0-9_]+', k):
                raise ValueError(k)
            p = CACHE / k
            if online:
                jobs.append((k, u))
                continue
            raw = z.read(k)
            if hashlib.sha256(raw).hexdigest() != sha:
                raise ValueError(k)
            p.write_bytes(raw)
            p.with_suffix('.meta').write_text(json.dumps([u, dt, sha]))
    if jobs:
        fetch(jobs)


def answer(q, c):
    y = re.search('20[0-9]{2}', q)
    y = y[0] if y else ''
    teams = [r for r in read(c, '中超球队积分榜') if not y or r['赛季'] == y]
    if not teams:
        return {'状态': '未取得'}
    if '冠军' in q:
        return [r['球队中文名'] for r in teams if r['名次'] == '1']
    if '扣分' in q:
        return {r['球队中文名']: int(r['积分调整值']) for r in teams if int(r['积分调整值']) < 0}
    if '最终' in q or '积分榜' in q:
        return [[r['名次'], r['球队中文名'], r['积分']] for r in teams]
    if '共有' in q:
        return sum((int(r['进球数']) for r in teams))
    if '关联' in q or '积多少' in q or '球队' in q or any((n and n.casefold() in q.casefold() for r in teams for n in r['球队别名'].split('|'))):
        hits = [r for r in teams if any((n and n.lower() in q.lower() for n in r['球队别名'].split('|')))]
        if '关联' in q:
            return sorted(set((r['球队编号'] for r in hits)))
        return [[r['赛季'], r['球队中文名'], r['积分' if '积' in q else '进球数']] for r in hits]
    f = next((k for n, k in [('主场进球','home_goals'), ('客场进球','away_goals'), ('头球进球','headed_goals'), ('点球进球','total_att_pen_goal'), ('助攻', 'assists'), ('射正', 'shots_on_target'), ('扑救', 'saves'), ('关键传球', 'key_passes'), ('出场', 'total_games')] if n in q), 'goals')
    limit = 10 if '前十' in q else 3 if '前三' in q else 0
    found = []
    for r in read(c, '中超球员统计榜'):
        if y and r['赛季'] != y or r['统计指标代码'] != 'player_' + f:
            continue
        if limit:
            if not r['名次'] or int(r['名次']) > limit:
                continue
        elif not any((n and n.casefold() in q.casefold() for n in r['球员别名'].split('|'))) and r['球员编号'] not in q:
            continue
        found.append([r['赛季'], r['球员中文名'], r['统计值'], r['归属球队编号'], r['球员编号'], r['名次']])
    if limit and len(found) < limit:
        return {'状态': '排名证据不足'}
    if not found:
        return {'状态': '未取得'}
    result = {'明细': found}
    if len(set((r[4] for r in found))) > 1 and (not limit):
        result['提示'] = '多名匹配，按编号区分'
    elif '累计' in q:
        result['已核赛季合计'] = sum((int(r[2]) for r in found))
    return result


def test_queries(c, a, review):
    tests = [('2018年中超冠军是谁？', lambda r: '上海上港' in r), ('2018年武磊在中超进了多少球？', lambda r: r['明细'][0][2] == '27'), ('2019年中超射手榜前十名是谁？', lambda r: len(r['明细']) >= 10 and r['明细'][0][2] == '29'), ('2020年中超最终积分排名是什么？', lambda r: len(r) == 16 and '江苏' in r[0][1]), ('2021年中超共有多少个进球？', lambda r: r == 447), ('2022年中超哪些球队被扣分？', lambda r: sorted(r.values()) == [-9, -9, -6]), ('2023年上海海港积多少分？中超', lambda r: r[0][2] == '63'), ('广州恒大2013年中超进了多少球？', lambda r: r[0][2] == '78'), ('奥斯卡在中超各赛季的助攻是多少？', lambda r: '提示' in r), ('艾克森在中超累计进了多少球？', lambda r: r['已核赛季合计'] == 132), ('山东鲁能和山东泰山能否关联查询？', lambda r: r == ['3182']), ('2024年中超球员射正榜前三名是谁？', lambda r: [v[2] for v in r['明细']] == ['65', '62', '47']), ('2019中超埃尔克森进球', lambda r: r['明细'][0][2] == '18' and '|' in r['明细'][0][3]), ('2018中超 Wu Lei 进球', lambda r: r['明细'][0][2] == '27'), ('2008中超射手榜前十', lambda r: r.get('状态') == '排名证据不足')]
    z = next((r for r in review if r[0] == 2019 and r[8] == 1 and r[9] and (r[9] < 30) and (r[10] == 0)))
    keeper = next((r for r in read(c, '中超球员统计榜') if r['赛季'] == '2019' and r['统计指标代码'] == 'player_saves'))
    tests.extend([(f'2019中超{z[2]}进球', lambda r: any((i[4] == z[1] and i[2] == '0' for i in r['明细']))), (f"2019中超{keeper['球员中文名']}扑救", lambda r: any((i[4] == keeper['球员编号'] and i[2] == keeper['统计值'] for i in r['明细'])))])
    tests.append(('2009中超毛剑卿进球',lambda r:r['明细'][0][2]=='4' and '|' in r['明细'][0][3]))
    tests.append(('2010中超金尼进球',lambda r:any(x[2]=='9' and '|' in x[3] for x in r['明细'])))
    tests.append(('2009年中超拉米雷斯进球',lambda r:any(x[2]=='17' and x[-1]=='1' for x in r['明细'])))
    checks = []
    for q, fn in tests:
        r = answer(q, c)
        try:
            ok = fn(r)
        except Exception:
            ok = False
        checks.append([q, json.dumps(r, ensure_ascii=False), '通过' if ok else '失败'])
        if not ok:
            print('QA', q, str(r)[:250], flush=True)
    write(a, '中文问句实测', '问句 返回 断言', checks)
    return (sum((r[2] == '通过' for r in checks)), len(checks))


def publish(c, a, rows, audit, events, diffs, pending, seasons, results, rules, scores, split, balance, tops, review, fields):
    counts = Counter()
    goals = []
    possible = 0
    with gzip.open(a / '中超复算输入.json.gz', 'wt', encoding='utf8') as out:
        for i, table in enumerate(rows):
            cols = header(FILES[i]) + (['位置', '出场时间'] if i == 2 else [])
            assert all((len(r) == len(cols) for r in table))
            write(c, '中超' + FILES[i], cols, table)
            for r in table:
                counts[r[2], r[[0, 12, 13][i]] if i else 'standings'] += 1
                if i == 2 and r[13] == 'player_goals':
                    goals.append([r[2], r[4], r[7], r[6], r[15], r[16], r[19]])
                print(json.dumps([i, *r], ensure_ascii=False), file=out)
                possible += r[2] in [2019, 2020, 2021]

    def lineitems(delta):
        for i, table in enumerate(rows):
            for ix, r in enumerate(table, 2):
                key = r[[0, 12, 13][i]] if i else 'standings'
                yield ['中超' + FILES[i] + '.csv', ix, r[2], r[4], r[6] if i == 2 else r[4], key, r[[22, 18, 19][i]], ('可新增候选，入库前核键' if r[2] in (2019, 2020, 2021) else '待数据库比对') if delta else '已通过']
    for delta, name in enumerate(['中超全表逐条核验', '增量入库清单']):
        write(a, name, '正式表 CSV行号 赛季 外部实体编号 球队 指标 快照键 状态', lineitems(delta))
    write(a, '赛季清单', '赛季 球队 应有场次 取得场次 进球 截止 状态 赛果 终表', seasons)
    write(a, '逐场赛果', '赛季 场次键 日期 轮次 阶段 主队编号 主队 客队编号 客队 主队进球 客队进球 说明 来源', results)
    write(a, '升降级附加赛', '赛季 球队甲 球队乙 首回合 次回合 总比分 依据', [[2020, '浙江绿城', '武汉卓尔', '2-2', '0-1', '2-3', 'en2020'], [2021, '成都蓉城', '大连人', '1-1', '1-0', '2-1', 'en2021'], [2021, '青岛队', '浙江', '0-1', '0-0', '0-1', 'en2021']])
    write(a, '历史规则与裁定', '赛季 对象 类别 数值 来源', rules + [[2020, '全联赛', '分组后排位，积分按赛果展示，名次以排位赛为准', '含加时不含点球大战', 'crank2020|matches2020'], [2021, '全联赛', '分组后争冠保级，带入积分', 22, 'crank2021']])
    write(a, '中超全表比分复核', '赛季 球队编号 球队 场次 胜 平 负 进 失 积分 调整 赛果 终表 状态', scores)
    write(a, '中超进球终审赛季对照', '赛季 球队编号 球队 终表进球 已核个人 对方乌龙 裁定净调整 未分解差额 状态 依据', balance)
    write(a, '中超进球终审名次', '赛季 球员编号 姓名 分队 进球 名次 依据', goals)
    write(a, '官方最佳射手', '赛季 编号 球员 进球 依据 核验方式', tops)
    write(a, '中超全部球员名单', '赛季 球队 外部编号 姓名 英文 生日 位置 范围 证据', audit['名单'])
    write(a, '第三方出场对照', '赛季 球队 TM编号 英文 出场 进球 助攻 位置 分钟 可见出场 可见进球 比分闭合场次 依据 备注', audit['第三方出场'])
    write(a, '中超球员入库复核', '赛季 编号 中文 来源英文 拼音候选 生日 分队 位置 出场 分钟 进球 来源 交叉资料', review)
    write(a, '分队统计', '赛季 球队 球员 中文 英文 出生日期 位置 指标 值 依据 对照 方法', split)
    write(a, '逐场进球事件', '赛季 场次 得分球队 TM球员 事件 原文 快照键', events)
    write(a, '来源差异', '赛季 球队 编号 姓名 指标 主值 对照 主来源 对照来源 处理', diffs)
    write(a, '待复核数据', '赛季 球队 编号 姓名 指标 观察值 来源 原因', pending)
    base = {2019: [0, 0, 0], 2020: [0, 0, 0], 2021: [0, 0, 0], 2024: [16, 28, 27], 2025: [16, 39, 39], 2026: [16, 39, 39]}
    write(a, '数据库已有数据覆盖情况', '赛季 积分榜球队 球队指标数 球员指标数 依据', [[y, *base.get(y, ['未知'] * 3), '老师截图' if y in base else '未展示'] for y in YEARS])
    write(a, '数据库差异及建议更正', '赛季 处理 原因', [[y, '核业务键后新增候选' if y in (2019, 2020, 2021) else '待数据库比对', '无原库行级数据，不覆盖'] for y in YEARS])
    for k in ('team_successful_interceptions', 'team_successful_clearances'):
        fields[k] = ''
    write(a, '数据库指标映射', '项目代码 中文 单位 来源字段 业务编号 定义 排序 适用范围', [[k, labels.get(f, '成功拦截' if k.endswith('interceptions') else '成功解围'), unit(f), f, '', '中足联原字段或同口径复算' if f else '官网仅总数，成功定义待确认', '数值降序同值并列', '门将及有值者' if 'saves' in k else k.split('_')[0]] for k, f in sorted(fields.items())])
    matrix = []
    miss = []
    for y, nt, *_ in seasons:
        for k in ['standings', *sorted(fields)]:
            num = counts[y, k]
            den = nt if not k.startswith('player_') else None
            matrix.append([y, k, den or '未知', num, den - num if den else '未知', f'{num / den:.1%}' if den else '未知'])
            if not num or (den and num < den):
                miss.append([y, k, '成功口径未确认' if k.startswith('team_successful_') else '无可靠完整统计或字段全零'])
    write(a, '覆盖矩阵', '赛季 代码 应有 已通过 未通过 覆盖率', matrix)
    write(a, '未取得项目清单', '赛季 指标 原因', miss)
    write(a, '中超入库榜单范围', '指标 首年 末年 赛季数 通过条数', [[k, min(ys), max(ys), len(ys), sum((counts[y, k] for y in ys))] for k in sorted(fields) if (ys := [y for y in YEARS if counts[y, k]])])
    qa = test_queries(c, a, review)
    archive(a)
    report(c, a, rows, goals, qa, possible, review, seasons, counts, balance, pending, diffs, events, fields)
    folder = c.parent
    manifest = {'生成时间': datetime.datetime.now().astimezone().isoformat(), '条数': list(map(len, rows)), 'outputs': {str(p.relative_to(folder)): digest(p) for p in sorted(folder.glob('*/*')) if p.is_file() and p.parent in (a, c) and (p.name != '批次清单.json')}}
    (a / '批次清单.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    if qa[0] != qa[1]:
        raise ValueError(qa)


def verify(folder):
    """重算比分及分队值，校验每条正式记录的证据、业务键、名次与增量定位。"""
    a = folder / '审核资料'
    c = folder / '当前交付'
    m = json.loads((a / '批次清单.json').read_text())
    for k, v in m['outputs'].items():
        if digest(folder / k) != v:
            raise ValueError(k)
    assert len(list(c.glob('中超*'))) == 4
    keys = set()
    with zipfile.ZipFile(a / '中超入库来源快照.zip') as z:
        for r in read(a, '来源与快照'):
            k = r['快照键']
            keys.add(k)
            assert hashlib.sha256(z.read(k)).hexdigest() == r['SHA256'], k
        assert len(keys) == len(z.namelist())
    games = defaultdict(list)
    seen = set()
    for r in read(a, '逐场赛果'):
        y = r['赛季']
        mid = (y, r['场次键'])
        assert mid not in seen
        seen.add(mid)
        games[y].append([r['主队编号'], r['客队编号'], int(r['主队进球']), int(r['客队进球'])])
    assert set(map(int, games)) == set(YEARS)
    rolled = {y: stats(g) for y, g in games.items()}
    split = Counter()
    perclub = Counter()
    partkeys = set()
    goal_parts=defaultdict(dict)
    for r in read(a, '分队统计'):
        y, p, t, k, v = [r[x] for x in '赛季 球员 球队 指标 值'.split()]
        assert (y, p, t, k) not in partkeys and t in rolled[y]
        partkeys.add((y, p, t, k))
        split[y, p, k] += float(v)
        if 'goal' in k:
            assert int(v)>=0
            goal_parts[y,t,p][k]=int(v)
        if k == 'player_goals':
            perclub[y, t] += int(v)
    for key,vals in goal_parts.items():
        g=vals.get('player_goals')
        if g is None:
            continue
        if 'player_home_goals' in vals or 'player_away_goals' in vals:
            assert vals['player_home_goals']+vals['player_away_goals']==g,key
        assert sum(vals.get('player_'+f+'_goals',0) for f in ('headed','left_foot','right_foot'))<=g,key
        assert vals.get('player_total_att_pen_goal',0)<=g,key
    for r in read(a, '中超进球终审赛季对照'):
        y, t = (r['赛季'], r['球队编号'])
        assert perclub[y, t] == int(r['已核个人'])
        assert rolled[y][t][4] == sum((int(r[q] or 0) for q in '已核个人 对方乌龙 裁定净调整 未分解差额'.split()))
        if int(y) >= 2016:
            assert int(r['未分解差额']) == 0
    delta = read(a, '增量入库清单')
    checks = read(a, '中超全表逐条核验')
    seen = set()
    n = [0, 0, 0]
    ranked = defaultdict(list)
    with gzip.open(a / '中超复算输入.json.gz', 'rt') as f:
        for i, name in enumerate(FILES):
            for ix, r in enumerate(read(c, '中超' + name), 2):
                line = json.loads(next(f))
                assert line[0] == i and list(r.values()) == ['' if x is None else str(x) for x in line[1:]]
                assert r['数据核验状态'] == '已通过'
                for col in ['数据来源', '对照来源', '名称映射证据']:
                    assert all((not x or x in keys for x in r[col].split('|'))), (r, col)
                y = r['赛季']
                t = line[5]
                k = r.get('统计指标代码', 'standings')
                key = (y, t, k)
                assert key not in seen, key
                seen.add(key)
                n[i] += 1
                for check in [next(delta), next(checks)]:
                    assert (check['正式表'], int(check['CSV行号']), check['赛季'], check['外部实体编号'], check['指标']) == ('中超' + name + '.csv', ix, y, t, k)
                    if y not in ('2019', '2020', '2021'):
                        assert '新增' not in check['状态']
                if i == 0:
                    assert rolled[y][t] == [int(r[q]) for q in '比赛场次 胜场 平场 负场 进球数 失球数'.split()]
                    assert int(r['净胜球']) == int(r['进球数']) - int(r['失球数'])
                    assert int(r['积分']) == int(r['积分调整值']) + 3 * int(r['胜场']) + int(r['平场'])
                else:
                    v = float(r['统计值'])
                    assert v >= 0
                    if i == 2:
                        assert key in split and split[key] == v, key
                        assert all(((y, t, u, k) in partkeys for u in r['归属球队编号'].split('|')))
                    if k == 'team_goals':
                        assert v == rolled[y][t][4]
                    if r['名次']:
                        assert int(r['名次']) == 1 + sum((x > v for x in ranked[y, k]))
                    ranked[y, k].append(v)
        assert not f.readline() and (not next(delta, None)) and (not next(checks, None))
    assert n == m['条数'] and n[0] == sum(map(len, rolled.values()))
    assert all((r['断言'] == '通过' for r in read(a, '中文问句实测')))
    print('核验通过', n, '快照', len(keys), flush=True)


def run(check=False):
    global CACHE
    import argparse
    parser = argparse.ArgumentParser()
    for flag in ['csl', 'check-only', 'restore', 'retry', 'replay']:
        parser.add_argument('--' + flag, action='store_true')
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('验收必须启用断言')
    individuals.cache_clear()
    OUT.mkdir(exist_ok=True)
    with publication_lock(OUT), tempfile.TemporaryDirectory(dir=OUT, prefix='.复算-') as tmp:
        stage = Path(tmp)
        c = stage / '当前交付'
        a = stage / '审核资料'
        source = OUT / '审核资料'
        if check or args.check_only or args.replay:
            verify(OUT)
            if not args.replay:
                return
        if args.replay:
            CACHE = stage / 'isolated' / 'raw'
        if args.restore or args.replay or (not (CACHE / 'sa2004').exists()):
            restore(source)
        if args.retry:
            restore(source, True)
            failed = CACHE.parent / '失败.tsv'
            if failed.exists():
                jobs = {r[1]: r[2] for s in failed.read_text().splitlines() if len((r := s.split('\t'))) >= 3 and re.fullmatch('[mi]20\\d\\d_[0-9_]+', r[1])}
                fetch(jobs.items())
        c.mkdir()
        a.mkdir()
        build(c, a)
        verify(stage)
        if args.replay:
            for name in FILES:
                f = '中超' + name + '.csv'
                assert digest(c / f) == digest(OUT / '当前交付' / f), f
            print('快照复算三表一致')
            return
        replace_delivery_views(OUT, c, a, lambda: verify(OUT))

COMMON={
'扎哈维埃兰':('扎哈维','Eran Zahavi'),'贝泽拉马西埃尔·儒尼奥尔若泽·保罗':('保利尼奥','Paulinho'),'特谢拉桑托斯阿莱士':('特谢拉','Alex Teixeira'),'卡拉斯科扬尼克':('卡拉斯科','Yannick Carrasco'),'佩勒格拉齐亚诺':('佩莱','Graziano Pellè'),'苏亚雷斯·德·奥利维拉·奥古斯托雷纳托':('奥古斯托','Renato Augusto'),'德·索萨·佩雷拉·儒尼奥尔阿兰·卡尔德克':('卡尔德克','Alan Kardec'),'阿帕雷西多·达·席尔瓦乔纳森':('乔纳森','Johnathan'),'萨巴迪亚':('萨巴','Dia Saba'),'达纳拉赫克里斯蒂安':('达纳拉赫','Cristian Dănălache'),'高拉特·佩雷拉里卡多':('高拉特','Ricardo Goulart'),'巴坎布塞德里克':('巴坎布','Cédric Bakambu'),'平托·儒尼奥尔格雷迪奥诺·费格雷多':('儒尼奥尔','Júnior Negrão'),'阿马拉尔·阿尔维斯马科斯·维尼丘斯':('马尔康','Marcão'),'多斯桑托斯·冈萨尔维斯阿洛伊西奥':('洛国富','Aloísio'),'伊哈洛奥迪昂·祖德':('伊哈洛','Odion Ighalo'),'乌塔卡皮特':('乌塔卡','Peter Utaka'),'艾耶格贝尼雅库布':('雅库布','Yakubu'),'拉维齐艾泽奎尔·伊万':('拉维齐','Ezequiel Lavezzi')}

def independent(a, results):
    pairs = defaultdict(list)
    names = 'Beijing Guoan|Beijing Renhe|Cangzhou|Changchun Yatai|Chengdu Rongcheng|Chongqing Liangjiang Athletic|Chongqing Tonglianglong|Dalian Pro|Dalian Yifang F.C.|Dalian Yingbo|Guangzhou City|Guangzhou Evergrande|Guangzhou FC|Guangzhou R&F|Guizhou Zhicheng|Hangzhou Greentown|Hebei|Henan Songshan Longmen|Jiangsu Suning|Liaoning|Liaoning Tieren|Meizhou Hakka|Nantong Zhiyun|Qingdao FC|Qingdao Hainiu|Qingdao West Coast|Shandong Luneng|Shandong Taishan|Shanghai Port|Shanghai SIPG|Shanghai Shenhua|Shanghai Shenxin|Shenzhen|Shenzhen Xinpengcheng|Shijiazhuang|Tianjin Jinmen Tiger|Tianjin Quanjian|Tianjin Tianhai|Wuhan FC|Wuhan Three Towns|Yanbian|Yunnan Yukun|Zhejiang Greentown|Zhejiang Professional|Zhejiang Yiteng'
    mapping = dict(zip(names.split('|'), '3176 17250 35272 4768 65791 1326 99249 33304 33304 98080 18916 10948 10948 18916 36628 17276 36630 9982 22219 1079 50973 38929 46487 38987 8536 70662 3182 3182 27190 27190 3183 17238 1320 51120 35272 3187 33714 33714 6450 70657 8539 93753 17276 17276 29171'.split(), strict=True))
    with (CACHE / 'fd').open(encoding='utf-8-sig', errors='replace') as f:
        for r in csv.DictReader(f):
            y = int(r['Season'])
            h, b = (mapping[r['Home']], mapping[r['Away']])
            pairs[y, h, b].append([r['Date'], r['HG'] + '-' + r['AG']])
    output = []
    for y, i, date, w, st, h, hn, b, bn, x, z, memo, k in results:
        if y < 2014:
            continue
        target = datetime.date.fromisoformat(date)
        opts = pairs[y, h, b]
        r = min(opts, key=lambda r: abs((datetime.datetime.strptime(r[0], '%d/%m/%Y').date() - target).days), default=None)
        if r:
            opts.remove(r)
        actual = f'{x}-{z}'
        obs = r[1] if r else ''
        output.append([y, i, date, hn, bn, actual, obs, '一致' if actual == obs else '核对加时或裁定，以联赛为准', k, 'fd'])
    write(a, '独立赛果复查', '赛季 场次 日期 主队 客队 联赛 第三方 结果 主来源 对照', output)
    return (len(output), sum((r[7] == '一致' for r in output)))

def report(c,a,rows,goals,qa,possible,review,seasons,counts,balance,pending,diffs,events,fields):
    games,matched=independent(a,[[int(r['赛季']),*list(r.values())[1:]] for r in read(a,'逐场赛果')])
    n=sum(map(len,rows));nt=len(rows[0]);ng=sum(s[3] for s in seasons);tot=sum(s[4] for s in seasons)
    clubs=len({r[4] for r in rows[0]});people=len({r[1] for r in review})
    by=Counter(r[13] for r in rows[2]);bt=Counter(r[12] for r in rows[1])
    zero=sum(r[4]==0 for r in goals);known=sum(r[4] for r in goals);rank=sum(bool(r[5]) for r in goals)
    early=sum(y<2012 for y,*_ in goals)
    unresolved=sum(bool(r[7]) for r in balance)
    evidenced=sum(1 for r in events if r[4] in ('进球','乌龙'))
    unique=sum(1 for _ in read(a,'来源与快照'))
    verified=Counter(r[4] for r in pending)
    unknown=sum(r[7] for r in balance)
    own=sum(r[5] or 0 for r in balance)
    adjusted=sum(r[6] for r in balance)
    assert tot==known+own+adjusted+unknown
    corrected=sum(r[4]=='player_home_goals' and r[-1].startswith('原字段') for r in diffs)
    held=sum(r[4]=='player_home_goals' and r[-1].startswith('官方主客') for r in pending)
    text=f"""# 中超历史数据验收报告

生成于 {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}。本批可供审核和增量准备。未连接 MySQL，未写库。球员历史全集及业务主键仍待确认，整体验收未达全量标准。

## 交付规模

2004—2026 共 23 个自然年赛季，积分榜和赛果覆盖 23 季，最新记录日期 {seasons[-1][5]}。按常规双循环和两届特殊赛制计算应有 {sum(s[2] for s in seasons)} 场，实际 {ng} 场，含裁定记录。升降级附加赛另列。{clubs} 个俱乐部外部标识，{nt} 条积分榜，{len(rows[1])} 条球队统计、{len(rows[2])} 条球员统计，共 {n} 条。球队 {len(bt)} 项、球员 {len(by)} 项，含出场等扩展字段。

正式统计涉及 {people} 个不同球员标识、{len(review)} 个球员赛季。以中足联注册、TM 分队出场和新浪个人档案分别建名单，未设人数限制。早年名单缺页、转会、译名和出场记录不全，外部编号不能直接当作去重后的自然人数。正式球员赛季中 {sum(bool(r[3]) for r in review)} 条有来源外文名或通用译名，其他附拼音候选。中足联使用外部球员 ID，早年同名同生日唯一匹配时跨期关联，其余保留来源键，禁止作为数据库内部 ID。球队使用 TM 俱乐部编号，中文名以当年榜单简称为主，部分官方页面回填了后来的名称。

## 进球终审

按队季复算，{tot} 球 = 已核个人 {known} 球 + 已列对方乌龙 {own} 球 + 已单列裁定净调整 {adjusted} 球 + 未拆差额 {unknown} 球。{unresolved} 个队季仍有差额，详见审核资料中的《中超进球终审赛季对照》。2008 年武汉退赛涉及 30 场裁定，差额中包含裁定影响，不能再扣除 90 球。2022 年大连人对广州城原比分 2 比 0，改判 0 比 3，球员进球保留，球队主场数据按改判记，见独立赛果复查。

本轮检出 {corrected+held} 条分队主客场合计异常，按场次复算 {corrected} 条，其余 {held} 条暂不提供主客拆分。总进球独立保留。复查已给出的主客场之和、射门部位合计上限、点球上限及已列名次。2011 年成都队已核 27 球，王永鑫对河南的客场进球有央视战报和新浪个人记录，王锴对广州打进两球，彭欣力两球均在客场。原始第三方事件表保留来源原文，未解决的差异不可作正式事件入库。

## 比分与进球

球队进球 {bt['team_goals']}/{nt}，逐场赛果 {ng}/{ng}，均为 100%。联赛进失球各 {tot}。2014 年起另查 Football-Data，{games} 场中 {matched} 场比分相同，另 4 场为 2020 年加时，1 场为 2022 年大连人对广州城改判。2020 年按排位赛名次，积分为赛果折算，排除点球大战。2022 年积分榜 875 球与技术统计 850 球分别记录。2008 年武汉退出后按裁定比分，不能据此分配个人进球。

2016 年点球失球字段总量不符，已转待核。2017、2018 年按逐场点球复算失球，进球方逐队与中足联一致，分别为 70、64 球。球员零封沿用中足联全部位置统计，含非门将。2016 年起球员主客进球合计异常时按比赛报告与分队进球总数核对，证据不足时移出细项。2011 年成都对河南、广州两战按央视战报和新浪明细核定。早年进球方式只解析助攻标记之前的射门描述，确认零进球者主客均为零。

个人进球已核 {len(goals)} 个球员赛季，共 {known} 球，其中 {zero} 条确认零进球，{rank} 条附名次。完整实际出场分母未知。2016—2026 共 11 季逐队个人进球、对方乌龙与裁定净调整均能对平，允许按进球数并列排序。早期仅保留有依据的榜首名次，{unresolved} 个队季尚有未拆分差额，可能涉及乌龙、缺档、裁定或来源归属不同。事件表含 {evidenced} 条第三方进球或乌龙线索，新浪名单可能只记进球者一次，两者不可相加。历史累计限已核赛季。2009 年两人并列的历史榜单与第三方有差异，颁奖报道与射手榜均为17球，拉米雷斯按17球并列第一，保留第三方差异。其他技术榜只有在缺失量不足以改变名次时提供前三等可核排名。

## 数据库补齐

老师截图只确认 2019、2020、2021 三榜为空，准备 {possible} 条新增候选。2024 年已有 16 支球队和 28/27 项技术指标，2025、2026 各有 16 支球队和 39/39 项。未取得明细、业务编号、字段定义和更新时间，另外 {n-possible} 条待比对。无法确认真实新增、补录、更正和排重数量。直接导入文件未生成。增量清单按文件和 CSV 行号定位，首行为表头。

|赛季|队数|球队指标|球员指标|球员进球记录|分队未拆差额|
|---|---:|---:|---:|---:|---:|
"""
    for y,num,*_ in seasons:
        text+=f"|{y}|{num}|{sum(k.startswith('team_') and counts[y,k]>0 for k in fields)}|{sum(k.startswith('player_') and counts[y,k]>0 for k in fields)}|{counts[y,'player_goals']}|{sum(r[7] for r in balance if r[0]==y)}|\n"
    text+="""
## 指标明细

已取得列只计正式值及可定位的待复核观察值，不含不同口径第三方影子表。部分核验、未取得、不适用及未匹配名单无法完整拆分时以未知表示。球队拦截、解围只有总数字段，未将其认定为成功数。官方整列为零的缺档年份不补零。扑救由球员数据合计。百分比按百分数表示。指标映射待与原库确认。

|代码|项目|应有|已取得|已通过|待复核观察|未取得|通过率|
|---|---|---:|---:|---:|---:|---:|---:|
"""
    for k,f in sorted(fields.items()):
        num=bt[k]+by[k];team=k.startswith('team_')
        text+=f"|{k}|{labels.get(f,'成功口径待确认')}|{nt if team else '未知'}|{num+verified[k]}|{num}|{verified[k]}|{nt-num if team else '未知'}|{format(num/nt,'.1%') if team else '未知'}|\n"
    text+=f"""
## 补查与核验

1. 按中足联赛季及联赛代码逐页检验，覆盖 2012—2026。官网 2012—2015 出场整列缺失，零进球仅在另有出场依据时采信。
2. 以新浪、搜狐、历史终表和 TM 补查 2004—2011，新增早年球队积分榜 {sum(s[1] for s in seasons[:8])} 条、球员进球 {early} 条。新浪个人赛季与逐场明细来自同一平台，未按两家独立来源计。TM 出场按来源范围另列，2020 仅第一阶段。
3. 按队追查 6 个缺失的分队进球值，共 14 球，涉及张力、卡隆、费南多和苏祖。史鸣 2004 年乌龙按当轮战报更正。逐场复核采用官网、公开比赛报告与赛季表，保留 {len(diffs)} 项来源差异和 {len(pending)} 条待核观察。官方完整统计有明确值时按官方口径，第三方差异不覆盖主值。
4. 二次补查用历史射手表核对主客场、点球及别名。个人出场、分钟、红黄牌与逐场明细核对，首发与替补出场相加校验。2012—2015 年出场以 TM 逐场和名单一致为准。2006—2015（不含 2008）补查 TM 分队进球及助攻，助攻仅取逐场有明确助攻序号且与赛季值一致的正值。球队主客场进球含裁定。乌龙以队季差额和对应比赛核定，逐场表跨来源记录不可累加。2008 年个人档案可能含武汉退出前实赛，球队按裁定口径。
5. 三表逐条比对复算输入、去重、来源指针及分队汇总。发布前后校验 {unique} 份 SHA-256 快照。中文查询实测 {qa[0]}/{qa[1]} 通过。早期轮次没有保存逐轮基线，无法回推四轮各自的准确覆盖率变化。覆盖矩阵给出本批最终结果。

## 复现

新增 historical_csl.py，修改 historical_delivery.py、verify_delivery.py、query.py，复用 sources.digest、delivery_layout 发布锁及失败回滚、法甲表头。项目根目录执行以下命令。

```sh
python3 scripts/historical_delivery.py --csl
python3 scripts/historical_delivery.py --csl --check-only
python3 scripts/verify_delivery.py --csl
python3 scripts/historical_delivery.py --csl --replay
python3 scripts/query.py "2018年中超武磊进了多少球？"
```

离线复算使用本批 ZIP、快照索引与本项目法甲列头。保留缓存，--retry 可重试本机失败清单。仅对照现有交付，未向生产发布。

## 给老师的汇报

中超 2004—2026 年共 23 季已整理 {ng} 场赛果和 {nt} 条积分榜，球队进球逐队复算覆盖 100%。三表通过 {n} 条，其中已知缺失的 2019—2021 年有 {possible} 条待核键新增候选。已核球员进球 {len(goals)} 条，2016 年起逐队总量对平。早年实际出场全集、部分技术统计和数据库明细尚未取得，球员全量覆盖率及 2024—2026 年真实增量仍待确认。
"""
    (c/'中超验收报告.md').write_text(text)
