"""Rebuild business CSV from verified basketball long tables and dated snapshots."""
from pathlib import Path
from collections import defaultdict,Counter
from itertools import groupby
import csv,json,hashlib,re,shutil,os
from decimal import Decimal,ROUND_HALF_UP

root=Path(__file__).resolve().parent
work=root/'.cache/篮球整改'
live=work/'live'
reg='常规赛'
now='2026-27'
cut='2026-12-20'
moore='https://www.kaggle.com/datasets/eoinamoore/historical-nba-data-and-player-box-scores'
def open_table(p):
 import gzip
 if not p.exists() and p.with_suffix('.csv.gz').is_file():
  return gzip.open(p.with_suffix('.csv.gz'),'rt',encoding='utf-8-sig',newline='')
 return p.open(encoding='utf-8-sig',newline='')

def data(p):
 with open_table(p) as f:yield from csv.DictReader(f)
def save(p,fields,rows):
 with p.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(fields);w.writerows(rows)
def load(k):return json.loads((live/k).read_bytes())
def url(k):return (live/(k+'.url')).read_text().strip()
def full(s):
 y=int(s[:4]);assert s==f'{y}-{(y+1)%100:02}'
 return f'{y}-{y+1}赛季'
def short(y):return f'{y}-{(y+1)%100:02}'
def join(xs):return ' | '.join(dict.fromkeys(x for x in xs if x))
def fmt(n):return str(round(n,4)).removesuffix('.0')
def dump(obj):return json.dumps(obj,ensure_ascii=False,separators=(',',':'))
def one(total,g):return str((Decimal(total)/Decimal(g)).quantize(Decimal('.1'),rounding=ROUND_HALF_UP))
def ab(t):return dict(BKN='BRK',CHA='CHO',PHX='PHO',WSH='WAS',NY='NYK',GS='GSW',NO='NOP',UTAH='UTA',SA='SAS').get(t,t)
fields='得分 篮板 助攻 投篮命中率 两分命中率 三分命中数 三分命中率 罚球命中数 罚球命中率 进攻篮板 防守篮板 抢断 盖帽'.split()
app='ptspg trbpg astpg fgpct twpct thpg thpct ftpg ftpct orbpg drbpg stlpg blkpg'.split()
names=dict(zip('N203954 N203507 N1629027 N1629029 N201942 N1629630 N203999 N1628369 N1626164 N1628378 N201939 N1626157'.split(),'乔尔-恩比德 扬尼斯-阿德托昆博 特雷-杨 卢卡-东契奇 德马尔-德罗赞 贾-莫兰特 尼古拉-约基奇 杰森-塔图姆 德文-布克 多诺万-米切尔 斯蒂芬-库里 卡尔-安东尼-唐斯'.split()))
shown=dict(zip(names,'30.6 29.9 28.4 28.4 27.9 27.4 27.1 26.9 26.8 25.9 25.5 24.6'.split()))
def check(v):
 if 'fg' in v and 'pts' in v and 'ft' in v:
  assert 2*v['fg']+v.get('th',0)+v['ft']==v['pts'],v
 for m in ['fg','tw','th','ft']:
  if m in v and m+'a' in v:assert 0<=v[m]<=v[m+'a'],v
def derived(v):
 for m in ('fg','fga'):
  if m in v and 'th'+m[2:] in v:v['tw'+m[2:]]=v[m]-v['th'+m[2:]]
 for m in ['fg','tw','th','ft']:
  if m in v and v.get(m+'a'):v[m+'pct']=100*v[m]/v[m+'a']
 if v.get('fga') and 'th' in v:v['efg']=50*(2*v['fg']+v['th'])/v['fga']
 if all(m in v for m in ['pts','fga','fta']) and v['fga']+.44*v['fta']:v['ts']=50*v['pts']/(v['fga']+.44*v['fta'])
 if 'lost' in v and 'pts' in v:v['net']=v['pts']-v['lost']
 if v.get('g'):
  for m in 'pts trb ast stl blk orb drb pf tov fg fga th tha ft fta tw twa lost mp net'.split():
   if m in v:v[m+'pg']=v[m]/v['g']
  if 'w' in v:v['wpct']=100*v['w']/v['g']
 return v
shots='fg fga th tha ft fta'.split()
metrics=shots+'orb drb trb ast stl blk tov pf'.split()
cols='fieldGoalsMade fieldGoalsAttempted threePointersMade threePointersAttempted freeThrowsMade freeThrowsAttempted reboundsOffensive reboundsDefensive reboundsTotal assists steals blocks turnovers foulsPersonal'.split()
def current(a,out):
 z=load('leaders')['resultSet'];official={};clubs={}
 for r in z['rowSet']:
  u='N'+str(r[0]);official[u]=dict(zip(['g','mp']+metrics+['pts'],[r[j] for j in [5,6,7,8,10,11,13,14,*range(16,25)]]));clubs[u]=ab(r[4])
 teams={r['球队原文名']:r['球队编号'] for r in data(work/'NBA/当前交付/NBA球队排名榜.csv') if r['赛季']==now}
 def code(n):return next(c for t,c in teams.items() if t.endswith(' '+n))
 boxes=defaultdict(list);totals=defaultdict(Counter);high=Counter();events={};extra=[];diff=[]
 for day in range(18,21):
  for e in load(str(day))['events']:
   assert e['status']['type']['completed']
   cs=sorted(e['competitions'][0]['competitors'],key=lambda r:r['homeAway'],reverse=True)
   events[tuple(ab(r['team']['abbreviation']) for r in cs)]=([int(r['score']) for r in cs],e['id'])
 for r in data(live/'PlayerStatistics.csv'):
  if r['gameType']!= 'Regular Season':continue
  if not r['numMinutes'] and not int(r['points']) and not any(int(r[c]) for c in cols) and not r['startingPosition']:continue
  u='N'+r['personId'];v={m:int(r[c]) for m,c in zip(metrics,cols)}
  v.update(pts=int(r['points']),gs=int(bool(r['startingPosition'])),pm=int(r['plusMinusPoints']),g=1)
  check(v);n=sum(v[k]>=10 for k in ['pts','trb','ast','blk','stl'])
  v.update(dd=int(n>=2),td=int(n>=3));totals[u].update(v);high[u]=max(high[u],v['pts'])
  boxes[r['gameId'],r['playerteamId']].append(v)
 team=defaultdict(Counter);new=[];pairs={};before={r['id']:r for r in data(a/'逐场赛果.csv') if r['y']=='2027' and r['s']==reg and r['day']<='2026-12-17'}
 for r in data(live/'TeamStatistics.csv'):
  if r['gameType']!='Regular Season':continue
  i=r['gameId'];t=code(r['teamName']);o=code(r['opponentTeamName']);b=boxes[i,r['teamId']]
  v={m:int(r[c]) for m,c in zip(metrics,cols)}
  x=int(r['teamScore']);y=int(r['opponentScore']);h=int(r['home']);win=int(x>y)
  v.update(pts=x,lost=y,g=1,w=win,l=1-win,hw=h*win,hl=h*(1-win),aw=(1-h)*win,al=(1-h)*(1-win),fast=int(r['pointsFastBreak']),paint=int(r['pointsInThePaint']),offturn=int(r['pointsFromTurnovers']),secondpts=int(r['pointsSecondChance']),bench=int(r['benchPoints']))
  check(v);assert sum(q['pts'] for q in b)==x and sum(q['gs'] for q in b)==5
  assert sum(int(r[k] or 0) for k in ['q1Points','q2Points','q3Points','q4Points','otAllPoints'])==x
  team[t].update(v);high[t]=max(high[t],x)
  if not h:continue
  day=r['gameDateTimeEst'][:10];pairs[i]=(day,t,o,x,y)
  if i in before:
   assert [day,t,o,str(x),str(y)]==[before[i][m] for m in ('day','h','a','hp','ap')]
  else:
   scores,eid=events.pop((t,o));assert scores==[x,y]
   new.append([i,2027,reg,day,t,o,x,y,'H','Moore+ESPN','',x,y,x,y,0,0,'true','true','','',url(eid)])
 assert not events and len(pairs)==424 and set(before)<=pairs.keys()
 save(out/'NBA新增逐场赛果.csv',list(next(data(a/'逐场赛果.csv')))[:21]+['对照来源'],sorted(new))
 assert set(official)==set(totals),(totals.keys()-official.keys(),official.keys()-totals.keys())
 for u,v in official.items():
  check(v);d=totals[u];assert d['pts']==v['pts']
  for k in v:
   if k!='mp' and v[k]!=d[k]:diff.append([u,k,d[k],v[k],url('leaders'),moore])
  v.update(high=high[u],gs=d['gs'],pm=d['pm'],dd=d['dd'],td=d['td'])
  assert v['gs']<=v['g']
  derived(v)
 for t,d in team.items():
  d['high']=high[t];derived(d)
 assert sum(v['pts'] for v in official.values())==sum(d['pts'] for d in team.values())==95573
 save(out/'NBA新赛季官网与逐场差异.csv','编号 指标 逐场 官网采用值 数据来源 对照来源'.split(),diff)
 return official,team,clubs

def supplements(l,a):
 if l=='NBA':
  import duckdb
  # Require complete five-man lineups and team plus/minus reconciliation.
  q=duckdb.sql(f"""with p as (select *, count(startingPosition) over w=5 starters,
   count(pm) over w=count(*) over w and sum(pm) over w=5*(case when hm=1 then hp-ap else ap-hp end) balanced
   from '{a}/球员逐场技术统计.parquet' join (select id,hp,ap from '{a}/逐场赛果.csv') using(id)
   where y<2027 window w as (partition by id,tm)),
   g as (select * from p union all select * replace ('总决赛' as s) from p where finals)
   select y,s,'N'||personId,count(*),sum(pts),if(bool_and(starters),count(startingPosition),null),
   if(bool_and(balanced),sum(pm),null),max(pts),if(count(mins)=count(*),round(sum(mins),3),null)
   from g group by all""").fetchall()
  return {(short(y-1),s,u):dict(g=g,pts=p,gs=gs,pm=pm,high=h,mp=m) for y,s,u,g,p,gs,pm,h,m in q}
 gaps={(r['类型'],r['赛季'],r['阶段'],r['ID']) for r in data(a/'待复核及未取得.csv') if r['指标']=='fg'}
 fixes=defaultdict(list)
 for r in data(a/'官网逐场补查.csv'):
  k=tuple(r[m] for m in ('类别','赛季','阶段','ID'))
  if k in gaps:fixes[k].append(r)
 return fixes

