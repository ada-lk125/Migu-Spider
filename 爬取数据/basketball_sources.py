"""Attach archived provenance to basketball delivery tables without changing stats."""
import csv
from collections import defaultdict
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        data = csv.reader(f)
        next(data)
        yield from data


def nba_index(a):
    crew = defaultdict(set)
    for y,s,t,_,_,u,*_ in rows(a/'StatsCrew逐队复核.csv'):
        if u:
            crew[int(y),s,u].add(t)
    games = defaultdict(set)
    for r in rows(a/'逐场赛果.csv'):
        for t in r[4:6]:
            g = games[int(r[1]),r[2],t]
            if not r[9].startswith('538'):
                g.add('all.zip')
            if '538' in r[9]:
                g.add('old.csv')

    def resolve(kind, group, col):
        season,s,u = group[0][1:4]
        y = int(season[:4])+1
        official = 'stats/'+('Regular+Season' if s=='常规赛' else 'Playoffs')+str(y)+'.json'
        teams = sorted(crew[y,s,u]) if kind=='P' else [u]
        stats = [f'retry/{y}-{t}.html' for t in teams]
        scores = [f'retry/R{y}-{t}.html' for t in teams]
        match = sorted(games[y,'季后赛' if s=='总决赛' else s,u]) or ['all.zip']
        links = {}
        def direct(m,method):
            if '历史数据库' in method:
                return ['bref.zip','retry/history.zip']
            if '得分王表' in method:
                return ['leaders.html','bref.zip']
            if 'StatsCrew' in method:
                if not teams:
                    raise ValueError((season,s,u,method))
                if '日期比分' in method:
                    return match+scores
                if '全队赛果' in method:
                    return stats+scores+['old.csv']
                if '逐场+' in method:
                    return match+stats
                return stats+(['bref.zip'] if 'BRef' in method else [official] if 'NBA官网' in method else match)
            if 'NBA官网' in method:
                return [official,'bref.zip' if 'BRef' in method else 'po.zip' if 'Navin' in method else 'all.zip']
            if '538' in method:
                return ['all.zip','old.csv']
            result = list(match) if kind=='R' or kind=='T' and m in ('pts','lost','w','l','g','high') else ['all.zip']
            if 'BRef' in method:
                result.append('bref.zip')
            if 'Navin' in method or '季后赛合计' in method:
                result.append('po.zip')
            if kind=='R':
                result.append(f'wiki/{y}.html') if y in wiki else None
            return result
        idx = 10 if kind=='P' else 6
        for r in group:
            if r[col]!='已核总量复算':
                links[r[idx]] = direct(r[idx],r[col])
        def get(m):
            if m in links:
                return links[m]
            if y<1980 and m in ('th','tha'):
                return []
            if m.endswith('pg'):
                deps = [m[:-2],'g']
            elif m.endswith('pct'):
                deps = [m[:-3],m[:-3]+'a']
            else:
                deps = {'tw':['fg','th'],'twa':['fga','tha'],'ts':['pts','fga','fta'],'efg':['fg','th','fga']}[m]
            links[m] = list(dict.fromkeys(k for dep in deps for k in get(dep)))
            return links[m]
        for r in group:
            yield get(r[idx])
    wiki = {int(k[5:9]) for k,*_ in rows(a/'来源与快照.csv') if k.startswith('wiki/')}
    return resolve


def cba_index(a):
    old = defaultdict(list)
    for r in rows(a/'早期新浪逐场得分.csv'):
        old[r[0],r[1],r[7],r[5]].append(r[4])
    peaks = {tuple(r[:3]):'b'+r[14] for r in rows(a/'球员赛季得分对照.csv') if r[14].isdigit()}
    finals = defaultdict(list)
    for r in rows(a/'逐场赛果.csv'):
        if r[2]=='总决赛' and r[10].isdigit():
            finals[r[0]].append('b'+r[10])
    press = next(rows(a/'天津补证.csv'))[7:9]

    def resolve(kind,group,col):
        season,s,u = group[0][1:4]
        y = season[:4]
        key = y+('_1' if s=='常规赛' else '_2')
        log = 'log'+kind+key+'_'+u
        schedule = 'g'+y
        players = 'players'+key
        own,opp = 'tot1'+key,'tot2'+key
        for r in group:
            method = r[col]
            if kind=='R':
                links = ['standing'+key,own,opp]
                if 'https://' in method:
                    links.append(method.split('＋')[-1])
                if '新浪' in method:
                    links.extend([schedule]+finals[season])
                yield links
                continue
            m = r[10 if kind=='P' else 6]
            base = [players] if kind=='P' else [opp] if m=='lost' else [own,opp] if m in ('net','netpg','lostpg') else [own]
            if '新浪45场' in method:
                yield [schedule,*press]
                continue
            if '旧版' in method:
                boxes = [k for t in r[6].split('|') for k in old[season,s,r[4],t]]
                if not boxes:
                    raise ValueError(r)
                yield ([log] if '日志' in method else [players])+boxes
                continue
            if '投篮汇总' in method:
                yield [players,own]
                continue
            if '日志' in method or '核实出场' in method:
                links = [log]
                if '核实出场' in method:
                    links.append(players)
                    if (season,s,u)==('2004-05','常规赛','100003628'):
                        links.append('https://sports.sohu.com/20050116/n223968004.shtml')
                yield links
                continue
            if '新浪' in method:
                refs = [schedule]
                if s=='总决赛':
                    refs += finals[season]
                elif kind=='P' and m=='high' and (season,s,u) in peaks:
                    refs.insert(0,peaks[season,s,u])
                if '官网与新浪最高' in method:
                    yield [log]+refs
                else:
                    yield base+refs if '官网累计' in method else refs
                continue
            yield base
    return resolve


def add_urls(root,league):
    folder = Path(root)/league/'当前交付'
    audit = folder.parent/'审核资料'
    registry = {r[0]:r[1] for r in rows(audit/'来源与快照.csv')
                if r[1].startswith(('https://','http://')) and r[-1]!='未取得'}
    resolve = (nba_index if league=='NBA' else cba_index)(audit)
    with TemporaryDirectory(dir=folder.parent) as tmp:
        for kind,title in [('R','球队排名榜'),('T','球队统计榜'),('P','球员统计榜')]:
            path = folder/(league+title+'.csv')
            with path.open('rb') as f:
                encoding = 'utf-8-sig' if f.read(3)==b'\xef\xbb\xbf' else 'utf-8'
            with path.open(encoding=encoding,newline='') as f:
                reader = csv.reader(f)
                header = next(reader)
                if '赛季起始年' in header or header[-2:]==['统计方法','对照来源']:
                    continue
                col = header.index('数据来源')
                with (Path(tmp)/path.name).open('w',encoding=encoding,newline='') as out:
                    writer = csv.writer(out)
                    writer.writerow(header+['统计方法','对照来源'])
                    count = 0
                    for key,block in groupby(reader,lambda r:r[1:4]):
                        group = list(block)
                        for row,keys in zip(group,resolve(kind,group,col),strict=True):
                            try:
                                urls = list(dict.fromkeys(k if k.startswith('https://') else registry[k] for k in keys))
                            except KeyError as e:
                                raise ValueError((key,row,keys)) from e
                            method = row[col]
                            row[col] = urls[0]
                            writer.writerow(row+[method,' | '.join(urls[1:])])
                            count += 1
                    print(path.name,count,flush=True)
        for p in Path(tmp).iterdir():
            p.replace(folder/p.name)