def standings(l,a,src,dst,live_t):
 nba=l=='NBA';past=defaultdict(list);es={};ranks=list(data(src/(l+'球队排名榜.csv')))
 schedule=list(data(a/'逐场赛果.csv'))
 if nba:
  schedule=[r for r in schedule if r['day']<= '2026-12-17']+list(data(dst.parent/'NBA新增逐场赛果.csv'))
  for f in sorted(live.glob('esp????'))+[live/'stand']:
   z=load(f.name);s=z.get('season',{}).get('displayName')
   if f.name!='stand' and s!=short(int(f.name[-4:])):continue
   for conf in z['children']:
    for e in conf['standings']['entries']:
     stats={x['name']:x['displayValue'] for x in e['stats']}
     es[s,ab(e['team']['abbreviation'])]=(conf['name'],stats,url(f.name))
 else:
  # Replay only the games covered by this pinned long-table batch.
  schedule=[r for r in schedule if r['日期']<=cut]
  fixes=defaultdict(list);approved={}
  for r in data(a/'得分候选与逐场对照.csv'):
   approved[r['比赛ID'],r['ID']]=r['优先比分']
   if r['比赛ID'] in ('4503','6040','14770','18868'):fixes[r['比赛ID']].append(int(r['优先比分']))
  assert {i:sorted(v) for i,v in fixes.items()}=={'4503':[125,129],'6040':[102,115],'14770':[98,137],'18868':[76,88]}
  page=(work/'cba.sports.sina.com.cn').read_bytes().decode('gb18030','ignore')
  scores={}
  for tr in page.split('</tr>'):
   i=re.search('schedule/show/([0-9]+)',tr)
   cells=[re.sub(r'<[^>]*>|&nbsp;|\s','',v) for v in re.findall('<td[^>]*>(.*?)</td>',tr.replace('&#58;',':'),re.S)]
   score=re.fullmatch(r'(\d+):(\d+)',cells[3]) if len(cells)>3 else None
   if i and score and score[1]!=score[2]:scores[i[1]]=score.groups()
  assert scores=={r['比赛ID']:(r['主分'],r['客分']) for r in schedule if r['赛季']==now},len(scores)
  for r in schedule:
   for side in ('主','客'):
    r['原'+side+'分']=r[side+'分']
    r[side+'分']=approved[r['比赛ID'],r[side+'队ID']]
  save(dst.parent/'本轮优先赛果.csv',list(schedule[0]),(r.values() for r in schedule))
 for r in schedule:
  if r['s' if nba else '阶段']!=reg:continue
  s=short(int(r['y'])-1) if nba else r['赛季']
  h,o,x,y,d=[r[m] for m in ('h a hp ap day' if nba else '主队ID 客队ID 主分 客分 日期').split()]
  for t,w in [(h,int(x)>int(y)),(o,int(y)>int(x))]:past[s,t].append((d,w))
 bykey={(r['赛季'],r['球队编号']):r for r in ranks}
 for (s,t),r in bykey.items():
  r['赛季']=full(s);r['赛季起始年']=s[:4];r['赛季结束年']=str(int(s[:4])+1)
  r['数据截止日期']=cut;r['时区']='美东' if nba else '北京'
  if nba and s==now:
   v=live_t[t]
   for m,f in zip('g w l pts lost net hw hl aw al'.split(),'比赛场次 胜场 负场 总得分 总失分 净胜分 主胜 主负 客胜 客负'.split()):r[f]=v[m]
   r.update(胜率=round(v['w']/v['g'],5),实际覆盖范围='截至'+cut+'美东',数据来源=moore,统计方法='逐场及分节复算，ESPN战绩核对')
  g,w=int(r['比赛场次']),int(r['胜场'])
  for m in ('得分','失分','净胜分'):
   if r['总'+m if m!='净胜分' else m] and g:r['场均'+m]=round(int(r['总'+m if m!='净胜分' else m])/g,4)
  seq=[b for d,b in sorted(past[s,t])]
  if len(seq)==g and sum(seq)==w and g:
   n=sum(seq[-10:]);r['近10场战绩']=f'{n}胜{min(g,10)-n}负'
   r['连胜连败']=str(len(list(next(groupby(reversed(seq)))[1])))+('连胜' if seq[-1] else '连败')
   if not nba:r['对照来源']=join([r['对照来源'],cbalogs.get('logT'+s[:4]+'_1_'+t,'') if int(s[:4])<2005 else cbaurl[s[:4]]])
  if (s,t) in es:
   conf,v,link=es[s,t]
   if int(v['wins'])==w and int(v['losses'])==g-w:
    if s==now:assert (int(v['pointsFor']),int(v['pointsAgainst']))==(r['总得分'],r['总失分'])
    if not r['分区'] and int(s[:4])>=1970:
     r['分区']=conf;r['分区顺位']=v.get('playoffSeed','')
    if v.get('gamesBehind') not in (None,'-'):r['胜差']=v['gamesBehind']
    r['对照来源']=join([r['对照来源'],link])
  if nba and s==now:assert r['分区'] and r['分区顺位'],(t,es.get((s,t)))
 for (s,t),r in bykey.items():
  if not r.get('胜差') and (not nba or r['分区']):
   group=[i for (ss,_),i in bykey.items() if ss==s and i['分区']==r['分区']]
   net=lambda i:int(i['胜场'])-int(i['负场'])
   r['胜差']=fmt((max(map(net,group))-net(r))/2)
 labels='联赛代码 赛季 赛事阶段 球队中文名 分区 分区顺位 联赛顺位 比赛场次 胜场 负场 胜率 胜差 场均得分 场均失分 场均净胜分 主胜 主负 客胜 客负 近10场战绩 连胜连败'.split()
 keys=list(dict.fromkeys(labels+[k for r in ranks for k in r]))
 save(dst/(l+'球队排名榜.csv'),keys,([r.get(k,'') for k in keys] for r in sorted(ranks,key=lambda r:(-int(r['赛季起始年']),r['分区'],int(r.get('联赛顺位') or r['分区顺位'] or 999)))))
 return {k:r['球队中文名'] for k,r in bykey.items()},schedule
cbaurl={r['缓存键'][1:]:r['URL'] for r in data(root/'CBA/审核资料/来源与快照.csv') if re.fullmatch('g[0-9]{4}',r['缓存键'])}

def wide(l,kind,src,dst,a,teamnames,latest,clubs,extra):
 player=kind=='球员';nba=l=='NBA';title=l+kind+'统计榜.csv';idcol=kind+'编号';nc=kind+'中文名'
 labels={r['代码']:r.get('中文',r.get('名称')) for r in data(a/'指标映射.csv')}
 labels.update(pm='正负值',net='净胜分',netpg='场均净胜分',wpct='胜率',bench='替补得分',trb='总篮板',trbpg='场均篮板',orb='进攻篮板',drb='防守篮板',orbpg='场均进攻篮板',drbpg='场均防守篮板')
 for m in ['fg','th','ft','tw']:labels[m+'pg']=labels[m+'pg']+'数'
 for m in ['fgpct','twpct','thpct','ftpct','ts','efg','wpct']:labels[m]+='(%)'
 labels['mp']='总出场时间(分钟)';labels['mppg']='场均出场时间(分钟)';labels['pts']='总得分'
 rows={};stats=Counter();used=set()
 if not nba:
  eng={r['uid']:r['英文候选'] for r in data(a/'全部球员名单.csv')}
  abbr={(r['赛季'],r['球队ID']):r['英文简称候选'] for r in data(a/'全部球队及历史名称映射.csv')}
 def key(r):return r['赛季'],r['赛事阶段'],r[idcol]
 def process(k,base,v,refs,ranks):
  s,stage,u=k;assert k not in rows
  if nba and s==now and stage==reg:
   original=set(v);v=latest[u].copy()
   for m in ['hw','hl','aw','al']:v.pop(m,None)
   assert not original-set(v),(k,original-set(v))
   refs={};ranks={}
   for m in v:
    if player and m not in ['dd','td','high','gs','pm']:
     refs[m]=(url('leaders'),'NBA官网累计优先，逐场对照，比例及场均复算',moore)
    else:refs[m]=(moore,'逐场技术表汇总',url('stand') if not player and m in ['pts','lost','w','l','g','net','ptspg','lostpg'] else '')
   base['实际覆盖范围']='截至'+cut+'美东'
  elif nba and player:
   z=extra.get(k,{})
   if z and v.get('g')==z['g'] and v.get('pts')==z['pts']:
    for m in ['pm','gs','high','mp']:
     if m not in v and z[m]!=None and (m!='mp' or z[m]>0):
      v[m]=float(z[m]);refs[m]=(moore,'逐场复算，出场及总分一致','')
      if m=='mp' and v['g']:v['mppg']=v[m]/v['g'];refs['mppg']=refs[m]
  elif not nba:
   prefix='P' if player else 'T';logs=extra.get((prefix,*k),[])
   if logs and len(logs)==v.get('g') and len({r['日期'] for r in logs})==len(logs) and sum(int(r['pts']) for r in logs)==v.get('pts') and all(r['公式通过']=='True' and all(r[m] for m in shots) for r in logs):
    log=cbalogs['log'+prefix+s[:4]+('_1_' if stage==reg else '_2_')+u]
    z=derived(dict({m:sum(int(r[m]) for r in logs) for m in shots},pts=v['pts'],g=v['g']))
    for m in z.keys()-v.keys():v[m]=z[m];refs[m]=(log,'官网逐场投篮与出场、总分核对',refs['pts'][0])
  if not player and 'pts' in v and 'lost' in v and 'net' not in v:
   v['net']=v['pts']-v['lost'];refs['net']=(refs['pts'][0],'得分减失分',join([refs['pts'][2],refs['lost'][0],refs['lost'][2]]))
   if v.get('g'):v['netpg']=v['net']/v['g'];refs['netpg']=refs['net']
  if not player and v.get('g') and 'w' in v and 'wpct' not in v:v['wpct']=100*v['w']/v['g'];refs['wpct']=refs['w']
  if not nba:
   if player:base['球员英文名候选']=eng.get(u,'')
   base['球队英文简称候选']='|'.join(abbr.get((s,t),'') for t in (base['归属球队编号'] if player else u).split('|'))
  if player:
   if nba and u in names:
    base['球员别名']=join([base[nc],base['球员别名']]).replace(' | ','|');base[nc]=names[u]
   base['球队中文名']='|'.join(teamnames.get((s,t),teamnames.get(('1953-54',t),t) if nba and t=='BLB' else t) for t in base['归属球队编号'].split('|'))
  if nba and s==now:base['实际覆盖范围']='截至'+cut+'美东'
  base['赛季']=full(s);base['赛季起始年']=s[:4];base['赛季结束年']=str(int(s[:4])+1)
  base['数据截止日期']=cut;base['时区']='美东' if nba else '北京'
  if 'pts' in v and v.get('g'):base['场均得分展示']=one(str(v['pts']),str(v['g']))
  if player and nba and (s,stage)==('2021-22',reg) and u in shown:
   assert base['场均得分展示']==shown[u],(base,u)
   base['端内名次依据']='用户提供的21/22常规赛得分榜截图'
  check(v);assert set(v)==set(refs)
  used.update(v)
  rows[k]=(base,v,refs,ranks)
 for k,block in groupby(data(src/title),key):
  v={};refs={};ranks={}
  for r in block:
   m=r['统计指标代码'];assert m not in v and r['数据来源'].startswith('http')
   v[m]=float(r['统计值']);refs[m]=(r['数据来源'],r['统计方法'],r['对照来源'])
   if r['名次']:ranks[m]=r['名次']
   stats['原指标']+=1
  base={c:r[c] for c in list(r)[:list(r).index('统计指标代码')]+['实际覆盖范围','数据核验状态']}
  process(k,base,v,refs,ranks)
 if nba and player:
  for r in data(a/'全部球员名单.csv'):
   u=r['uid'];k=(now,reg,u)
   if u in latest and k not in rows:
    process(k,dict(联赛代码=l,赛事阶段=reg,球员编号=u,球员原文名=r['en'],球员中文名=r['zh'],归属球队编号=clubs[u],球员别名=r['aliases'],球员出生日期=r['birth'],名称映射状态='音译候选',数据核验状态='已通过'),{}, {},{})
  assert sum(k[:2]==(now,reg) for k in rows)==len(latest)
  verified=sorted((rows['2021-22',reg,u] for u in shown),key=lambda x:(float(x[0]['场均得分展示']),x[1]['pts']),reverse=True)
  assert [r[0]['球员编号'] for r in verified]==list(shown)
  for j,r in enumerate(verified,1):r[0]['端内得分名次']=j
 # Competition ranks use actual ratios before display rounding.
 groups=defaultdict(list)
 for k in rows:groups[k[:2]].append(k)
 for (s,stage),ks in groups.items():
  for m in app+['pts','fg','th','ft']:
   def value(k):
    v=rows[k][1]
    if m.endswith('pg'):return v[m[:-2]]/v['g']
    if m.endswith('pct'):return v[m[:-3]]/v[m[:-3]+'a']
    return v[m]
   prev=None
   for j,k in enumerate(sorted((k for k in ks if m in rows[k][1]),key=value,reverse=True),1):
    if value(k)!=prev:rank=j;prev=value(k)
    if m in app:rows[k][0][labels[m]+'全量排名']=rank
    if nba and s==now and stage==reg and m in ('pts','ptspg','fg','th','ft'):rows[k][3][m]=rank
 order=list(dict.fromkeys(app+['g','pts','lostpg','netpg','mppg']+list(labels)))
 order=[m for m in order if m in used];assert used==set(order),used-set(order)
 keys=['联赛代码','赛季','赛事阶段',nc]+(['球队中文名'] if player else [])+(['端内得分名次','端内名次依据'] if player and nba else [])+['场均得分展示']+[labels[m] for m in order]+[labels[m]+'全量排名' for m in app]
 keys=list(dict.fromkeys(keys+[c for r,_,_,_ in rows.values() for c in r]+['原口径名次','数据来源','统计方法','对照来源','指标信源对应']))
 def render():
  for k in sorted(rows,key=lambda k:(-int(k[0][:4]),[reg,'季后赛','总决赛','附加赛','杯赛决赛'].index(k[1]),rows[k][0].get('端内得分名次',999),rows[k][0].get('场均得分全量排名',99999),k[2])):
   b,v,refs,ranks=rows[k];groups=defaultdict(list)
   for m in order:
    if m in v:groups[refs[m]].append(m)
   urls=[];methods=[];compare=[];mapping={}
   for (primary,method,other),ms in groups.items():
    indices=[]
    for bucket,items in [(urls,[primary]),(methods,[method]),(compare,other.split(' | ') if other else [])]:
     for item in items:
      if item not in bucket:bucket.append(item)
     indices.append([bucket.index(item)+1 for item in items])
    mapping[','.join(ms)]=[indices[0][0],indices[1][0],indices[2]]
   row={**b,**{labels[m]:fmt(v[m]) for m in order if m in v},'原口径名次':dump(ranks),'数据来源':join(urls),'统计方法':join(methods),'对照来源':join(compare),'指标信源对应':dump(mapping)}
   assert max(len(str(x)) for x in row.values())<32767
   yield [row.get(c,'') for c in keys]
 save(dst/title,keys,render())
 # Compare every serialized metric and mapping with the source groups.
 seen=set()
 for r in data(dst/title):
  k=(short(int(r['赛季起始年'])),r['赛事阶段'],r[idcol]);b,v,refs,ranks=rows[k]
  assert k not in seen and r['赛季']==full(k[0]);seen.add(k)
  assert all(r[labels[m]]==fmt(x) for m,x in v.items()) and json.loads(r['原口径名次'])==ranks
  sources,methods,contrast=[r[f].split(' | ') for f in ['数据来源','统计方法','对照来源']]
  rebuilt={m:(sources[i-1],methods[j-1],join([contrast[t-1] for t in ts])) for ms,(i,j,ts) in json.loads(r['指标信源对应']).items() for m in ms.split(',')}
  assert rebuilt=={m:(u,h,join(c.split(' | '))) for m,(u,h,c) in refs.items()},k
  stats['新指标']+=len(v);stats['得分']+=int('pts' in v)
 assert seen==rows.keys() and len(seen)<1000000
 stats.update(记录=len(rows),实体=len({k[2] for k in rows}),指标数=len(used),赛季=len({k[0] for k in rows}))
 print(l,kind,stats,flush=True)
 return rows,stats,{m:labels[m] for m in order}
cbalogs={r['缓存键']:r['URL'] for r in data(root/'CBA/审核资料/来源与快照.csv') if r['缓存键'].startswith('log')}
def details(a,out,people,teams,p,t,clubs,schedule):
 import duckdb
 def refresh(name,test,new):
  rs=data(a/(name+'.csv'))
  from itertools import chain
  save(out/(name+'.csv'),list(next(data(a/(name+'.csv')))),chain((r.values() for r in rs if not test(r)),new))
 def latest(r):return r['y']=='2027' and r['s']==reg
 def person(u):return people[now,reg,u][0]
 refresh('NBA官网球员对照',latest,([2027,reg,u,r[2],r[4],*[p[u][k] for k in 'g fg fga th tha ft fta trb orb drb ast stl blk tov pf pts mp'.split()]] for r in load('leaders')['resultSet']['rowSet'] for u in ['N'+str(r[0])]))
 game=Counter();pts=Counter();n=Counter();logs=[]
 pairs={r['id']:r for r in schedule if latest(r)}
 for r in data(live/'PlayerStatistics.csv'):
  if r['gameType']!='Regular Season':continue
  if not r['numMinutes'] and not int(r['points']) and not any(int(r[c]) for c in cols) and not r['startingPosition']:continue
  u='N'+r['personId'];i=r['gameId'];g=pairs[i];tm=g['h' if int(r['home']) else 'a']
  game[u]+=1;pts[u]+=int(r['points']);n[i,tm]+=1
  if g['day']<='2026-12-17':continue
  v=dict(zip(metrics,[r[c] for c in cols]))
  logs.append([i,tm,g['day'],r['home'],r['personId'],r['firstName']+' '+r['lastName'],r['playerteamId'],r['playerteamCity'],r['playerteamName'],r['numMinutes'],r['comment'],r['startingPosition'],r['points'],*[v[c] for c in 'fg fga th tha ft fta trb orb drb ast stl blk tov pf'.split()],r['plusMinusPoints']])
 save(out/'新增个人明细.csv','id tm day hm personId nm playerteamId playerteamCity playerteamName numMinutes comment startingPosition pts fg fga th tha ft fta trb orb drb ast stl blk tov pf pm'.split(),logs)
 duckdb.sql(f"""copy (select * from '{a}/球员逐场技术统计.parquet' where day<='2026-12-17'
 union all select 2027,'常规赛',id::bigint,tm,day::date,hm::int,NULL,personId::bigint,nm,playerteamId::bigint,playerteamCity,playerteamName,numMinutes,comment,startingPosition,pts::int,fg::int,fga::int,th::int,tha::int,ft::int,fta::int,trb::int,orb::int,drb::int,ast::int,stl::int,blk::int,tov::int,pf::int,pm::int,cast(numMinutes as double),true,false from read_csv('{out}/新增个人明细.csv',all_varchar=true))
 to '{out}/球员逐场技术统计.parquet' (format parquet)""")
 assert duckdb.sql(f"""select count(distinct id),sum(pts) from '{out}/球员逐场技术统计.parquet' where y=2027 and s='常规赛'""").fetchall()[0]==(424,95573)
 refresh('得分候选与逐场对照',latest,([2027,reg,u,person(u)['球员原文名'],person(u)['球员中文名'],pts[u],'',v['pts'],v['pts'],game[u],'',v['g'],v['g']] for u,v in p.items()))
 refresh('球队得分赛季对照',lambda r:r['y']=='2027',([2027,c,v['g'],'',v['pts'],'',v['pts'],'',0,'true','true'] for c,v in t.items()))
 additions=[]
 for r in data(live/'TeamStatistics.csv'):
  if r['gameType']!='Regular Season':continue
  i=r['gameId'];g=pairs[i]
  if g['day']<='2026-12-17':continue
  tm,opp=(g['h'],g['a']) if int(r['home']) else (g['a'],g['h'])
  v=dict(zip(metrics,[r[c] for c in cols]));x=r['teamScore']
  additions.append([i,2027,reg,g['day'],tm,opp,x,r['opponentScore'],r['home'],'H','Moore+ESPN','',x,n[i,tm],'true',0,x,*[r[c] for c in 'q1Points q2Points q3Points q4Points otAllPoints teamScore'.split()],*[v[c] for c in 'fg fga th tha ft fta trb orb drb ast stl blk tov pf'.split()],*[r[c] for c in 'pointsFastBreak pointsInThePaint pointsSecondChance pointsFromTurnovers'.split()]])
 refresh('逐场得分及投篮复核',lambda r:r['day']>'2026-12-17',additions)
 duckdb.sql(f"""copy (select uid,en,zh,s,count(*) seasons,count(pts) checked_seasons,sum(pts) checked_points,max(high) checked_high from '{out}/查询索引.csv' where kind='球员' group by all order by s,checked_points desc) to '{out}/球员生涯得分已核小计.csv' (format csv,header true)""")

def build(l,source=None):
 a=root/l/'审核资料';src=source or work/l/'当前交付';out=work/l/'build';dst=out/'当前交付';dst.mkdir(parents=True,exist_ok=True)
 p,t,clubs=current(a,out) if l=='NBA' else ({},{},{})
 tn,schedule=standings(l,a,src,dst,t);extra=supplements(l,a)
 teams,tt,tm=wide(l,'球队',src,dst,a,tn,t,clubs,extra)
 people,pp,pm=wide(l,'球员',src,dst,a,tn,p,clubs,extra)
 save(out/'宽表指标映射.csv',['榜单','指标代码','正式字段','端内截图名称'],([kind,m,label,fields[app.index(m)] if l=='NBA' and kind=='球员' and m in app else ''] for kind,table in [('球队',tm),('球员',pm)] for m,label in table.items()))
 (out/'counts.json').write_text(dump([tt,pp]))
 nba=l=='NBA';label='查询索引' if nba else '查询核验索引'
 metrics=sorted(set(tm)|set(pm))
 def index():
  for n,rs in [('球队',teams),('球员',people)]:
   for (s,st,u),(b,v,_,_) in rs.items():
    nums=[fmt(v[m]) if m in v else '' for m in metrics]
    if nba:yield [n,int(s[:4])+1,st,u,*nums,b[n+'中文名'],b[n+'原文名'],b.get('端内得分名次','')]
    else:yield ['P' if n=='球员' else 'T',s,st,u,b[n+'中文名'],*nums]
 save(out/(label+'.csv'),['kind','y','s','uid',*metrics,'zh','en','截图名次'] if nba else ['类别','赛季','阶段','编号','名称',*metrics],index())
 if nba:
  details(a,out,people,teams,p,t,clubs,schedule)
  keys=list(schedule[0])[:21]+['对照来源']
  assert len(set(r['id'] for r in schedule))==len(schedule)
  save(out/'逐场赛果.csv',keys,([r.get(k,'') for k in keys] for r in schedule))
  for title,values in [('赛季清单',[2027,reg,424,95573,'2026-10-20',cut,500,95573,0,500,30,95573,0]),('NBA得分终审赛季对照',[2027,reg,424,'2026-10-20',cut,95573,500,95573,0,500,30,95573,0])]:
   f=title+'.csv';rs=list(data(a/f));save(out/f,list(rs[0]),(values if list(r.values())[:2]==['2027',reg] else r.values() for r in rs))
  f='NBA得分终审名次.csv';rs=list(data(a/f))
  rr=[list(r.values()) for r in rs if (r['season'],r['s'])!=(now,reg)]
  rr.extend([now,reg,u,b['球员原文名'],b['球员中文名'],v['pts'],rank['pts'],url('leaders')] for (s,st,u),(b,v,_,rank) in people.items() if (s,st)==(now,reg))
  save(out/f,list(rs[0]),rr)
 else:
  for s,st,u,g in [('2004-05',reg,'100003628',31),('2004-05','季后赛','100003741',3),('2005-06','季后赛','100003382',3),('2006-07','季后赛','907649',8)]:
   assert people[s,st,u][1]['g']==g
 stats=defaultdict(Counter)
 for r in schedule:
  k=(short(int(r['y'])-1),r['s']) if nba else (r['赛季'],r['阶段'])
  stats[k].update(场次=1,赛果分=sum(int(r[c]) for c in (['hp','ap'] if nba else ['主分','客分'])))
 for n,rs in [('球队',teams),('球员',people)]:
  for (s,st,u),(b,v,_,_) in rs.items():
   z=stats[s,st];z[n]+=1;z[n+'有得分']+=int('pts' in v);z[n+'分']+=int(v.get('pts',0))
 hdr='场次 赛果分 球队 球队有得分 球队分 球员 球员有得分 球员分'.split()
 save(out/'本轮覆盖.csv',['赛季','阶段',*hdr,'球队减赛果','球员减赛果'],([full(s),st,*[z[c] if c in z else '' for c in hdr],*[z[n+'分']-z['赛果分'] if z['场次'] and z[n+'有得分'] else '' for n in ['球队','球员']]] for (s,st),z in sorted(stats.items())))
 pending=[];f='待复核及未取得.csv'
 for r in data(a/f):
  typ,s,st,u,m=list(r.values())[:5]
  rs=people if typ in ['球员','P'] else teams
  if m not in rs.get((s,st,u),(None,{}))[1]:pending.append(r)
 save(out/'本轮剩余待核.csv',list(next(data(a/f))),(r.values() for r in pending))
 sizes={};mapping=[]
 for f in sorted(dst.glob('*.csv')):
  seen=set();years=set();kind='球员' if '球员' in f.name else '球队'
  for r in data(f):
   k=(r['赛季'],r['赛事阶段'],r[kind+'编号']);assert k not in seen and r['数据来源'].startswith('http')
   seen.add(k);years.add(int(r['赛季起始年']));assert k[0]==full(short(int(r['赛季起始年'])))
  assert years==set(range(1946 if nba else 1995,2027))
  sizes[f.stem[3:]]=len(seen)
  for c in r:mapping.append([f.name,c,'文本' if c in ['赛季','联赛代码','赛事阶段','时区','近10场战绩','连胜连败','分区','赛区','赛季结果','季后赛资格','简称'] or re.search('编号|名$|名依据|来源|方法|信源|状态|范围|日期|原口径|候选',c) else '数值',c])
 save(out/'字段映射.csv',['文件','列名','建议类型','目标字段'],mapping)
 save(out/'增量入库清单.csv',['文件','行数','候选主键','范围','处理'],([l+k+'.csv',v,'联赛代码+赛季+赛事阶段+'+k[:2]+'编号','全量宽表','待比库，未写入'] for k,v in sizes.items()))
 z=stats[now,reg]
 report=f"""# {l} 历史数据验收报告

截至 {cut}（{'美东' if nba else '北京'}），覆盖 {min(years)}-​​{min(years)+1} 至 2026-2027 共 {len(years)} 季。逐场赛果 {len(schedule):,} 场。本季常规赛 {z['场次']} 场，赛果 {z['赛果分']} 分，球队 {z['球队分']} 分，已核个人 {z['球员分']} 分。

|文件|数据行|含总得分行|统计值数|
|---|---:|---:|---:|
|球队排名榜|{len(tn)}|—|—|
|球队统计榜|{tt['记录']}|{tt['得分']}|{tt['新指标']}|
|球员统计榜|{pp['记录']}|{pp['得分']}|{pp['新指标']}|

## 使用说明

原长表包含 {pp['原指标']:,} 个球员统计值。现每个联赛、赛季、阶段、实体一行。赛季使用带“赛季”后缀的完整年份文本。CSV 为 UTF-8 BOM。已逐行回读指标、主键、来源和赛季连续性。导入时编号及赛季按文本读取。未连接或写入数据库。

球员榜前部对应截图可见的 13 项。得分等计数按场均展示，另列累计，百分比按 0 至 100，排名榜胜率按 0 至 1。场均得分展示由总分除以出场四舍五入到一位。全量排名按未舍入值降序，同值同名次，不设出场及出手门槛。端内其余规则未核实。总决赛属于季后赛，勿重复累加。胜差按分区或联赛计算。空白表示缺失、待核或不适用，不能补零。

数据来源、统计方法、对照来源按空格竖线空格分隔。指标信源对应中每组代码对应主来源序号、方法序号及对照来源序号列表，均从 1 开始。代码见审核资料/宽表指标映射.csv。原口径名次保留原有名次，本季更新项按最新累计复算。

审核资料/本轮覆盖.csv 列出逐季分差，无独立赛果的子集留空。旧待核清单中仍有 {len(pending):,} 项未在宽表匹配，详见本轮剩余待核.csv。原始采集明细、旧审核文档和待复核及未取得.csv 保留原批次口径。以本轮覆盖、当前交付及本次更新的查询索引为准。
"""
 if nba:report+='\n本季新增 26 场。个人得分逐场合计与官网相符，其他冲突优先官网，见 NBA新赛季官网与逐场差异.csv。端内得分名次仅标注截图可见的 2021-2022 常规赛 12 人，展示分相同按总分降序可复现截图，不外推为通用排名规则。早期含 BAA。\n'
 else:report+='\n本轮覆盖及近期战绩使用本轮优先赛果.csv，保留原比分。已复查指定四场优先比分和四名球员出场。历年球队与个人差额保留，不向球员摊分。CBA 字段参照 NBA 截图，未取得独立端内榜单规则。\n'
 (dst/(l+'验收报告.md')).write_text(report.replace('\u200b',''))
 print(sizes,z,len(pending),flush=True)
def publish(l):
 from datetime import datetime
 d=root/l;a=d/'审核资料';out=work/l/'build';backup=work/l/'原审核';backup.mkdir(exist_ok=True)
 def copy(f,dest):
  if dest.exists() and dest.parent==a and not (backup/dest.name).exists():shutil.copy2(dest,backup/dest.name)
  tmp=dest.with_suffix(dest.suffix+'.new')
  shutil.copy2(f,tmp);os.replace(tmp,dest)
 assert (out/'当前交付'/(l+'验收报告.md')).exists()
 for f in [*out.glob('*.csv'),*out.glob('*.parquet')]:copy(f,a/f.name)
 for f in (out/'当前交付').glob(l+'*'):copy(f,d/'当前交付'/f.name)
 manifest=a/'批次清单.json'
 sizes={p.stem[3:]:sum(1 for r in data(p)) for p in (d/'当前交付').glob('*.csv')}
 meta={'生成':datetime.now().astimezone().isoformat(),'正式行数':sizes,'数据库':'未连接，未写入','美东截止' if l=='NBA' else '北京截止':cut}
 hashes={}
 for f in d.rglob('*'):
  if f.is_file() and f!=manifest and not f.name.startswith('.'):
   with f.open('rb') as h:hashes[str(f.relative_to(d if l=='NBA' else root))]=hashlib.file_digest(h,'sha256').hexdigest()
 meta['SHA256' if l=='NBA' else '文件SHA256']=hashes
 manifest.write_text(json.dumps(meta,ensure_ascii=False,indent=2))
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(description='从已核长表和本轮固定快照重建篮球宽表')
 parser.add_argument('leagues',nargs='*')
 parser.add_argument('--publish',action='store_true')
 args=parser.parse_args()
 for l in args.leagues or ['CBA','NBA']:
  if l not in ('NBA','CBA'):parser.error(l)
  build(l)
  if args.publish:
   if l=='CBA' and any(r['日期']>cut for r in data(root/l/'审核资料/逐场赛果.csv')):
    raise RuntimeError('正式赛果晚于重建批次，不能用旧批次覆盖')
   publish(l)

platform_specs={
'NBA球员':('得分 篮板 助攻 投篮命中率 两分命中率 三分命中率 三分命中数 罚球命中数 罚球命中率 进攻篮板 防守篮板 抢断 盖帽 失误 犯规 两双次数 三双次数 出场时间 助攻失误比 前场篮板率 后场篮板率 篮板率 有效命中率 真实命中率 正负值','ptspg trbpg astpg fgpct twpct thpct thpg ftpg ftpct orbpg drbpg stlpg blkpg tovpg pfpg dd td mppg at orbr drbr trbr efg ts pm'),
'NBA球队':('得分 失分 篮板 助攻 投篮数 投篮命中率 投篮命中数 两分出手 两分命中率 两分命中数 三分出手 三分命中 三分命中率 罚球命中数 罚球命中率 进攻篮板 防守篮板 抢断 盖帽 失误 个人犯规 助攻失误比 有效命中率 真实命中率','ptspg lostpg trbpg astpg fgapg fgpct fgpg twapg twpct twpg thapg thpg thpct ftpg ftpct orbpg drbpg stlpg blkpg tovpg pfpg at efg ts'),
'CBA球员':('得分 篮板 助攻 抢断 盖帽 失误 进攻篮板 防守篮板 场均出手数 三分命中率 三分命中数 罚球命中率 罚球命中数 出场时间 投篮命中率 正负值 犯规 进攻率 防守率 助攻失误比 使用率 真实命中率 有效命中率 两双 三双 技术犯规 篮板率 进攻篮板率 防守篮板率 失误率','ptspg trbpg astpg stlpg blkpg tovpg orbpg drbpg fgapg thpct thpg ftpct ftpg mppg fgpct pm pfpg ort drt at usg ts efg dd td tech trbr orbr drbr toper'),
'CBA球队':('得分 失分 篮板 助攻 失误 犯规 盖帽 进攻篮板 防守篮板 投篮命中率 三分命中率 三分命中数 两分命中率 罚球数 罚球命中率 进攻效率 防守效率 助攻率 失误率 助攻失误比 真实命中率 有效命中率 球员技术犯规 教练技术犯规 快攻命中率 快攻得分 利用对方失误得分','ptspg lostpg trbpg astpg tovpg pfpg blkpg orbpg drbpg fgpct thpct thpg twpct ftapg ftpct ort drt aper toper at ts efg tech ctech fbp fast offturn')}
def upgrade():
 import io,zipfile
 w=root/'.cache/复核1222'
 urls=json.loads((w/'urls').read_bytes())
 official={}; extra=defaultdict(dict); esp={}
 reb=rebound_inputs(w); valid=set()
 for f in w.glob('*.json'):
  d=json.loads(f.read_bytes())
  for z in d['resultSet']['rowSet']:
   official[d['parameters']['Season'][:4],reg if f.name.startswith('R') else '季后赛','N'+str(z[0])]=({m:z[i] for m,i in zip(['g','pts']+metrics,[5,24,7,8,10,11,13,14,*range(16,24)])},urls[f.name])
 for f in w.glob('esp[0-9][0-9][0-9][0-9]'):
  for c in json.loads(f.read_bytes()).get('children',[]):
   for e in c['standings']['entries']:
    esp[f.name[-4:],reg,ab(e['team']['abbreviation'])]={v['name']:v.get('value') for v in e['stats']}
 for prefix,log,labels in [('playersoffensive','poffensive.log',{'回合占有率':'usg','失误率':'toper'}),('playersdefense','pdefense.log',{'进攻篮板率':'orbr','防守篮板率':'drbr'}),('teamssummary','sums',{'百回合得分':'ort','百回合失分':'drt'}),('teamsfour-factors','fourlog',{'失误率':'toper'})]:
  template=(w/log).read_text().splitlines()[0]
  for f in w.glob(prefix+'????_?'):
   y,m=f.name[-6:].split('_'); d=json.loads(f.read_bytes()); v=d['txt'].splitlines(); n=len(d['links']); player=prefix.startswith('p')
   url=re.sub('matchTypeId=.', 'matchTypeId='+m,re.sub('season=....','season='+y,template))
   ids=[x.split('/')[-2] for x,_ in d['links']]
   for label,code in labels.items():
    if label not in v or not n:continue
    i=v.index(label)
    vals=[x[:-1] for x in v[i+1:i+2*n+4] if re.fullmatch(r'\d+(?:\.\d+)?%',x)] if player else [x.rstrip('%') for x in v[i+n+2:i+2*n+2]]
    if len(vals)!=n or not all(re.fullmatch(r'\d+(?:\.\d+)?',x) for x in vals) or not any(map(float,vals)):continue
    for j,u in enumerate(ids):
     if ids.count(u)!=1:continue
     g=v[v.index('场数')+1+int(not player)+j] if '场数' in v else None
     extra[y,reg if m=='1' else '季后赛',u][code]=(float(vals[j]),url,g)
 bid={r['uid']:r['bid'] for r in data(w/'NBA/审核资料/全部球员名单.csv') if r['bid']}
 adv=defaultdict(list); tot=defaultdict(list)
 bref='https://www.kaggle.com/datasets/sumitrodatta/nba-aba-baa-stats'
 with zipfile.ZipFile(w/'bref.zip') as z:
  for table,dst in [('Advanced',adv),('Player Totals',tot)]:
   for row in csv.DictReader(io.TextIOWrapper(z.open(table+'.csv'),encoding='utf-8-sig')):
    if row['lg'] in ['NBA','BAA']:dst[str(int(row['season'])-1),row['player_id'],row['g']].append(row)
 for l in ['NBA','CBA']:
  src=w/'原版'/l if l=='NBA' else w/'wideC'
  a=w/l/'审核资料';out=w/l/'当前交付'
  changes=[];mapping=[];counts=Counter();sizes=Counter();updates={};checks=Counter()
  for k in ['球队','球员']:
   name=l+k+'统计榜.csv'
   rows=list(data(src/'当前交付'/name))
   labels,codes=[s.split() for s in platform_specs[l+k]]
   cols={r['指标代码']:r['正式字段'] for r in data(src/'审核资料/宽表指标映射.csv') if r['榜单']==k}
   pct=set('fgpct twpct thpct ftpct trbr orbr drbr efg ts'.split())
   if k=='球员':pct.add('toper')
   spec=dict(zip(codes,labels,strict=True))
   for c,h in spec.items():
    unit='百分比' if c in pct else '场均分钟' if c=='mppg' else '场均' if c.endswith('pg') else '累计' if c in 'dd td pm tech ctech fast offturn'.split() else '数值'
    mapping.append([k,h,c,cols.get(c,h+'原值'),'端内'+h,unit,'升序' if c in ['lostpg','drt'] else '降序'])
   orig=list(rows[0]);pos=orig.index('场均得分展示')
   headers=orig[:pos]+['端内'+h for h in labels]+[h+'原值' for c,h in spec.items() if c not in cols]+orig[pos:]+['补充信源与公式','本轮复核','本轮缺项','复核日期']
   groups=defaultdict(list)
   for r in rows:
    y,s,u=key=(r['赛季起始年'],r['赛事阶段'],r[k+'编号']);g=r['出场']
    sizes[k,y,s]+=1; refs={}; notes=[];edit={}
    v={c:float(r[h]) for c,h in cols.items() if r.get(h)}
    if l=='NBA' and k=='球员':
     if key in official:
      vals,link=official[key]
      for c,x in vals.items():
       if x is not None and v.get(c)!=x:edit[c]=x
      notes.append('NBA官网累计核对');refs['官网核对']=link
     if s==reg and u in bid:
      b=y,bid[u],g
      if len(tot[b])==1 and tot[b][0]['pts'].isdigit() and v.get('pts')==int(tot[b][0]['pts']):
       notes.append('历史总分一致');refs['历史总分']=bref
       if len(adv[b])==1:
        for c in ['orb','drb','trb']:
         x=adv[b][0][c+'_percent']
         if re.fullmatch(r'\d+(?:\.\d+)?',x):v[c+'r']=float(x);refs[c+'r']=bref
    if l=='NBA' and k=='球队':
     if key in esp:
      e=esp[key]
      notes.append('ESPN胜负得失分一致' if all(e.get(a1)==v.get(a2) for a1,a2 in zip(['wins','losses','pointsFor','pointsAgainst'],['w','l','pts','lost'])) else 'ESPN待查')
      refs['ESPN']=urls.get('esp'+y,'https://site.api.espn.com/apis/v2/sports/basketball/nba/standings?season='+str(int(y)+1))
     if y=='2026' and s==reg and v['trb']!=v['orb']+v['drb']:
      edit['trb']=v['orb']+v['drb'];link='进攻篮板+防守篮板，不含额外团队篮板'
    if edit:
     for c,x in edit.items():changes.append([k,y,s,u,c,v.get(c),x,link])
     old=v.copy();v.update(edit);derived(v)
     updates[k,r['赛季结束年'],s,u]={c:fmt(x) for c,x in v.items() if c in cols and old.get(c)!=x}
     for c,x in updates[k,r['赛季结束年'],s,u].items():r[cols[c]]=x;refs[c]=link
    if l=='CBA':
     for c,(x,url,gp) in extra[key].items():
      if c in spec and (gp is None or gp==g) and (c not in ['ort','drt'] or x>0):
       v[c]=x;refs[c]=url
     if refs:notes.append('CBA官网进阶表')
    teamkey=(l,y,s,r.get('归属球队编号',u))
    if teamkey in reb:
     n,t,o,d,oo,od,ref=reb[teamkey]
     if k=='球队' and n==v.get('g') and o==v.get('orb') and d==v.get('drb'):valid.add(teamkey)
     if k=='球员' and teamkey in valid and v.get('mp') and v.get('g',0)<=n:
      for field,den in [('trb',o+d+oo+od),('orb',o+od),('drb',d+oo)]:
       code=field+'r'
       if field not in v or code in v or (l=='CBA' and field!='trb'):continue
       ratio=100*v[field]*t/(v['mp']*den)
       if 0<=ratio<=100:
        v[code]=ratio;refs[code]=[ref,'估算，100×个人篮板×球队比赛分钟/(个人分钟×对应可争篮板)',t,den]
    if edit:notes.append('补充信源覆盖原对应')
    if v.get('tov') and 'ast' in v:v['at']=v['ast']/v['tov'];refs['at']='助攻/失误'
    if 'aper' in spec and v.get('fg') and 'ast' in v:v['aper']=100*v['ast']/v['fg'];refs['aper']='100×助攻/投篮命中'
    missing=[]
    for c,h in spec.items():
     if c not in cols:r[h+'原值']=fmt(v[c]) if c in v else ''
     if c not in v:missing.append(h);r['端内'+h]='';continue
     counts[k,y,s,h]+=1
     x=Decimal(str(v[c]))
     if c.endswith('pg') and c[:-2] in v and v.get('g'):x=Decimal(str(v[c[:-2]]))/Decimal(str(v['g']))
     r['端内'+h]=str(x.quantize(Decimal('.1'),rounding=ROUND_HALF_UP))+('%' if c in pct else '')
    r.update(补充信源与公式=dump(refs),本轮复核='、'.join(notes),本轮缺项='、'.join(missing),复核日期='2026-12-22')
    checks.update(notes);groups[y,s].append(r)
   for group in groups.values():
    for h in cols.values():
     if h+'全量排名' not in headers:continue
     values=sorted([float(r[h]) for r in group if r[h]],reverse=True)
     ranks={x:i+1 for i,x in reversed(list(enumerate(values)))}
     for r in group:r[h+'全量排名']=ranks[float(r[h])] if r[h] else ''
   save(out/name,headers,([r[h] for h in headers] for r in rows))
  if l=='NBA':
   p='查询索引.csv';idx=list(data(src/'审核资料'/p))
   for r in idx:r.update(updates.get((r['kind'],r['y'],r['s'],r['uid']),{}))
   save(a/p,list(idx[0]),(r.values() for r in idx))
   p='NBA球队排名榜.csv';stand=list(data(src/'当前交付'/p))
   for r in stand:
    if r['净胜分']=='0' and not r['场均净胜分']:r['场均净胜分']='0'
   save(out/p,list(stand[0]),(r.values() for r in stand))
  save(a/'平台指标.csv','榜单 指标 代码 原始字段 展示字段 单位 排序'.split(),mapping)
  save(a/'平台覆盖.csv','榜单 起始年 阶段 指标 已有行 范围行'.split(),([k,y,s,h,counts[k,y,s,h],n] for (k,y,s),n in sorted(sizes.items()) for kind,h,*_ in mapping if kind==k))
  save(a/'平台修订.csv','榜单 起始年 阶段 ID 字段 原值 新值 依据'.split(),changes)
  print(l,len(mapping),len(changes),checks,flush=True)

def rebound_inputs(w):
 import duckdb
 result={}
 for y,s,tm,n,minutes,a,b,c,d in duckdb.sql(f"""
 with box as (select y,s,id,tm,sum(mins)/5 as t,sum(orb) o,sum(drb) d
 from '{w}/NBA/审核资料/球员逐场技术统计.parquet' where ok group by all)
 select a.y-1,a.s,a.tm,count(*),sum(round(a.t)),sum(a.o),sum(a.d),sum(b.o),sum(b.d)
 from box a join box b using(y,s,id) where a.tm<>b.tm group by all
 having min(a.t)>46 and min(b.t)>46 and max(abs(a.t-b.t))<1 and min(a.o+a.d)>0 and min(b.o+b.d)>0
 """).fetchall():
  result['NBA',str(y),s,tm]=(n,minutes,a,b,c,d,moore)
 for f in {p.name:p for base in [root/'.cache/cba',w] for p in base.glob('tot2????_?')}.values():
  y,m=f.name[-6:].split('_')
  def read(path):
   obj=json.loads(path.read_bytes());v=obj['txt'].splitlines()
   return {url.split('/')[-2]:[v[v.index(label)+1+i] for label in ['场数','时间','前板','后板']] for i,(url,_) in enumerate(obj['links'])} if '前板' in v else {}
  opp=read(f);own=read(f.with_name('tot1'+f.name[4:]))
  for u in own.keys()&opp.keys():
   if own[u][:2]!=opp[u][:2] or not all(x.isdigit() for x in own[u]+opp[u]):continue
   n,t,a,b,c,d=map(int,own[u]+opp[u][2:])
   if n and 39<=t/n<=60 and min(a,b,c,d)>0:
    result['CBA',y,reg if m=='1' else '季后赛',u]=(n,t,a,b,c,d,f'https://data-server.cbaleague.com/api/teams/basic-data?season={y}&matchTypeId={m}&statisticalDimension=2&selfOrOther=2&isAsc=false&sortStr=winRateSort&pageSize=650')
 return result

def supplement_cba_1222():
 """Rebuild staged CBA tables from the 2026-12-22 snapshots, leaving live tables untouched."""
 from contextlib import chdir
 with chdir(root/'.cache/deep'):
  from pathlib import Path
  import json,csv,re,collections
  from collections import defaultdict,Counter
  def read(f):return json.loads(f.read_bytes())
  def load(p):return list(csv.DictReader(open('original/'+p+'.csv',encoding='utf-8-sig')))
  games=load('审核资料/本轮优先赛果')
  index=defaultdict(list);members=defaultdict(set)
  for p in Path('.').glob('gameT*'):
   y,m,tid=p.name[5:].split('_')
   if y<'2017':continue
   for u in read(p):members[u.split('/')[6]].add((y,'常规赛' if m=='1' else '季后赛',tid))
  for g in games:index[g['赛季'][:4],g['阶段'],g['日期'],frozenset([g['主队ID'],g['客队ID']])].append(g)
  def parse(f):
   url,links,s=read(f);gid=f.name
   y,stage,_=next(iter(members[gid]))
   ids=frozenset(t[2] for t in members[gid])
   matches=index[y,stage,url[-10:],ids]
   if len(matches)!=1:return '日期对阵'
   g=matches[0];teams=[]
   for i,h in enumerate(s.split('比赛事件')[-1].split('历史数据缺失详情 >>>')[1:]):
    v=h.splitlines();pos=v.index('时间');n=v.index('得分')-pos-1
    names=v[pos-2-n:pos-2];pm=v[v.index('+/-')+1:v.index('+/-')+n+2];pts=v[v.index('得分')+1:v.index('得分')+n+2]
    side='主' if i==0 else '客'
    if names!=[x[1] for x in links[:n]]:return '名字'
    if int(pts[-1])!=int(g[side+'分']):return '比分'
    if len(pm)!=n+1 or not all(re.fullmatch('-?\\d+',x) for x in pm):return '空值'
    for j,(uid,_) in enumerate(links[:n]):
     counts=[v[v.index(h)+1+j] for h in ['得分','篮板','助攻','抢断','盖帽']]
     if all(c.isdigit() for c in counts):doubles[gid,uid]=sum(int(c)>=10 for c in counts)
    teams.append((g[side+'队ID'],[(u,name,int(pts[j]),int(pm[j])) for j,(u,name) in enumerate(links[:n])],sum(map(int,pm[:-1]))-5*(int(g[side+"分"])-int(g["客分" if not i else "主分"]))))
    links=links[n:]
   return g,teams
  out=Path('stage/当前交付');audit=Path('stage/审核资料')
  def write(p,h,rows):
   with p.open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(h);w.writerows(rows)
  # Link the association's game IDs through date, score and both season-specific team IDs.
  by_score=defaultdict(list);cross=defaultdict(Counter);hub={};seen=set()
  for g in games:by_score[g['赛季'][:4],g['阶段'],g['日期'],g['主分'],g['客分']].append(g)
  for f in sorted(Path('hub').glob('r20*')):
   y,m,_=f.name[1:].split('_');s='常规赛' if m=='1' else '季后赛'
   for r in read(f)[1]['data']:
    z=Path('hub/g'+str(r['gameId']))
    if z in seen or not z.exists():continue
    seen.add(z);url,doc=read(z);ab=sorted(doc['data'],key=lambda a:a['teamType']!='Home')
    if len(ab)!=2:continue
    gs=by_score[y,s,r['gameDate'],*(str(i['points']) for i in ab)]
    if len(gs)==1:
     for side,a in zip('主客',ab):cross[y,a['teamId']][gs[0][side+'队ID']]+=1
    hub[url]=(y,ab,gs)
  suspect=set();linked={};bad=Counter()
  for url,(y,ab,gs) in hub.items():
   ids=[cross[y,a['teamId']].most_common(1) for a in ab]
   matches=[g for g in gs if all(v and v[0][1]>=2 and v[0][0]==g[side+'队ID'] for side,v in zip('主客',ids))]
   if len(matches)!=1:bad[y,'篮协未匹配']+=1;continue
   g=matches[0];gid=g['比赛ID']
   assert gid not in linked
   linked[gid]=(url,ab)
  print('篮协',len(linked),bad,flush=True)
  excluded={};boxes={};doubles={};pm_compare=[]
  for key,t in members.items():
   f=Path('box')/key
   if not f.exists():continue
   try:res=parse(f)
   except (IndexError,ValueError):res='表格'
   if isinstance(res,str) or len(res[1])!=2:
    bad[next(iter(t))[0],res if isinstance(res,str) else '缺队']+=1;continue
   g,teams=res;gid=g['比赛ID']
   assert gid not in boxes
   url=read(f)[0];ev=Path('ev')/key;eu='';es=[]
   if ev.exists():
    u,b,events=read(ev)
    scores=re.findall(r'(?m)^(\d+)-(\d+)$',b)
    excluded[gid]=[g['赛季'],s,gid,g['日期'],g['主分']+'-'+g['客分'],'-'.join(scores[-1]) if scores else '',u]
    if scores and scores[-1]==(g['主分'],g['客分']) and len(events)>150 and all('第'+i+'节' in b for i in '一二三四'):
     excluded.pop(gid);eu=u;es=[(e,l) for e,l in events if '技术犯规' in e and '罚球' not in e]
   boxes[gid]=url,teams,eu,es
  print('技术表',len(boxes),bad,flush=True)
  team=defaultdict(dict);individual=defaultdict(dict);details=[];logs=[];tot=Counter();unmatched=Counter()
  finals={(r['赛季起始年'],r['球队编号']) for r in load('当前交付/CBA球队统计榜') if r['赛事阶段']=='总决赛'}
  for g in games:
   y,s,gid=g['赛季'][:4],g['阶段'],g['比赛ID']
   if y<'2017':continue
   url,teams,eu,es=boxes.get(gid,('',None,'',[]));assoc,ab=linked.get(gid,('',None))
   stages=[s]
   if s=='季后赛' and all((y,g[h+'队ID']) in finals for h in '主客'):stages+=['总决赛']
   for i,h in enumerate('主客'):
    tid=g[h+'队ID'];pts=int(g[h+'分']);rows=[];diff='';events=[];cnt=Counter();values={};sources={}
    if ab and all(str(a.get(code))=='0' for a in ab for code in ('fastBreakPoints','trunoversPoints')):
     suspect.add(gid)
    if ab and gid not in suspect:
     for code,field in [('fast','fastBreakPoints'),('offturn','trunoversPoints')]:
      v=ab[i].get(field)
      if str(v).isdigit() and 0<=int(v)<=pts:values[code]=int(v);sources[code]=assoc
    if teams:
     _,rows,diff=teams[i]
     if eu:
      for e,l in es:
       if l not in ('0','1'):cnt['未知']+=1;continue
       if int(l=='0')!=i:continue
       events.append(e)
       if e in ('教练自身技术犯规','教练技术犯规'):cnt['ctech']+=1
       elif e=='教练非自身技术犯规':cnt['other']+=1
       elif e.endswith('二级技术犯规'):cnt['two']+=1
       elif '教练' in e or '球队' in e or not e.endswith('技术犯规'):cnt['未知']+=1;unmatched[e]+=1
       else:
        cnt['tech']+=1
        who=re.sub('(?:一级)?技术犯规$','',e).replace('·','-')
        if gid in ('18493','18591') and tid=='29133' and who=='雅布赛莱':who='亚布塞莱'
        ids=[uid for uid,name,_,_ in rows if name.replace('·','-')==who]
        if not ids:
         ids=[uid for uid,name,_,_ in rows if name.replace('·','-').endswith('-'+who) or who.endswith('-'+name)]
        if not ids and assoc and Path('hub/p'+assoc.split('=')[-1]).exists():
         ref,doc=read(Path('hub/p'+assoc.split('=')[-1]))
         for side in doc['data']:
          if side['teamId']!=ab[i]['teamId']:continue
          for a in side['teamPlayerData']:
           parts=re.split('[-·]',a['playerName'].lstrip('*'))
           if who in parts:
            ids.extend(u for u,n,p,pm in rows if n in parts and str(p)==a['points'] and str(pm)==a['positiveNegativeValue'])
        if len(ids)==1:cnt['p'+ids[0]]+=1
        else:unmatched[e]+=1;cnt['未定位']+=1
      if not cnt['未知']:
       for c in ['tech','ctech']:values[c]=cnt[c];sources[c]=eu
     if diff and assoc:
      fich=Path('hub/p'+assoc.split('=')[-1])
      if fich.exists():
       ref,raw=read(fich)
       for entry in raw['data']:
        if entry['teamId']==ab[i]['teamId']:
         pm2=sorted((str(a['points']),str(a['positiveNegativeValue'])) for a in entry['teamPlayerData'] if a.get('minutes') not in (None,'','00:00','0:00'))
         pm1=sorted((str(a),str(b)) for _,_,a,b in rows)
         pm_compare.append([y,s,gid,tid,diff,'得分和正负值组合一致' if pm1==pm2 else '存在差异',url,ref])
     for uid,name,p,pm in rows:
      pv={'pm':pm};ps={'pm':url}
      if (url.split('/')[6],uid) in doubles:
       for code,limit in [('dd',2),('td',3)]:
        pv[code]=int(doubles[url.split('/')[6],uid]>=limit);ps[code]=url
      if 'tech' in values and not cnt['未定位']:pv['tech']=cnt['p'+uid];ps['tech']=eu
      for st in stages:individual[y,st,uid][gid]=(tid,p,pv,ps)
      logs.append([g['赛季'],s,gid,g['日期'],tid,uid,name,p,pm,pv.get('tech',''),url,eu])
    for st in stages:
     team[y,st,tid][gid]=(tid,pts,values,sources)
     for c,v in values.items():tot[y,st,c]+=v
    details.append([g['赛季'],s,gid,g['日期'],tid,g[h+'队'],pts,diff,*[values.get(c,'') for c in ['tech','ctech','fast','offturn']],cnt['two'] if eu else '',cnt['other'] if eu else '', '、'.join(events),url,eu,assoc,'两队快攻和利用失误得分均为零，待核' if gid in suspect else ''])
  print('未定位',unmatched.most_common(8),flush=True)
  write(audit/'逐场专项球队.csv','赛季 阶段 比赛ID 日期 球队ID 球队 得分 正负值合计减五倍分差 球员技术犯规 教练技术犯规 快攻得分 利用对方失误得分 二级技术犯规 教练非自身技术犯规 事件 技术表 事件页 篮协统计 备注'.split(),details)
  write(audit/'逐场专项球员.csv','赛季 阶段 比赛ID 日期 球队ID 球员ID 姓名 得分 正负值 技术犯规 技术表 事件页'.split(),logs)
  write(audit/'正负值差异复查.csv','赛季 阶段 比赛ID 球队ID 偏差 对比 官网 篮协'.split(),pm_compare)
  write(audit/'事件末比分待核.csv','赛季 阶段 比赛ID 日期 赛果 事件末比分 事件页'.split(),excluded.values())
  tud=defaultdict(list)
  for f in Path('hub').glob('t20*'):
   y,m,_=f.name[1:].split('_')
   if y in ('2019','2026'):continue
   ref,doc=read(f)
   for a in doc['data']:
    ids=cross[y,str(a['teamId'])].most_common(1)
    if ids and a['playerName'] and a['userType']=='球员':
     tud[y,'常规赛' if m=='1' else '季后赛',ids[0][0],a['playerName']].append((a['tStat'],ref))
  metrics=load('审核资料/平台指标')
  fields={'dd':('单场技术表信源','逐场得分、篮板、助攻、抢断、盖帽至少两项上双'),'td':('单场技术表信源','逐场五项中至少三项上双'),'pm':('单场技术表信源','官网逐场正负值累计'),'tech':('单场事件信源','官网逐场普通及一级技术犯规累计，二级另列，口径按样例推定'),'ctech':('单场事件信源','官网教练自身技术犯规累计，非自身另列，口径按样例推定'),'fast':('篮协逐场信源','中国篮协 fastBreakPoints 逐场累计'),'offturn':('篮协逐场信源','中国篮协 trunoversPoints 逐场累计')}
  coverage=[];summary=[];checks=[];examples={}
  for k,source in [('球员',individual),('球队',team)]:
   filename='CBA'+k+'统计榜';rows=load('当前交付/'+filename);ms=[m for m in metrics if m['榜单']==k]
   count=Counter();size=Counter();added=Counter()
   for r in rows:
    y,s,u=r['赛季起始年'],r['赛事阶段'],r[k+'编号'];name=r[k+'中文名']
    records=source[y,s,u];n=int(r['出场'] or -1);points=int(r['总得分']);q=sum(a[1] for a in records.values())
    valid=len(records)==n and n>0 and q==points
    note=json.loads(r['补充信源与公式'] or '{}');new=[]
    for m in ms:
     c=m['代码'];h=m['指标']
     if c not in fields or (k=='球队' and c in ('dd','td','pm')):continue
     col,formula=fields[c];r.setdefault(col,'')
     if not valid or any(c not in a[2] for a in records.values()):continue
     if c not in ('dd','td','pm') and not tot[y,'季后赛' if s=='总决赛' else s,c]:continue
     x=sum(a[2][c] for a in records.values())
     if r[m['原始字段']]:continue
     r[m['原始字段']]=str(x);r[m['展示字段']]=f'{x:.1f}'
     r[col]='|'.join(a[3][c] for a in records.values());note[c]=formula+'，见'+col
     new.append(h);added[y,s,c]+=1
     if y=='2026' and any(z in name for z in ('周琦','库珀','辽宁','北控','北京控股')):examples[name,c]=x
    if k=='球员' and not r['技术犯规原值'] and valid and len({a[0] for a in records.values()})==1:
     options=tud[y,s,r['归属球队编号'],name]
     if len(options)==1 and options[0][0]>0 and sum(a[2].get('tech',0) for a in records.values())<=options[0][0]:
      x,ref=options[0];note['tech']='中国篮协同赛季同阶段同队同名球员TUD表技术犯规 '+ref
      r['技术犯规原值']=str(x);r['端内技术犯规']=f'{x:.1f}';new.append('技术犯规')
    if (k,y,s,u)==('球员','2026','常规赛','100094643') and valid and not r['篮板率原值'] and r['总篮板']=='0':
     ref,doc=read(Path('hub/h2026_1_7'))
     if any(b['playerName']==name and b['teamName']=='山东高速' and b['rebPct']==0 for b in doc['data']):
      note['trbr']=ref;r['篮板率原值']='0';r['端内篮板率']='0.0%';new.append('篮板率')
    if (k,y,s,u)==('球队','2026','常规赛','29127'):
     ref,raw=read(Path('hub/a2026_1'))
     if any(a['teamName']==name and a['tovPct']==16.8 for a in raw['data']):note['失误率对照']='篮协16.8，保留联赛官网值，口径待核 '+ref
    if new:
     r['补充信源与公式']=json.dumps(note,ensure_ascii=False,separators=(',',':'))
     r['本轮复核']='|'.join(filter(None,[r['本轮复核'],'逐场场数和得分核对通过（'+'、'.join(new)+'）']))
     r['本轮缺项']='、'.join(h for h in r['本轮缺项'].split('、') if h not in new)
    if y>='2017':checks.append([k,y,s,u,name,n,len(records),points,q,'、'.join(new),'场次或分数不符' if not valid else ''])
    if s in ('常规赛','季后赛'):
     size[y,s]+=1
     for m in ms:count[y,s,m['指标']]+=bool(r[m['展示字段']])
   for y,s in sorted(size):
    for m in ms:coverage.append([k,y,s,m['指标'],count[y,s,m['指标']],size[y,s]])
   for label,start in [('历史','1995'),('近六季','2021'),('本季','2026')]:
    values=[row for row in coverage if row[0]==k and row[1]>=start]
    summary.append('|'+k+'|'+label+'|'+str(len(set(a[3] for a in values if a[4])))+'|'+str(sum(a[4] for a in values))+'|'+str(sum(a[5] for a in values))+'|')
   print(k,[(c,sum(v for (y,s,b),v in added.items() if b==c),added['2026','常规赛',c]) for c in fields])
   write(out/(filename+'.csv'),list(rows[0]),([r[x] for x in rows[0]] for r in rows))
  print(summary,examples)
  write(audit/'平台覆盖.csv','榜单 起始年 阶段 指标 已有行 范围行'.split(),coverage)
  write(audit/'逐场汇总核对.csv','榜单 起始年 阶段 编号 名称 榜单出场 逐场场次 榜单得分 逐场得分 补充项 差异'.split(),checks)
  report=out/'CBA验收报告.md'
  md=(Path('original/当前交付')/report.name).read_text().split('球员正负值、进攻率')[0]
  for line in summary:
   md=re.sub(r'^'+re.escape('|'.join(line.split('|')[:3])+'|')+r'.*$',line,md,flags=re.M)
  md+='''## 逐场专项复核

  数据截止 2026-12-21。官网单场技术表按赛季、阶段、比赛日、双方球队编号和比分匹配。篮协统计按日期、主客比分及该赛季两队编号映射匹配。球员和球队累计须与出场数及赛季得分一致。总决赛是季后赛子集，不计入下表。

  |榜单|指标|全部赛季已有行|近六季已有行|本季已有行|
  |---|---|---:|---:|---:|
  '''
  for k,hs in [('球员','正负值 技术犯规 进攻率 防守率'),('球队','球员技术犯规 教练技术犯规 快攻得分 利用对方失误得分 快攻命中率')]:
   for h in hs.split():
    md+='|'+k+'|'+h+'|'+''.join(str(sum(a[4] for a in coverage if a[0]==k and a[1]>=start and a[3]==h))+'|' for start in ['1995','2021','2026'])+'\n'
  md+=f"""
  联赛官网自 2017-18 赛季起匹配 {len(boxes)} 场技术表。按球员编号累计正负值。{len(excluded)} 场事件记录未通过末比分或完整性校验，未用这些事件推算赛季累计。逐场专项球队表保留正负值合计减去五倍分差的偏差。本季天津、广厦、青岛、同曦共四条有偏差，篮协和联赛官网的球员得分与正负值组合一致，保留官网原值。历史另有 {sum(a[5]=="存在差异" for a in pm_compare)} 条球队记录在篮协与官网间存在差异，详见正负值差异复查.csv，以联赛官网为准。

  球员技术犯规按普通和一级计，教练按自身计。二级及教练非自身另列。计数范围由端内样例推定，未获平台公式确认。较早赛季逐场不全时，仅对同队同名且有明确正值的篮协 TUD 技术犯规记录作补充，在主表注明来源。两双和三双缺值按得分、篮板、助攻、抢断、盖帽逐场复算。

  篮协自 2019-20 赛季起匹配 {len(linked)} 场。快攻得分取 fastBreakPoints，利用对方失误得分取 trunoversPoints。{len(suspect)} 场双方两项均为零，疑似占位，已剔除并标记。缺场时不将小计写成全季累计。2019-20 赛季四川对山西一场官网技术表为 78 比 88，原裁定为 76 比 88，该场未用联赛技术表补值。

  本季端内样例复核通过，周琦正负值 +156、库珀技术犯规 3 次、辽宁球员技术犯规 11 次、北控教练技术犯规 4 次、辽宁快攻得分 307 分、北控利用对方失误得分 323 分。篮协球队进阶表中四川失误率为 16.8，与端内相同，联赛官网为 19.6，主表仍保留联赛官网值。

  球员进攻率、防守率在篮协球员进阶表中整列为零，未采用。快攻缺少命中和出手次数，不能用快攻得分替代。正式表空白保留，未用样例反推。逐场链接在两份统计榜及审核资料中，快照位于 .cache/deep。
  """
  report.write_text(md)

def cba_ratings():
 from contextlib import chdir
 with chdir(root/'.cache/deep'):
  from types import SimpleNamespace
  def totals(y,m,side):
   p=Path('../复核1222/tot'+side+y+'_'+m)
   if not p.exists():p=Path('../cba')/p.name
   if not p.exists():return {}
   a=read(p);v=a['txt'].splitlines();res={}
   for j,(url,_) in enumerate(a['links']):
    try:res[url.split('/')[-2]]=SimpleNamespace(**{c:float(v[v.index(h)+j+1]) for c,h in zip('g t p o d a s b v f h n x r u'.split(),'场数 时间 得分 前板 后板 助攻 抢断 盖帽 失误 犯规 投篮命中 投篮出手 三分命中 罚球命中 罚球出手'.split())})
    except ValueError:pass
   return res
  def ratings(t,o,p):
   def weight(a,b):return a*(1-b)/(a+b-2*a*b)
   def score(a):return a.h+(1-(1-a.r/a.u)**2)*.4*a.u if a.u else a.h
   def orb(a,b):return a.o/(a.o+b.d)
   def poss(a,b):return a.n+.4*a.u-1.07*orb(a,b)*(a.n-a.h)+a.v
   share=p.t/t.t;ast=share*1.14*(t.a-p.a)/t.h+(1-share)*(t.a*share-p.a)/(t.h*share-p.h)
   hits=1-.25*(p.p-p.r)/p.n*ast if p.n else 1
   assists=.25*(t.p-t.r-p.p+p.r)/(t.n-p.n)*p.a
   play=score(t)/(t.n+.4*t.u+t.v);w=weight(play,orb(t,o))*play
   adjust=1-w*t.o/score(t)
   used=(p.h*hits+assists+score(p)-p.h)*adjust+p.o*w+(p.n-p.h)*(1-1.07*orb(t,o))+.4*p.u-score(p)+p.h+p.v
   prod=((2*p.h+p.x)*hits+(2+(t.x-p.x)/(t.h-p.h))*assists+p.r)*adjust+p.o*w*t.p/score(t)
   pace=(poss(t,o)+poss(o,t))/2
   fw=weight(o.h/o.n,orb(o,t))
   stops=p.s+(p.b+(o.n-o.h-t.b)*share/5)*fw*(1-1.07*orb(o,t))+p.d*(1-fw)+(o.v-t.s)*share/5+p.f/t.f*(.4*o.u-score(o)+o.h)
   return prod*100/used if used>0 else None,80*o.p/pace+20*o.p/score(o)*(1-stops*5/(pace*share))
  def player(r):
   return SimpleNamespace(**{c:float(r[h]) for c,h in zip('g t p o d a s b v f h n x r u'.split(),'出场 总出场时间(分钟) 总得分 进攻篮板 防守篮板 助攻 抢断 盖帽 失误 犯规 投篮命中 投篮出手 三分命中 罚球命中 罚球出手'.split())})
  def read(f):return json.loads(f.read_bytes())
  base=root/'CBA'
  def rows(name):return data(base/(name+'.csv'))
  fin={(r['赛季起始年'],r['球队编号']) for r in rows('当前交付/CBA球队统计榜') if r['赛事阶段']=='总决赛'}
  def stages(y,s,pair):
   yield s
   if s=='季后赛' and all((y,u) in fin for u in pair):yield '总决赛'
  played=defaultdict(Counter);against=defaultdict(Counter);scores=defaultdict(Counter);clubs=defaultdict(set);clock=defaultdict(Counter);boxes=defaultdict(Counter);urls=defaultdict(list)
  for r in rows('审核资料/本轮优先赛果'):
   y=r['赛季'][:4];pair=[r[k+'队ID'] for k in '主客']
   for s in stages(y,r['阶段'],pair):
    if {r['主分'],r['客分']}!={'20','0'}:
     for i,u in enumerate(pair):played[y,s,u].update(g=1,p=int(r['主客'[i]+'分']),other=int(r['客主'[i]+'分']))
    for i,u in enumerate(pair):scores[y,s,u].update(g=1,p=int(r['主客'[i]+'分']),other=int(r['客主'[i]+'分']))
  labels='得分 前板 后板 篮板 助攻 抢断 盖帽 犯规 失误 投篮命中 投篮出手 投篮% 三分命中 三分出手 三分% 罚球命中 罚球出手 罚球% +/-'.split()
  for link,group in groupby(rows('审核资料/逐场专项球员'),lambda r:r['技术表']):
   teamrows=list(group);y=teamrows[0]['赛季'][:4];pair=list(dict.fromkeys(r['球队ID'] for r in teamrows))
   _,links,body=read(Path('box')/link.split('/')[6])
   assert len(pair)==2
   for h in body.split('比赛事件')[-1].split('历史数据缺失详情 >>>')[1:]:
    v=h.splitlines();pos=v.index('时间');n=v.index('得分')-pos-1
    assert [a[0] for a in links[:n]]==[r['球员ID'] for r in teamrows[:n]]
    u=teamrows[0]['球队ID'];assert all(r['球队ID']==u for r in teamrows[:n])
    for s in stages(y,teamrows[0]['阶段'],pair):
     sec=0
     for j,r in enumerate(teamrows[:n]):
      mm,ss=map(int,v[pos+1+j].split(':'));sec+=60*mm+ss
      k=y,s,r['球员ID'];clubs[k].add(u);clock[k].update(g=1,p=int(r['得分']),sec=60*mm+ss)
     b=boxes[y,s,u];b.update(g=1,t=round(sec/300))
     for z,l in zip('podasbfvhnxru','得分 前板 后板 助攻 抢断 盖帽 犯规 失误 投篮命中 投篮出手 三分命中 罚球命中 罚球出手'.split()):
      b[z]+=int(v[v.index(labels[labels.index(l)+1])-1])
      for j,r in enumerate(teamrows[:n]):
       if z!='p':clock[y,s,r['球员ID']][z]+=int(v[v.index(l)+j+1])
     other=against[y,s,pair[1-pair.index(u)]];other.update(g=1,t=round(sec/300))
     for z,l in zip('podasbfvhnxru','得分 前板 后板 助攻 抢断 盖帽 犯规 失误 投篮命中 投篮出手 三分命中 罚球命中 罚球出手'.split()):
      other[z]+=int(v[v.index(labels[labels.index(l)+1])-1])
     urls[y,s,u].append(link)
    links=links[n:];teamrows=teamrows[n:]
   assert not teamrows
  from functools import lru_cache
  @lru_cache(None)
  def teams(y,s):
   if s=='总决赛':
    d={u:SimpleNamespace(**b) for (year,stage,u),b in boxes.items() if year==y and stage==s}
    return (d,dict(zip(d,reversed(list(d.values()))))) if len(d)==2 else ({},{})
   return tuple(totals(y,'1' if s==reg else '2',side) for side in '12')
  def valid(x):
   return min(vars(x).values())>=0 and x.p==2*x.h+x.x+x.r and x.x<=x.h<=x.n and x.r<=x.u
  def calc(r):
   y,s,u,k=r['赛季起始年'],r['赛事阶段'],r['归属球队编号'],r['球员编号']
   a,b=teams(y,s);g=scores[y,s,u];c=clock[y,s,k]
   if '|' in u:return None,None,'跨队，未合并估值',''
   if u not in a or u not in b:return None,None,'球队或对手累计缺失',''
   t,o=a[u],b[u]
   if y=='2022' and g!=played[y,s,u]:
    g=played[y,s,u]
    if boxes[y,s,u]['g']!=g['g'] or c['g']!=float(r['出场'] or -1) or c['p']!=float(r['总得分']):return None,None,'实赛场次或得分待核',''
    t,o=SimpleNamespace(**boxes[y,s,u]),SimpleNamespace(**against[y,s,u])
   if t.g!=g['g'] or t.g!=o.g:return None,None,'场次不符',''
   if t.t!=o.t or min(t.t,t.o+t.d,o.o+o.d,t.n,o.n,t.f)<=0:return None,None,'球队基础项异常',''
   off=valid(t) and t.p==g['p']
   defense=valid(o) and o.p==g['other']
   if c and (c['g'],c['p'])==(float(r['出场'] or -1),float(r['总得分'])) and clubs[y,s,k]=={u}:
    if all(not r[h] or float(r[h])==c[key] for key,h in zip('odasbvfh nxru'.replace(' ',''),'进攻篮板 防守篮板 助攻 抢断 盖帽 失误 犯规 投篮命中 投篮出手 三分命中 罚球命中 罚球出手'.split())):
     r=r|{'总出场时间(分钟)':str(c['sec']/60),'进攻篮板':str(c['o']),'防守篮板':str(c['d'])}
   try:p=player(r)
   except ValueError:return None,None,'个人基础项缺失',''
   if not valid(p) or p.g>t.g or any(getattr(p,z)>getattr(t,z) for z in 'podasbfvhnxru'):return None,None,'个人累计异常',''
   if c and clubs[y,s,k]!={u}:return None,None,'归属待核',''
   source='累计分钟'
   if c and (c['g'],c['p'])==(p.g,p.p):
    p.t=c['sec']/60;source='逐场秒数'
   if not 0<p.t<=t.t:return None,None,'时间异常',''
   try:x,z=ratings(t,o,p)
   except ZeroDivisionError:return None,None,'分母为零',source
   reason=[]
   if x is None:reason.append('无有效进攻回合')
   elif not 0<=x<=300:x=None;reason.append('进攻估值异常')
   if not 0<=z<=300:z=None;reason.append('防守估值异常')
   if not off:x=None;reason.append('本队得分待核，缺进攻率')
   if not defense:z=None;reason.append('对手得分待核，缺防守率')
   return x,z,'、'.join(reason),source
  out=[];fields='联赛代码 赛季 赛事阶段 球员编号 球员中文名 球员原文名 球员英文名候选 归属球队编号 球队中文名 出场 总得分 数据截止日期'.split()
  def fmt(x):return '' if x is None else f'{x:.1f}'
  for r in rows('当前交付/CBA球员统计榜'):
   y,s,u=r['赛季起始年'],r['赛事阶段'],r['归属球队编号'];m=1 if s==reg else 2
   x,z,reason,source=calc(r)
   actual=y=='2022' and scores[y,s,u]!=played[y,s,u]
   if actual:source+='（剔除20比0判罚场）'
   refs=urls[y,s,u] if s=='总决赛' or actual else [f'https://data-server.cbaleague.com/api/teams/basic-data?season={y}&matchTypeId={m}&statisticalDimension=2&selfOrOther={side}&isAsc=false&sortStr=winRateSort&pageSize=650' for side in '12']
   out.append([r[h] for h in fields]+[fmt(x),fmt(z),'Oliver公式估算，非端内原值',source,reason,r['数据来源'],' | '.join(refs),(' | '.join(urls[y,s,u]) if s=='总决赛' else r['单场技术表信源']) if source.startswith('逐场秒数') else '','https://www.basketball-reference.com/about/ratings.html'])
  save(Path('rates_out'),fields+'进攻率复算 防守率复算 口径 时间依据 缺项原因 个人信源 球队及对手信源 逐场信源 公式来源'.split(),out)
  print(Counter(r[16] for r in out),Counter(r[15] for r in out))
  print([(r[4],r[12:17]) for r in out if r[1][:4]=='2026' and r[4] in ('高诗岩','许梦君')])
  for side,lookup in zip('12',[boxes,against]):
   a=totals('2026','1',side)
   assert not Counter(k for u,t in a.items() for k,v in vars(t).items() if v!=lookup['2026',reg,u][k])
  assert not Counter(k for r in rows('当前交付/CBA球员统计榜') if r['赛季起始年']=='2026' for k,v in vars(player(r)).items() if k!='t' and v!=clock['2026',reg,r['球员编号']][k])
