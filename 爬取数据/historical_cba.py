import re,requests,time,os,sys,csv,collections,hashlib,json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
root=Path(__file__).resolve().parent
os.chdir(root/'.cache/cba')
url='https://cba.sports.sina.com.cn/cba/'
years=dict(enumerate('1 2 9 44 56 69 83 107 136 158 171 180 189 198 205 206 210 211 212 215 216 217'.split(),2005))
def get(item):
 f,u=item;p=Path(f)
 if p.exists() and p.stat().st_size>5000:return
 for _ in range(2):
  try:
   r=requests.get(u,timeout=10);r.raise_for_status()
   if len(r.content)>1000:p.write_bytes(r.content);return
  except Exception:time.sleep(1)
def read(f):return Path(f).read_bytes().decode('gb18030','ignore') if Path(f).exists() else ''
sources={f'g{y}':url+'schedule/all/?qleagueid='+i+'&qmonth=0' for y,i in years.items()}
def fetch(src):
 with ThreadPoolExecutor(10) as pool:list(pool.map(get,src.items()))
if 'download' in sys.argv:fetch(sources)
boxes={'b'+i:url+'schedule/show/'+i+'/' for f in sources for i in re.findall(r'schedule/show/(\d+)',read(f))}
sources.update(boxes)
if 'download' in sys.argv:
 print(len(boxes),flush=True);fetch(boxes);quit()
A=root/'CBA/审核资料';F=root/'CBA/当前交付'
for d in A,F:d.mkdir(exist_ok=True,parents=True)
def save(f,header,rows,d=A):
 with open(d/(f+'.csv'),'w',encoding='utf-8-sig',newline='') as h:
  w=csv.writer(h);w.writerow(header.split());w.writerows(rows)
def cells(r):return [re.sub(r'<[^>]+>|&nbsp;|\s','',v) for v in re.findall('<td[^>]*>(.*?)</td>',r,re.S)]
def season(y):return str(y)+'-'+str(y+1)[2:]
games={};aliases=collections.defaultdict(set);players=[];issues=[];sides=[]
for y in years:
 for r in read('g'+str(y)).split('</table>')[1].split('</tr>'):
  i=re.search(r'schedule/show/(\d+)',r)
  if not i:continue
  i=i[1];c=cells(r.replace('&#58;',':'));teams=re.findall(r'team/show/(\d+)',r)
  if len(teams)!=2 or not re.fullmatch(r'\d+:\d+',c[3]):continue
  h,a=teams;x,b=map(int,c[3].split(':'))
  if x==b:continue
  for t,n in zip(teams,[c[2],c[4]]):aliases[y,t].add(n)
  games[i]=[season(y),'常规赛' if '轮' in c[0] else '季后赛',c[0],c[1][:10],h,c[2],x,a,c[4],b,i]
save('逐场赛果','赛季 阶段 轮次 日期 主队ID 主队 主分 客队ID 客队 客分 比赛ID',games.values())
for row in games.values():
 yr,s,rd,day,h,hn,x,a,an,b,i=row
 doc=read('b'+i)
 tabs=re.findall(r'<table\b.*?</table>',doc,re.S)
 periods=re.findall(r'<span>\s*(\d+)\s*</span>',doc.split('class="score_tab">')[-1].split('class="team_score team_scoreB"')[0]) if 'class="score_tab">' in doc else []
 for j,(t,n,score,lost) in enumerate(((h,hn,x,b),(a,an,b,x))):
  p=[];total=None
  if j<len(tabs):
   for r in tabs[j].split('</tr>'):
    c=cells(re.sub(r'document.write\("(\d+)"\);',r"\1",r))
    if len(c)!=15:continue
    u=re.search(r'player/show/(\d+)',r)
    if not u:
     if c[-1].isdigit():total=int(c[-1])
     continue
    try:
     vals=[int(m) for v in c[4:7] for m in re.match(r'(\d+)-(\d+)',v).groups()]+list(map(int,c[7:]))
    except:continue
    p.append([yr,s,i,t,'S'+u[1],c[0],c[1],c[2],int(c[3]=='是'),*vals])
  q=list(map(int,periods[1+j::2]))
  ps=sum(v[-1] for v in p) if p else None
  ok=ps==score and all(v[-1]==2*v[9]+3*v[11]+v[13] and all(v[k]<=v[k+1] for k in (9,11,13)) for v in p) and len({v[4] for v in p})==len(p)
  sides.append([yr,s,i,t,n,score,lost,total,ps,'/'.join(map(str,q)),sum(q) if q else None,int(ok)])
  players.extend([*v,int(ok)] for v in p)
save('球员逐场技术统计','赛季 阶段 比赛ID 球队ID uid 姓名 号码 mp gs tw twa th tha ft fta orb drb ast pf stl tov blk pts 通过',players)
save('逐场得分及投篮复核','赛季 阶段 比赛ID 球队ID 名称 得分 失分 技术表 个人合计 分节 分节合计 通过',sides)
print(len(games),len(players),sum(x[-1] for x in sides))
from pypinyin import lazy_pinyin
from collections import Counter,defaultdict
codes='g gs w l mp pts orb drb trb ast stl blk tov pf fg fga th tha ft fta'.split()
labels=dict(zip(codes,'出场 首发 胜场 负场 出场时间 得分 前场篮板 后场篮板 篮板 助攻 抢断 盖帽 失误 犯规 投篮命中 投篮出手 三分命中 三分出手 罚球命中 罚球出手'.split()))
keys=dict(labels,g='场数',mp='时间',orb='前板',drb='后板')
labels.update(tw='两分命中',twa='两分出手',lost='失分',high='单场最高得分',efg='有效投篮命中率',ts='真实命中率',dd='两双',td='三双')
en='GP GS W L MIN PTS OREB DREB REB AST STL BLK TOV PF FGM FGA 3PM 3PA FTM FTA 2PM 2PA PA HIGH eFG% TS% DD TD'.split()
eng=dict(zip(labels,en))
def official(file):
 d=json.load(open(file));v=d['txt'].splitlines();n=len(d['links'])
 def col(k):
  if k not in v:return [None]*n
  seq=v[v.index(k)+1:v.index(k)+n+1]
  if k=='效力球队' and '1996' in file:return json.load(open(file.replace('players','fix')))['cols'][2][1:]
  if k not in ('效力球队','位置','主场战绩','客场战绩') and any(not x.isdigit() for x in seq):return [None]*n
  return seq
 cols={m:col(k) for m,k in keys.items()}
 extra={k:col(k) for k in ['效力球队','位置','积分','主场战绩','客场战绩']}
 for j,(link,name) in enumerate(d['links']):
  yield link.split('/')[-2],name,{m:int(z[j]) for m,z in cols.items() if z[j]!=None},{k:z[j] for k,z in extra.items()},j+1
reg,po,fin='常规赛','季后赛','总决赛'
team={};pl={};rank={};tn={};names=defaultdict(set);fail=[];files=[]
for y in range(1995,2027):
 for m,s in [(1,reg),(2,po)]:
  if y==2026 and m==2:continue
  yr=season(y);z=str(y)+'_'+str(m)
  for prefix in ['tot1','tot2','players']+(['standing'] if m==1 else []):
   f=prefix+z;files.append(f)
   for u,n,v,e,j in official(f):
    k=yr,s,u
    if prefix=='tot1':team[k]=v;tn[yr,u]=n;names[u].add(n)
    if prefix=='tot2' and 'pts' in v:team[k]['lost']=v['pts']
    if prefix=='players':pl[k]=(n,e['效力球队'],e['位置'],v);names[u].add(n)
    if prefix=='standing':rank[yr,u]=(j,v,e)
print(len(team),len(pl),len(rank))
print(Counter(tuple(m for m in ['pts','fg','ft','th','g'] if m not in v) for n,t,p,v in pl.values()))
for D in [team,{k:v[-1] for k,v in pl.items()}]:
 print('errors',[(k,v.get('pts'),2*v.get('fg',0)+v.get('th',0)+v.get('ft',0)) for k,v in D.items() if v.get('pts')!=2*v.get('fg',0)+v.get('th',0)+v.get('ft',0)][:10])
print('miss',Counter(t for (y,s,u),(n,t,p,v) in pl.items() if t not in [a for (yy,i),a in tn.items() if y==yy]).most_common(12))
club=dict(zip('1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 113 114 182 368 369 461'.split(),'29124 29118 29116 29125 100002942 29140 29134 29131 29129 29115 29117 29137 29139 29132 29130 29128 29138 29135 29127 29133 29136 100074683'.split()))
nick='广东 江苏 八一 上海 云南 浙江 福建 深圳 辽宁 北京 新疆 吉林 广州 山西 山东 广厦 天津 青岛 四川 同曦 北控 宁波'.split()
short=dict(zip(club.values(),nick))
east=dict(zip(club.values(),'Guangdong Jiangsu Bayi Shanghai Yunnan Zhejiang Fujian Shenzhen Liaoning Beijing Xinjiang Jilin Guangzhou Shanxi Shandong Guangsha Tianjin Qingdao Sichuan Tongxi Beikong Ningbo'.split()))
def cid(y,t):return '100002943' if str(y)[:4]=='2005' and t=='14' else club[t]
for (y,t),a in aliases.items():
 if t in club:names[cid(y,t)].update(a)
def tid(y,n):
 if n=="江苏同曦":return club["368"]
 if not n:return ''
 for u in short:
  if n in names[u] and (y,u) in tn:return u
 for (yy,u),a in tn.items():
  if yy==y and a==n:return u
 for a,i in zip('北京控股 重庆 同曦 南京天之蓝 浙江广厦 东莞 佛山 九台 江苏中天'.split(),'369 369 368 368 16 8 13 12 2'.split()):
  if a in n:return club[i]
 return next((u for u,h in short.items() if h in n and (y,u) in tn),'')
from functools import lru_cache
@lru_cache(None)
def english(n):
 a=lazy_pinyin(n)
 return a[0].capitalize()+' '+''.join(a[1:]).capitalize() if len(a) in (2,3) else ' '.join(i.capitalize() for i in a)
foreign={'罗切斯特':'Taylor Rochestie','贾卡尔-桑普森':'JaKarr Sampson','布莱克尼':'Antonio Blakeney','萨姆纳':'Edmond Sumner','高登':'Trae Golden','麦克鲁姆':'Errick McCollum','马布里':'Stephon Marbury','斯蒂芬-马布里':'Stephon Marbury','哈德森':'Lester Hudson','弗雷戴特':'Jimmer Fredette','麦迪':'Tracy McGrady','麦克格雷迪':'Tracy McGrady','埃里克-迈克伦姆':'Errick McCollum','多米尼克-琼斯':'Dominique Jones','韦瑟斯庞':'Quinndary Weatherspoon','布拉切':'Andray Blatche','林书豪':'Jeremy Lin','比斯利':'Michael Beasley','易建联':'Yi Jianlian','王治郅':'Wang Zhizhi','郭艾伦':'Guo Ailun','朱芳雨':'Zhu Fangyu','姚明':'Yao Ming','周琦':'Zhou Qi'}
foreign.update({'杜比':'Quincy Douby','阿里纳斯':'Gilbert Arenas','吉布森':'Jonathan Gibson','哈达迪':'Hamed Haddadi','富兰克林':'Jamaal Franklin','奥登':'Greg Oden','威姆斯':'Sonny Weems','萨林杰':'Jared Sullinger','斯科拉':'Luis Scola','莫泰尤纳斯':'Donatas Motiejunas','弗格':'Kyle Fogg','尤度':'Ekpe Udoh','梅奥':'O.J. Mayo','J.R.-史密斯':'J.R. Smith','威尔森-钱德勒':'Wilson Chandler','阿隆-布鲁克斯':'Aaron Brooks','马尚-布鲁克斯':'MarShon Brooks','布泽尔':'Carlos Boozer','约什-史密斯':'Josh Smith','拉斯-史密斯':'Russ Smith','汉斯布鲁':'Tyler Hansbrough','约瑟夫·杨':'Joseph Young','法里德':'Kenneth Faried','麦克勒莫':'Ben McLemore','哈雷尔':'Montrezl Harrell','积臣':'Jason Dixon','兰多夫-莫里斯':'Randolph Morris','杰米尔-沃特金斯':'Jameel Watkins','刘玉栋':'Liu Yudong','孙军':'Sun Jun','胡卫东':'Hu Weidong','胡雪峰':'Hu Xuefeng','杜锋':'Du Feng','巩晓彬':'Gong Xiaobin'})
foreign.update({'塞拉斯-米尔斯':'Silas Mills','科尔曼':'Lorenzo Coleman','洛伦佐-科尔曼':'Lorenzo Coleman'})
def csvrows(f):
 with open(A/(f+'.csv'),encoding='utf-8-sig') as h:yield from csv.reader(h)
def num(k):return int(k) if k.isdigit() else 0
last={}
for y,s,r,day,h,hn,x,a,an,b,i in sorted(games.values(),key=lambda v:v[3]):
 if s==po:last[y]={h,a}
finals={i for y,s,r,day,h,hn,x,a,an,b,i in games.values() if s==po and {h,a}==last[y]}
st=defaultdict(Counter);sp=defaultdict(Counter);sn={};match={};fn=defaultdict(Counter)
for y,s,i,t,n,x,l,tot,ps,q,qs,ok in sides:
 u=cid(y,t)
 for stage in ([s,fin] if i in finals else [s]):
  v=st[y,stage,u];v.update(dict(g=1,pts=x,lost=l,w=int(x>l),l=int(l>x),checked=ok,conf=int(x==tot and x==qs)));v['high']=max(v['high'],x)
  if stage==fin:fn[y][u]+=int(x>l)
for y,s,i,t,u,n,no,mp,gs,tw,twa,th,tha,ft,fta,orb,drb,ast,pf,stl,tov,blk,x,ok in players:
 if u in ("S0","S1"):u+="_"+t+"_"+n
 if not (x or any([tw,twa,th,tha,ft,fta,orb,drb,ast,pf,stl,tov,blk]) or num(mp)):continue
 for stage in ([s,fin] if i in finals else [s]):
  k=y,stage,cid(y,t),u;sn[k]=n;v=sp[k];dd=sum(a>=10 for a in [x,ast,orb+drb,stl,blk])
  v.update(dict(g=1,pts=x,fg=tw+th,fga=twa+tha,th=th,tha=tha,ft=ft,fta=fta,orb=orb,drb=drb,trb=orb+drb,ast=ast,pf=pf,stl=stl,tov=tov,blk=blk,dd=int(dd>=2),td=int(dd>=3),bad=1-ok))
  v['high']=max(v['high'],x)
def grade(v):return v['pts']==2*v['fg']+v['th']+v['ft'] and 0<=v['th']<=v['tha'] and 0<=v['fg']-v['th']<=v['fga']-v['tha'] and 0<=v['ft']<=v['fta']
baseurl='https://data-server.cbaleague.com/api/'
logs=defaultdict(list);auditlogs=[];logcols='pts fg fga th tha ft fta trb ast stl blk pf tov'.split()
logpaths=sorted(Path('.').glob('log[TP]*_*_*'))
with ThreadPoolExecutor(12) as pool:logdata=dict(zip(logpaths,pool.map(Path.read_text,logpaths)))
extras={}
for f in logpaths:
 z,m,c=f.name.split('_');y=season(int(z[4:]));s=reg if m=='1' else po;typ=z[3]
 sources[f.name]=baseurl+(f'player-children-log?playerId={c}&range=1&season={y[:4]}&matchTypeId={m}&sort=1&order=date' if typ=='P' else f'team-match-datas/match-logs-basic/{c}?season={y[:4]}&stage={m}&ownType=1&order=scheduleTime&sort=1')+'&pageNumber=1&pageSize=100'
 a=logdata[f].splitlines()
 if '日期' not in a or '主客场' not in a:continue
 dates=a[a.index('日期')+1:a.index('主客场')]
 offsets={x:a.index(x)+1 for x in set(labels.values())|{'对手得分','主客场','对手'} if x in a}
 def cell(key):
  if key=='失分':key='对手得分'
  if key not in offsets or offsets[key]+j>=len(a):return ''
  return a[offsets[key]+j].strip()
 additional={}
 for title,end,key in [('时间','得分','mp'),('前板','后板','orb'),('后板','篮板','drb')]:
  if title in a and end in a:
   seq=a[a.index(title)+1:a.index(end)]
   if len(seq)==len(dates) and all(x.isdigit() for x in seq):additional[key]=list(map(int,seq))
 if additional:extras[typ,y,s,c]=additional
 for j,day in enumerate(dates):
  if not re.fullmatch(r'\d{4}-\d\d-\d\d',day) or day[:4] not in (y[:4],str(int(y[:4])+1)):continue
  v={k:int(cell(labels[k])) for k in logcols+['lost'] if cell(labels[k]).isdigit()}
  if 'pts' not in v:continue
  valid=all(t in v for t in logcols[:7]) and grade(v)
  logs[typ,y,s,c].append((day,cell('主客场'),cell('对手'),v,valid))
  auditlogs.append([typ,y,s,c,day,cell('主客场'),cell('对手'),*[v.get(k) for k in logcols+['lost']],valid])
save('官网逐场补查','类别 赛季 阶段 ID 日期 场地 对手 '+' '.join(logcols)+' lost 公式通过',auditlogs)
def logok(typ,k,v):
 l=logs.get((typ,*k),[])
 return bool(l) and (len(l)==v['g'] or (typ=='P' and len(l)>v['g']>=sum(any(i[3].values()) for i in l) and all(sum(i[3].get(m,0) for i in l)==v[m] for m in logcols if m in v))) and len({d[0] for d in l})==len(l) and sum(i[3]['pts'] for i in l)==v['pts'] and all(i[4] for i in l)
byday=defaultdict(list);prior=[];unpaired=[];officialgame={}
for (typ,y,s,c),l in logs.items():
 if typ=='T':
  for day,h,opp,v,b in l:byday[y,s,day].append((c,h,opp,v,b))
for (y,s,day),entries in sorted(byday.items()):
 for c,h,opp,v,b in entries:
  oppid=tid(y,opp)
  matches=[i for i in entries if i[0]!=c and i[3]['pts']==v.get('lost') and i[3].get('lost')==v['pts'] and i[1]!=h]
  if len(matches)>1:matches=[i for i in matches if i[0]==oppid]
  if len(matches)!=1:
   unpaired.append([y,s,day,c,h,opp,v['pts'],v.get('lost')]);continue
  u=matches[0][0]
  officialgame[y,s,day,c]=[u,v['pts'],v['lost']]
  if y<'2005' and h=='主':
   prior.append([y,s,'官网日志',day,c,tn[y,c],v['pts'],u,tn[y,u],v['lost'],'C'+day.replace('-','')+'_'+c])
save('官网赛果未配对','赛季 阶段 日期 球队 场地 对手 得分 失分',unpaired)
print('official',len(auditlogs),len(prior),len(unpaired),Counter(i[0] for i in prior))

# Keep the original player table intact for comparison, including excess GP.
rawpoints={k:r[3]['pts'] for k,r in pl.items()}
# The legacy Sina score pages cover seasons omitted by the modern schedule.
oldclubs={**club,'182':'100006130',**dict(zip('115 177 178 179 180 181 183 184 186 187 188'.split(),'100002941 100002952 100002947 100002949 100002950 100002948 100002944 100002946 100002945 100002951 100002943'.split()))}
archive={};oldrows=[];oldgames={};oldby=defaultdict(list)
for y,s,rd,d,h,hn,x,a,an,z,i in prior:oldgames[d,h,a]=y,s,x,z,i
for path in sorted(Path('.').glob('old[67]???')):
 if not path.name[3:].isdigit():continue
 html=read(path)
 date=re.search(r'时间：(\d{4}-\d\d-\d\d)',html)
 pair=re.findall(r'team.php\?team_id=(\d+)" class="a04"',html)
 if not date or len(pair)!=2:continue
 d=date[1];h,a=map(oldclubs.get,pair)
 original=d
 if 6201<=int(path.name[3:])<=6228:
  stamp='2004-12-31' if d=='2004-12-21' else '2005'+d[4:] if d.startswith('2004-01-') else d
  score=re.search(r'</b>(\d+)-(\d+)<b>',html)
  if score and (stamp,h,a) in oldgames and tuple(map(int,score.groups()))==oldgames[stamp,h,a][2:4]:d=stamp
 if (d,h,a) not in oldgames:continue
 y,s,x,z,i=oldgames[d,h,a]
 if i in archive:continue
 blocks=html.split('colspan="18"><b>')[1:]
 if len(blocks)!=2:continue
 archive[i]=path.name
 sources[path.name]='https://cba.sports.sina.com.cn/look_scores.php?m_id='+path.name[3:]
 for c,target,block in zip((h,a),(x,z),blocks):
  rows=[]
  for line in block.split('</tr>'):
   uid=re.search(r'player.php\?id=(\d+)',line)
   if not uid:continue
   t=cells(line)
   if len(t)!=18 or not t[-1].isdigit():continue
   try:
    tw,twa,th,tha,ft,fta=[int(x) for j in t[4:7] for x in j.split('-')]
   except ValueError:continue
   vals=dict(pts=int(t[-1]),fg=tw+th,fga=twa+tha,th=th,tha=tha,ft=ft,fta=fta)
   rows.append([y,s,d,i,path.name,c,'S'+uid[1],t[0],t[2],t[3],*vals.values(),grade(vals)])
  total=sum(r[10] for r in rows)
  ok=total==target and all(r[-1] for r in rows) and len({r[6] for r in rows})==len(rows)
  for r in rows:
   r.extend([original,total,target,ok]);oldrows.append(r);oldby[y,s,d,c].append(r)
save('早期新浪逐场得分','赛季 阶段 日期 比赛ID 缓存键 球队ID 新浪ID 姓名 原时间 原首发 pts fg fga th tha ft fta 公式通过 新浪原日期 队员和 球队分 全队通过',oldrows)
print('archive',len(archive),len(oldrows))

supplemented={};corrections=[];logmetrics=set()
def teamdates(y,s,c):return {r[:3] for r in logs.get(('T',y,s,c),[])}
def linked(k,c):
 l=logs.get(('P',*k),[])
 return bool(l) and len(set(r[0] for r in l))==len(l) and {r[:3] for r in l}<=teamdates(*k[:2],c)
def logtotal(l):
 return {m:sum(i[3][m] for i in l) for m in logcols if all(m in i[3] for i in l)}

for yy,s,u,c,score in [(2022,reg,"907644","29135",2),(1995,po,'100003556','100002947',63),(1995,po,'13080','100002948',56),(2003,reg,'100003150','29117',92),(2003,po,'100003150','29117',67),(2003,reg,'100003563','29139',158),(2003,po,'100003563','29139',4),(2006,reg,'100003178','29139',821),(2006,reg,'100003150','29117',609),(2007,reg,'100003256','29115',564),(2007,reg,'100004029','29137',773),(2006,po,'100003129','29134',43),(2006,po,'906834','29140',23)]:
 y=season(yy);k=y,s,u;l=logs['P',*k];a=Counter()
 for d in l:a.update(d[3])
 if k in pl or a['pts']!=score or len(set(d[0] for d in l))!=len(l):continue
 if yy in (1995,2003,2022):
  assert linked(k,c) and len(logtotal(l))==len(logcols)
  bioheader=Path('bio'+u).read_text().splitlines()
  n=bioheader[bioheader.index('号')+1];p=bioheader[bioheader.index('位置')+1]
  if u=='100003150':n='科尔曼'
  names[u].add(n)
 else:n,t,p,_=pl[y,po if s==reg else reg,u]
 if not all(i[4] for i in l):continue
 pl[k]=(n,tn[y,c],p,dict(a,g=len(l)));supplemented[k]=score
 corrections.append([*k,n,'补列',c,'',len(l),'',score,'个人日志'])
# The Air Force team played three games, but the cumulative player table includes a fourth.
y='1995-96';c='100002948'
ak=[k for k,r in pl.items() if k[:2]==(y,po) and tid(y,r[1])==c]
assert len(ak)==6 and all(linked(k,c) for k in ak)
for day,h,o,w,ok in logs['T',y,po,c]:
 rows=[i[3] for k in ak for i in logs['P',*k] if i[0]==day]
 assert len(rows)==6 and sum(i['pts'] for i in rows)==w['pts']
for k in ak:
 n,t,p,v=pl[k];l=logs['P',*k];z=logtotal(l)
 assert all(i[4] for i in l) and len(l)==3 and len(z)==len(logcols)
 if k not in supplemented:
  corrections.append([*k,n,c,c,v['g'],len(l),v['pts'],z['pts'],'球队三场与六人逐场相符'])
  pl[k]=n,t,p,dict(z,g=len(l))
  logmetrics.update((k,m) for m in set(labels)|{m+'pg' for m in labels}|{'fgpct','thpct','ftpct','twpct'})
# Recover only cross-club games with a second named box score and a unique playing date.
splitclubs={}
for year,u,c2,extra,pts in [(1995,'100003335','29118',1,17),(1996,'100003204','100002947',4,106),(1996,'100003438','100002947',4,36),(1996,'100003719','29129',2,2)]:
 y=season(year);k=y,reg,u;n,t,p,v=pl[k];c=tid(y,t)
 l=logs['P',*k];base=[i for i in l if i[:3] in teamdates(y,reg,c)];otherrows=[i for i in l if i not in base]
 assert len(base)==v['g'] and len(otherrows)==extra and len({i[0] for i in l})==len(l)
 assert sum(i[3]['pts'] for i in otherrows)==pts and all(i[4] for i in l)
 assert all(v[m]==z for m,z in logtotal(base).items() if m in v)
 for i in otherrows:
  assert i[:3] in teamdates(y,reg,c2)
  assert any(r[7]==n and r[17] and r[10:17]==[i[3][m] for m in logcols[:7]] for r in oldby[y,reg,i[0],c2]),(k,i)
 splitclubs[k]=(c,c2,v,logtotal(otherrows))
 corrections.append([*k,n,c,c+'|'+c2,v['g'],len(l),v['pts'],v['pts']+pts,'官网日志及新浪旧版逐场投篮同值'])
 pl[k]=n,t,p,dict(logtotal(l),g=len(l))

print('supplement',supplemented)

press='https://sports.enorth.com.cn/system/2009/02/11/003891039.shtml'
other='https://sports.sohu.com/20090212/n262193868.shtml'
wat=('2008-09',reg,'S1047')
wl=[r for r in players if r[4]=='S1047']
assert len({r[2] for r in wl})==len(wl)==45 and all(r[-1] and r[3]=='113' and r[2]!='3174' for r in wl) and sum(r[-2] for r in wl)==947
pl[wat]=('达莱尔-霍金斯',tn['2008-09','29138'],'中锋',dict(g=46,pts=sum(r[-2] for r in wl)+9))
names['S1047'].update(['达雷尔·沃特金斯','达莱尔-霍金斯'])
foreign['达莱尔-霍金斯']='Darryl Watkins'
save('天津补证','比赛ID 日期 球队 新浪编号 姓名 得分 分节 报道 复核 身份',[[3174,'2009-02-11','29138','S1047','达莱尔-霍金斯',9,'20/22/19/29',press,other,'https://sports.sohu.com/20081108/n260512287.shtml']])
teamsum=defaultdict(Counter);pool=defaultdict(list)
for k,v in sp.items():pool[k[:3]].append(k)
for (y,s,u),(n,t,p,v) in pl.items():
 if u=='100003640' and not t:t='广东宏远';pl[y,s,u]=(n,t,p,v)
 c=tid(y,t)
 if (y,s,u) in splitclubs:
  c,c2,v1,v2=splitclubs[y,s,u];teamsum[y,s,c].update(v1);teamsum[y,s,c2].update(v2)
 else:teamsum[y,s,c].update(v)
 if c and t:names[c].add(t)
 possible=pool[y,s,c]
 matches=[k for k in possible if sn[k]==n]
 if len(matches)!=1 and v['pts']>0:matches=[k for k in possible if all(sp[k][a]==v[a] for a in ('pts','fg','ft','th','ast','pf'))]
 if len(matches)==1:match[y,s,u]=matches[0]
print('matched',len(match),Counter(t for (y,s,u),(n,t,p,v) in pl.items() if not tid(y,t)))
print('gaps',[(k,v['pts']-teamsum[k]['pts']) for k,v in team.items() if abs(v['pts']-teamsum[k]['pts'])>300][:24])
bio={};pos=defaultdict(set);hist=defaultdict(set);pn={};bridge=defaultdict(set);engname={}
for (y,s,u),(n,t,p,v) in pl.items():
 pn[u]=n;pos[u].add(p or '')
 if u=='S1047':bio[u]=['','211cm','','21'];continue
 if u not in bio:
  a=Path('bio'+u).read_text().splitlines()
  def field(x):return a[a.index(x)+1] if x in a and a.index(x)+1<len(a) else ''
  if '号' in a and a.index('号')+1<len(a):
   alias=a[a.index('号')+1]
   if n in alias or alias in n:names[u].add(alias)
  bio[u]=[field(x) for x in ('生日','身高','体重','球员主页')] if names[u].intersection(a) else ['']*4
  if not re.fullmatch(r'\d{4}-\d\d-\d\d',bio[u][0]):bio[u][0]=''
 k=match.get((y,s,u))
 if k and '_' not in k[3] and k[3]!='S252' and v['pts'] and all(v[m]==sp[k][m] for m in ['pts','fg','th','ft','ast']):bridge[k[3]].add(u)
idx=defaultdict(list)
for k,v in sp.items():
 if k[1]!=fin:idx[k[:2]+(sn[k],)].append(k)
parts={};grouped=defaultdict(list)
for key,(n,t,p,v) in pl.items():
 y,s,u=key;c=tid(y,t);opt=idx[y,s,n];k=match.get(key)
 if v['pts'] and opt and ((sum(sp[i]['pts'] for i in opt)==v['pts'] and all(bridge[i[3]]=={u} for i in opt)) or all(sum(sp[i][m] for i in opt)==v[m] for m in ['pts','fg','th','ft','ast','pf'])) and all(bridge[i[3]] in (set(),{u}) for i in opt):
  if len(opt)==1 or all(bridge[i[3]]=={u} for i in opt):
   parts[key]=opt
   if {i[2] for i in opt}!={c}:
    teamsum[y,s,c].subtract(v)
    for i in opt:teamsum[i[:3]].update(sp[i])
    c='|'.join(sorted({i[2] for i in opt}))
 if key not in parts and k and bridge[k[3]] in (set(),{u}):parts[key]=[k]
 if y=='2023-24' and s==reg and u in ('100014114','100016488','907785','100016690','100005259','100005257'):
  sc,ids={'100014114':('29138',['S7096']),'100016488':('100074683',['S7229','S7594']),'907785':('100074683',['S4024']),'100016690':('29136',['S7103']),'100005259':('100074683',['S6963']),'100005257':('100074683',['S7227'])}[u]
  opts=[(y,s,sc,i) for i in ids]
  if all(sn[i] in n for i in opts) and abs(sum(sp[i]['g'] for i in opts)-v['g'])<=1 and abs(sum(sp[i]['pts'] for i in opts)-v['pts'])<=4:
   teamsum[y,s,c].subtract(v);teamsum[y,s,sc].update(v);c=sc
   if len(opts)==1:parts[key]=opts
 sc={('常规赛','959447'):'29124',('常规赛','100016511'):'29139',('季后赛','100016690'):'29136'}.get((s,u))
 if y=='2023-24' and sc and c!=sc:
  assert linked(key,sc) and not linked(key,c) and logok('P',key,v)
  corrections.append([*key,n,c,sc,v['g'],v['g'],v['pts'],v['pts'],'日期主客及对手逐场唯一匹配'])
  teamsum[y,s,c].subtract(v);teamsum[y,s,sc].update(v);c=sc
 if key in splitclubs:c='|'.join(splitclubs[key][:2])
 grouped[key]=c
 hist[u].add(y+':'+c)
# Count verified appearances by distinct match, including two scoreless games.
gp_review={
 ('2004-05',reg,'100003628'):(28,31,190),
 ('2004-05',po,'100003741'):(2,3,9),
 ('2005-06',po,'100003382'):(2,3,21),
 ('2006-07',po,'907649'):(7,8,56)}
wang_ref='https://sports.sohu.com/20050116/n223968004.shtml'
for key,(before,after,points) in gp_review.items():
 y,s,u=key
 n,t,p,v=pl[key];c=grouped[key];ll=logs['P',*key]
 assert (v['g'],v['pts'])==(before,points)
 assert len(ll)==len({row[0] for row in ll})==after and all(row[4] for row in ll)
 assert all(sum(row[3][m] for row in ll)==v[m] for m in logcols[:7]),key
 assert all((y,s,row[0],c) in officialgame for row in ll),key
 assert all(row[3]['pts'] or row[3]['fga'] or (u=='100003628' and row[0]=='2005-01-16') for row in ll)
 ref=sources['logP'+y[:4]+'_'+('1' if s==reg else '2')+'_'+u]
 if u=='100003628':ref+=' 2005-01-16 出场2分48秒 '+wang_ref
 corrections.append([*key,n,c,c,before,after,points,points,'官网逐场去重，球队赛程和投篮累计核对 '+ref])
 v['g']=after
save('补列与归属复核','赛季 阶段 ID 姓名 原归属 新归属 原场数 核实场数 原得分 核实得分 依据',corrections)
rev=defaultdict(set)
for key,li in parts.items():
 for i in li:rev[i].add(key[2])
parts={k:li for k,li in parts.items() if all(len(rev[i])==1 for i in li)}
print('bio',sum(bool(a[0]) for a in bio.values()),'remaining',[(k,v['pts']-teamsum[k]['pts']) for k,v in team.items() if abs(v['pts']-teamsum[k]['pts'])>100])
print('totals',[(n,u,sum(v['pts'] for (y,s,i),(_,t,p,v) in pl.items() if u==i)) for u,n in pn.items() if n in ['易建联','朱芳雨','王治郅','姚明','马布里','哈德森']])
print('seasons',[(y,len([1 for a,b,c in team if a==y and b==reg]),sum(v['g'] for (a,b,c),v in team.items() if a==y)//2,sum(1 for i in games.values() if i[0]==y)) for y in sorted(set(i[0] for i in team))])
print('high',sorted([(v['high'],sn[k],k) for k,v in sp.items()],reverse=True)[:3])
print('rank',[(k,a) for k,a in rank.items() if k[0]=='2023-24'][:2])
def join(a):return '|'.join(sorted(set(a)-{''}))
def translate(n):return foreign.get(n,english(n))
def status(n):return '常用拼写候选' if n in foreign else '拼音候选'
def grade(v):return v['pts']==2*v['fg']+v['th']+v['ft'] and 0<=v['th']<=v['tha'] and 0<=v['fg']-v['th']<=v['fga']-v['tha'] and 0<=v['ft']<=v['fta']
def scope(y,s):return ('截至2026-12-20' if y=='2026-27' else '赛季')+('·季后赛子集' if s==fin else '')
def merged(li):
 a=Counter()
 for i in li:a.update(sp[i])
 if li:a['high']=max(sp[i]['high'] for i in li)
 return a
def source(k):return 'CBA官网累计表'
for u in bio:
 if bio[u][0]=='1970-01-01':bio[u][0]=''
for i in Path('.').glob('u[0-9]*'):
 sources[i.name]=url+'player/show/'+i.name[1:]+'/'
def sina_bio(u):
 a=read('u'+u[1:]);return [next(iter(re.findall(k+'：([^<]*)',a)),'') for k in ['生日','国籍','身高','号码']]
sb={u:sina_bio(u) for u in {i[3] for i in sp}}
def details(u):
 si=sorted(i for i,v in bridge.items() if v=={u})
 return [join(si) if u!='S1047' else u,join(sn[k] for k in byid[u] if k in match.values() and rev[k]=={u} and sn[k] in names[u]),join(sb[i][1] for i in si),join(sb[i][0] for i in si)]
byid=defaultdict(set)
for k in sp:
 if len(bridge[k[3]])==1:byid[next(iter(bridge[k[3]]))].add(k)
save('全部球员名单','uid 中文名 英文候选 映射状态 官网别名 生日 身高 体重 主页号码 位置 赛季球队 新浪编号 新浪名称 国籍候选 新浪生日',([u,n,translate(n),status(n),join(names[u]),*bio[u],join(pos[u]),join(hist[u]),*details(u)] for u,n in pn.items()))
save('全部球队及历史名称映射','赛季 球队ID 官网显示名 英文简称候选 简称 历史名称 新浪编号',([y,c,n,east.get(c,english(n)),short.get(c,n),join(names[c]),join(i for i,a in club.items() if a==c)] for (y,c),n in tn.items()))
save('球员分队统计','赛季 阶段 球队ID 新浪ID 姓名 官网候选ID 生日 国籍 身高 号码 '+ ' '.join(sp[next(iter(sp))]),([*i,sn[i],join(rev[i]),*sb[i[3]],*[v[m] for m in sp[next(iter(sp))]]] for i,v in sp.items()))
print('remaining2',[(k,v['pts']-teamsum[k]['pts']) for k,v in team.items() if abs(v['pts']-teamsum[k]['pts'])>100])
champ={season(y):club['3' if y<=2000 or y==2002 else '4' if y==2001 else '1'] for y in range(1995,2005)}
champ.update({y:d.most_common(1)[0][0] for y,d in fn.items()})
old='https://sports.people.com.cn/n/2014/0331/c22176-24778228.html'
record='https://sports.sina.com.cn/basketball/nba/2026-01-27/doc-inhiuixs5472615.shtml'
labels.update(net='净胜分',wpct='胜率')
eng.update(net='Point differential',wpct='Win %')
avgs='mp pts orb drb trb ast stl blk tov pf fg fga th tha ft fta tw twa lost net'.split()
for m in avgs:labels[m+'pg']='场均'+labels[m];eng[m+'pg']=eng[m]+' per game'
for m in ['fg','th','tw','ft']:labels[m+'pct']=labels[m]+'率';eng[m+'pct']=eng[m]+'%'
def unit(m):
 if m.endswith('pct') or m in ['ts','efg']:return '%'
 if m in ['g','w','l','gs']:return '场'
 if m.startswith('mp'):return '分钟'
 return '分' if m.replace('pg','') in ['pts','lost','net','high'] else '次'
save('指标映射','代码 名称 英文 单位',([m,n,eng[m],unit(m)] for m,n in labels.items()))
save('阶段映射','阶段 英文 汇总规则',[(reg,'Regular Season','可加'),(po,'Playoffs','含总决赛'),(fin,'Finals','仅切片')])

save('逐场赛果','赛季 阶段 轮次 日期 主队ID 主队 主分 客队ID 客队 客分 比赛ID',prior+[r[:4]+[cid(r[0],r[4])]+r[5:7]+[cid(r[0],r[7])]+r[8:] for r in games.values()])
vs=[];datescores={};offgames={}
for y,s,rd,day,h,hn,x,a,an,b,i in prior+list(games.values()):
 if y>='2005':h,a=cid(y,h),cid(y,a)
 z=officialgame.get((y,s,day,h));z2=officialgame.get((y,s,day,a))
 state='同源互证' if y<'2005' else '同分' if z==[a,x,b] and z2==[h,b,x] else '来源冲突' if z else '待核验'
 vs.append([y,s,i,day,h,a,x,b,*(z or ['','','']),state])
 datescores[y,s,day,h]=(i,x);datescores[y,s,day,a]=(i,b)
 offgames[i]=(y,s,day,h,a,x,b)
save('逐场比分来源对照','赛季 阶段 比赛ID 日期 主ID 客ID 赛果主分 赛果客分 官网对手 官网主分 官网客分 状态',vs)
print('vs',Counter(r[-1] for r in vs))
efinal=defaultdict(set)
for y in sorted(champ):
 if y>='2005':continue
 seq=sorted([r for r in prior if r[0]==y and r[1]==po and champ[y] in (r[4],r[7])],key=lambda r:r[3])
 if not seq:continue
 pair={seq[-1][4],seq[-1][7]}
 for r in seq:
  if {r[4],r[7]}!=pair:continue
  for c,x,l in [(r[4],r[6],r[9]),(r[7],r[9],r[6])]:
   efinal[y,c].add(r[3])
   a=st[y,fin,c];a.update(dict(g=1,pts=x,lost=l,w=int(x>l),l=int(l>x)));a['high']=max(a['high'],x)
for i in sorted(finals):
 y,s,day,h,a,x,b=offgames[i]
 for c in (h,a):efinal[y,c].add(day)
for i,r in enumerate(vs):
 y,s,mid,d,c,u,x,b,*other=r
 if r[-1]=='待核验' and min(x,b)>0:
  possible=[day for day,h,t,v,ok in logs['T',y,s,c] if officialgame.get((y,s,day,c))==[u,x,b]]
  if len(possible)==1:
   r[8:]=[u,x,b,'日期差异',possible[0]]
 if len(r)==12:r.append('')
save('逐场比分来源对照','赛季 阶段 比赛ID 日期 主ID 客ID 赛果主分 赛果客分 官网对手 官网主分 官网客分 状态 官网异日',vs)

def metrics(v):
 a={m:r for m,r in v.items() if m in labels}
 if a.get('gs',0)>a['g']:a.pop('gs')
 if 'orb' in a and a['orb']+a['drb']!=a['trb']:a.pop('orb');a.pop('drb')
 if 'fg' in a:
  a.update(tw=a['fg']-a['th'],twa=a['fga']-a['tha'])
  for m in ['fg','th','tw','ft']:
   if a[m+'a']:a[m+'pct']=round(100*a[m]/a[m+'a'],4)
  if a['fga']:a['efg']=round(100*(a['fg']+.5*a['th'])/a['fga'],4)
  if a['fga']+a['fta']:a['ts']=round(50*a['pts']/(a['fga']+.44*a['fta']),4)
 if 'lost' in a and 'pts' in a:a['net']=a['pts']-a['lost']
 if a['g']:
  if 'w' in a:a['wpct']=round(100*a['w']/a['g'],4)
  for m in avgs:
   if m in a:a[m+'pg']=round(a[m]/a['g'],4)
 return a
T={};P={};ta=[];pa=[];rankrows=[];evidence={};origin={};delta=[];peak={};stats={}
for y,s,i,t,u,n,no,mp,gs,*v in players:
 if u in ("S0","S1"):u+="_"+t+"_"+n
 for b in ([s,fin] if i in finals else [s]):
  k=y,b,cid(y,t),u
  if k in sp and v[-2]==sp[k]['high']:peak[k]=i
def issue(kind,k,n,reason,v,b):delta.append([kind,*k,n,reason,v,b])
def scoringlines(typ,k,v):
 l=logs.get((typ,*k),[])
 if not l or not v['g']:return []
 if typ=='P' and k[0]<'2001' and k not in splitclubs:
  events=teamdates(*k[:2],grouped[k])
  ll=[i for i in l if i[:3] in events]
  if len(ll)==v['g'] and sum(i[3]['pts'] for i in ll)==v['pts']:l=ll
 if len({r[:3] for r in l})!=len(l) or sum(i[3]['pts'] for i in l)!=v['pts']:return []
 if len(l)==v['g']:return l
 if typ=='T' and k[0]=='2022-23' and len(l)<v['g'] and sum(i[3]['lost'] for i in l)==v['lost']:return l
 if typ=='P' and ({r[:3] for r in l}<=teamdates(*k[:2],grouped[k]) or (len({i[0] for i in l})==len(l) and all(sum(row[3][m] for row in l)==v[m] for m in logcols[:7]))):return l
 return []
def scorelog(typ,k,v):return bool(scoringlines(typ,k,v))
recovered=set();peaksource={}
mixedkey=('1998-99',po,'100003388')
for k,v in team.items():
 y,s,u=k;r=st.get(k,{});n=tn[y,u];z=teamsum[k]['pts'];b=grade(v)
 ta.append([*k,n,v['g'],r.get('g'),v['pts'],z,v['pts']-z,r.get('pts'),v['lost'],r.get('lost'),b,r.get('checked'),r.get('conf')])
 if v['pts']!=z:issue('球队',k,n,'分队归属小计',v['pts'],z)
 if not b:issue('球队',k,n,'投篮公式',v['pts'],2*v['fg']+v['th']+v['ft'])
 for m in ['g','pts','lost','w']:
  if r and v[m]!=r[m]:issue('球队',k,n,m+'与逐场',v[m],r[m])
 a=v.copy()
 if not b:
  for m in 'fg th ft fga tha fta'.split():a.pop(m)
  if v['pts'] not in (z,r.get('pts'),sum(i[3]['pts'] for i in logs['T',*k])):a.pop('pts')
 if scorelog('T',k,v):a['high']=max(i[3]['pts'] for i in logs['T',*k])
 if r and all(v[m]==r[m] for m in ['g','pts','lost']):a['high']=r['high']
 if not b and (y,u) in {('1999-00','29124'),('2015-16','29135')}:
  lines=[r[3] for pk,r in pl.items() if pk[:2]==(y,s) and grouped[pk]==u]
  assert lines and all(grade(d) for d in lines) and sum(d['pts'] for d in lines)==v['pts']
  a.update({m:sum(d[m] for d in lines) for m in logcols[1:7]});assert grade(a)
  recovered.add(k)
 T[k]=metrics(a)
 evidence['T',k]='官网累计表'+('＋新浪赛果同分' if r and v['pts']==r['pts'] else '·单源')
 if s==reg:
  j,w,e=rank.get((y,u),('',{},{}));home=[]
  for m in ['主场战绩','客场战绩']:
   l=re.findall(r'\d+',e.get(m) or '');home+=l if len(l)==2 else ['','']
  if '' not in home and sum(map(int,home))!=v['g']:home=['']*4
  if w and any(v[m]!=w[m] for m in ['w','l']):issue('排名',k,n,'官网战绩与统计不同',w,v['w']);j=''
  rankrows.append(['CBA',y,s,u,n,n,'','','','',v['g'],v['w'],v['l'],round(v['w']/v['g'],5),a.get('pts'),a['lost'],T[k].get('net'),*home,(y,po,u) in team if y in champ else '', '冠军' if champ.get(y)==u else '',scope(y,s),'已通过','官网战绩及统计表'+(('＋'+old if y<'2005' else '＋新浪决赛赛果') if champ.get(y)==u else ''),j,e.get('积分'),short.get(u,n),east.get(u,english(n)),T[k].get('ptspg'),T[k].get('lostpg')])
for k,(n,t,p,v) in pl.items():
 if k==wat:
  P[k]=metrics(dict(v,high=max(r[-2] for r in wl)));origin[k]='29138';evidence['P',k]='新浪45场＋第34轮战报，球队总分复核'
  pa.append([*k,n,t,'29138',46,956,'','未取得','S1047',956,0,36,max(wl,key=lambda a:a[-2])[2],'战报补证']+['']*6)
  continue
 y,s,u=k;c=grouped[k];li=parts.get(k,[]);r=merged(li);b=grade(v);a=v.copy()
 same=bool(li and r['pts']==v['pts'])
 if li and not same:issue('球员',k,n,'逐场得分与官网',v['pts'],r['pts'])
 if not b:
  issue('球员',k,n,'投篮或出手异常',v['pts'],2*v['fg']+v['th']+v['ft'])
  for m in 'fg th ft fga tha fta'.split():a.pop(m)
  if not same and not (logs.get(("P",*k)) and len(logs["P",*k])==v["g"] and sum(d[3]["pts"] for d in logs["P",*k])==v["pts"]):a.pop('pts')
 if same and not r['bad'] and r['g']==v['g']:
  a.update(high=r['high'],dd=r['dd'],td=r['td'])
 pa.append([*k,n,t,c,v['g'],v['pts'],2*v['fg']+v['th']+v['ft'],b,join(i[3] for i in li),r.get('pts'),r.get('bad'),r.get('high'),join(peak.get(i,'') for i in li if sp[i]['high']==r['high']),'同分' if same else '来源冲突' if li else '未取得逐场对照',v['fg'],v['fga'],v['th'],v['tha'],v['ft'],v['fta']])
 if scorelog('P',k,v):
  ll=scoringlines('P',k,v)
  a['high']=max(i[3]['pts'] for i in ll)
  logmetrics.add((k,'high'))
  stats5=['pts','trb','ast','stl','blk']
  sums=logtotal(ll)
  if all(m in sums and sums[m]==v.get(m) for m in stats5):
   for m,limit in [('dd',2),('td',3)]:
    a[m]=sum(sum(row[3][h]>=10 for h in stats5)>=limit for row in ll)
    logmetrics.add((k,m))
  ex=extras.get(('P',*k),{})
  if len(ll)==v['g'] and len(ll)==len(logs['P',*k]) and linked(k,c):
   if 'mp' not in a and 'mp' in ex and len(ex['mp'])==len(ll) and max(ex['mp'])<=80 and sum(ex['mp'])>0:
    a['mp']=sum(ex['mp']);logmetrics.update([(k,'mp'),(k,'mppg')])
   if 'orb' in ex and 'drb' in ex and sums.get('trb')==v.get('trb') and all(len(ex[m])==len(ll) for m in ('orb','drb')) and all(ex['orb'][j]+ex['drb'][j]==i[3]['trb'] for j,i in enumerate(ll)):
    if 'orb' not in a or a['orb']+a['drb']!=a['trb']:
     for m in ('orb','drb'):a[m]=sum(ex[m]);logmetrics.update([(k,m),(k,m+'pg')])
 if logok('P',k,v):
  lines=logs['P',*k]
  a['high']=max(i[3]['pts'] for i in lines)
  if s==po and (y,c) in efinal and len(efinal[y,c])==st[y,fin,c]['g']:
   frows=[i[3] for i in lines if i[0] in efinal[y,c]]
   if frows and any(any(f.values()) for f in frows):
    total=Counter()
    for item in frows:total.update(item)
    fk=y,fin,u;P[fk]=metrics(dict(total,g=len(frows),high=max(i['pts'] for i in frows)));origin[fk]=c
    if len(lines)!=v['g']:
     P[fk]={m:h for m,h in P[fk].items() if m!='g' and not m.endswith('pg')}
    evidence['P',fk]='官网球员日志复算'
 if not c:issue('球员',k,n,'球队未取得',t,'')
 if 'high' not in a and v['g']:
  if not v['pts']:
   a['high']=0;peaksource[k]='官网有出场且累计零分'
  elif k in {('1997-98',reg,'100003264'),('2000-01',po,'100003156')}:
   rr0=[j for j in oldrows if j[:2]==[y,s] and j[5]==c and j[7]==n]
   assert len(set(j[6] for j in rr0))==1 and len(set(j[3] for j in rr0))==len(rr0)
   assert all(j[17] for j in rr0) and all(sum(j[10+i] for j in rr0)==v[m] for i,m in enumerate(logcols[:7]))
   a['high']=max(j[10] for j in rr0);peaksource[k]='新浪旧版逐场投篮及得分与官网累计一致'
  elif k==('2014-15',reg,'100004043'):
   assert same and not r['bad'] and r['high']==max(z[3]['pts'] for z in logs['P',*k])==9
   a['high']=9;peaksource[k]='新浪累计同分，官网与新浪最高一致'
 if k==mixedkey:issue('球员',k,n,'多人合并风险，禁止按个人入库',v['g'],team[y,s,c]['g'])
 P[k]=metrics(a);origin[k]=c
 evidence['P',k]='官网累计表'+('＋新浪逐场同分' if same else '·单源')
# A zero-minute log can be present even when it is excluded from GP.
# Recover only scoring fields when the individual and every team total agree.
finalbox=defaultdict(Counter)
for (yy,ss,uid),clubid in grouped.items():
 if ss==po and (yy,clubid) in efinal:
  for day,h,opp,w,ok in logs.get(('P',yy,ss,uid),[]):
   if day in efinal[yy,clubid]:finalbox[yy,clubid][day]+=w['pts']
for (yy,ss,uid),clubid in grouped.items():
 fk=yy,fin,uid
 if ss!=po or fk in P or (yy,clubid) not in efinal:continue
 dates=efinal[yy,clubid];lines=logs.get(('P',yy,ss,uid),[])
 if not lines or not dates or not all(ok for d,h,o,w,ok in lines) or len({r[0] for r in lines})!=len(lines):continue
 if not all(finalbox[yy,clubid][d]==datescores[yy,po,d,clubid][1] for d in dates):continue
 if sum(r[3]['pts'] for r in lines)!=P[yy,po,uid].get('pts'):continue
 sub=[r[3] for r in lines if r[0] in dates]
 if not sub or not any(a['pts'] for a in sub):continue
 values={m:sum(a[m] for a in sub) for m in logcols[:7]}
 values['high']=max(a['pts'] for a in sub)
 P[fk]={m:x for m,x in metrics(dict(values,g=0)).items() if m!='g'}
 origin[fk]=clubid;evidence['P',fk]='官网日志复算，出场口径差异仅收投篮及得分'
for k,r in st.items():
 y,s,c=k
 if s!=fin:continue
 fl=[v for day,h,opp,v,valid in logs['T',y,po,c] if day in efinal[y,c] and valid]
 if len(fl)==r['g'] and sum(v['pts'] for v in fl)==r['pts']:
  for m in logcols[1:]:
   if all(m in v for v in fl):r[m]=sum(v[m] for v in fl)
 T[k]=metrics(r);evidence['T',k]='新浪总决赛赛果复算' if y>='2005' else '官网双方日志复算'
 for i in pool[k]:
  v=sp[i];a=y,po,c,i[3]
  if not v['bad'] and grade(v) and '_' not in i[3] and len(rev[a])==1 and sn[i]:
   u=next(iter(rev[a]));key=y,s,u
   if a not in parts.get((y,po,u),[]) or not P[y,po,u].get('pts',0)>=v['pts']:continue
   if key in P:continue
   d=dict(v);d.pop('g');P[key]={m:h for m,h in metrics(dict(d,g=0)).items() if m!='g'}
   origin[key]=c;evidence['P',key]='新浪总决赛逐场个人公式＋全队合计'
save('球队得分赛季对照','赛季 阶段 ID 名称 场数 新浪场数 官网得分 分队合计 差额 新浪得分 官网失分 新浪失分 投篮通过 个人通过场次 技术表及分节通过场次',ta)
save('球员赛季得分对照','赛季 阶段 ID 名称 官网球队 复核归属 场数 官网得分 投篮复算 公式通过 新浪ID 逐场得分 异常场数 最高候选 对应比赛 对照 fg fga th tha ft fta',pa)
save('得分终审差异明细','类别 赛季 阶段 ID 名称 原因 官网 对照',delta)
def header(f):
 import gzip
 path=root/'.cache/篮球整改/NBA/当前交付'/('NBA'+f+'.csv')
 stream=path.open(encoding='utf-8-sig') if path.exists() else gzip.open(path.with_suffix('.csv.gz'),'rt',encoding='utf-8-sig')
 with stream as table:
  return table.readline().strip().removesuffix(',统计方法,对照来源').replace(',',' ')
save('CBA球队排名榜',header('球队排名榜')+' 联赛顺位 积分 简称 英文简称候选 场均得分 场均失分',rankrows,F)
def longrows(D,kind):
 bins=defaultdict(list)
 for (y,s,u),v in D.items():
  for m,h in v.items():bins[y,s,m].append(h)
 ranks={k:{h:j for j,h in reversed(list(enumerate(sorted(l,reverse=True),1)))} for k,l in bins.items()}
 for k,v in D.items():
  y,s,u=k;n=pn[u] if kind=='P' else tn[y,u]
  base=['CBA',y,s,u,n,n]
  if kind=='P':base+=[origin[k],join(names[u]-{n}),bio[u][0],status(n)]
  for m,h in v.items():
   src=evidence[kind,k]
   if m in ('high','dd','td'):src='官网日志复算' if (s==fin and evidence[kind,k].startswith('官网') or m=='high' and (kind,*k) in logs and s!=fin and scorelog(kind,k,(team[k] if kind=='T' else pl[k][-1]))) else '新浪逐场复算'
   elif s!=fin and m not in ['pts','ptspg']:src='官网累计表或同源复算'
   if kind=='T' and s==fin and m not in ('g','pts','w','l','wpct','lost','net','netpg','high','ptspg','lostpg'):src='官网日志复算'
   if kind=="P" and k==wat:src=evidence[kind,k]
   if kind=="P" and (k in supplemented or (k,m) in logmetrics):src="官网个人日志复算"
   if kind=='P' and k in splitclubs:src='官网分队日志复算＋新浪旧版补列场次复核'
   if kind=='T' and k in recovered and m.removesuffix('pg').removesuffix('pct') in ('fg','fga','tw','twa','th','tha','ft','fta','ts','efg'):src='官网球员投篮汇总，球队原表公式异常'
   if kind=='P' and m=='high' and k in peaksource:src=peaksource[k]
   if kind=='P' and k in gp_review and (m=='g' or m.endswith('pg')):src='CBA官网逐场核实出场，按核实场次复算'
   yield [*base,m,labels[m],h,unit(m),ranks[y,s,m][h] if m in ('pts','ptspg','th','fg','ft') and s!=fin else '','已通过',src,scope(y,s),translate(n) if kind=='P' else east.get(u,english(n))]
mixed=P.pop(mixedkey)
assert mixed['pts']==115 and mixed['g']==9
save('疑似合并编号隔离','赛季 阶段 编号 姓名 指标 原值 原因',([*mixedkey,pn[mixedkey[2]],m,v,'球队仅5场，新浪分列杰文与杰杰，暂停个人入库'] for m,v in mixed.items()))
for D,kind,f in [(T,'T','球队统计榜'),(P,'P','球员统计榜')]:save('CBA'+f,header(f)+' 英文名称候选',longrows(D,kind),F)
from datetime import datetime,timezone,timedelta
def stream(path):
 with path.open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def readback(kind,f):
 D=defaultdict(dict);seen=0
 for row in stream(F/('CBA'+f+'统计榜.csv')):
  k=row['赛季'],row['赛事阶段'],row[f+'编号'];m=row['统计指标代码'];v=row['统计值']
  assert row['数据核验状态']=='已通过' and m not in D[k] and v and row['联赛代码']=='CBA',(k,m)
  D[k][m]=float(v) if '.' in v else int(v);seen+=1
 for k,v in D.items():
  if 'fg' in v:
   assert 2*v['tw']+3*v['th']+v['ft']==v['pts'] and v['fg']==v['tw']+v['th'] and v['fga']==v['twa']+v['tha'],k
   for m in ['fg','tw','ft','th']:
    assert 0<=v[m]<=v[m+'a'],k
    if v[m+'a']:assert abs(v[m+'pct']-100*v[m]/v[m+'a'])<.000051,k
   if v['fga']:assert abs(v['efg']-50*(2*v['fg']+v['th'])/v['fga'])<.000051
   if v['fga']+v['fta']:assert abs(v['ts']-50*v['pts']/(v['fga']+.44*v['fta']))<.000051
  for m in avgs:
   if m+'pg' in v:assert abs(v[m+'pg']-v[m]/v['g'])<.000051
  assert v.get('gs',0)<=v.get('g',0) and v.get('high',0)<=v.get('pts',0),k
  if 'w' in v:assert v['w']+v['l']==v['g']
  if k[1]==fin and 'pts' in v and 'pts' in D.get((k[0],po,k[2]),{}):assert v['pts']<=D[k[0],po,k[2]]['pts'],k
 return D,seen
TT,nt=readback('T','球队');PP,np=readback('P','球员')
rr=list(stream(F/'CBA球队排名榜.csv'))
assert len(rr)==len({(r['赛季'],r['球队编号']) for r in rr})
for r in rr:
 k=r['赛季'],reg,r['球队编号'];assert int(r['胜场'])+int(r['负场'])==int(r['比赛场次'])==TT[k]['g']
 if r['总得分']:assert int(r['总得分'])==TT[k]['pts']
assert set(team)=={k for k in TT if k[1]!=fin} and set(pl)-{mixedkey}=={k for k in PP if k[1]!=fin}
seen=set();game_ids=set()
for row in stream(A/'逐场赛果.csv'):
 key=row['日期'],*sorted((row['主队ID'],row['客队ID']))
 assert key not in seen and row['比赛ID'] not in game_ids,key
 seen.add(key);game_ids.add(row['比赛ID'])
print('verified',np,nt,len(rr),len(seen),flush=True)
want='pts g trb ast stl blk tov fg fga th tha ft fta fgpct thpct ftpct high w l lost'.split()
save('查询核验索引','类别 赛季 阶段 编号 名称 '+' '.join(want),([kind,*k,pn[k[2]] if kind=='P' else tn[k[0],k[2]],*[v.get(m) for m in want]] for kind,D in [('T',TT),('P',PP)] for k,v in D.items()))
by=defaultdict(list);car=defaultdict(Counter);cov=[];leaders=[];gaps=[['P',*mixedkey,'合并编号','待核验']];counts=Counter()
for kind,D in [('T',TT),('P',PP)]:
 for (y,s,u),v in D.items():
  by[kind,y,s].append((u,v))
  if s!=fin:
   counts[kind]+=1
   for code in v:counts[kind,code]+=1
   if kind=='P' and 'pts' in v:car[u,s].update({'pts':v['pts'],'g':v['g'],'stages':1})
   for m in ['pts','fg','mp','high','orb','gs'] if kind=='P' else ['pts','fg','high','orb']:
    if m=='high' and kind=='P' and not v['g']:continue
    if m not in v:gaps.append([kind,y,s,u,m,'待核验' if m in ['fg','pts'] else '未取得'])
for u in pn:
 if not bio[u][0]:gaps.append(['P','','',u,'生日','未取得'])
 if pn[u] not in foreign:gaps.append(['P','','',u,'真实英文名','待核验'])
def subtotal(u,s):return car[u,s]['pts'] if car[u,s]['stages'] else None
def life(u):
 a,b=subtotal(u,reg),subtotal(u,po);return (a or 0)+(b or 0)
bench={'易建联':12781,'朱芳雨':11165,'哈德森':13076}
save('球员生涯得分核验','ID 姓名 常规赛 季后赛 已核小计 官网赛季原值合计 公开纪录 对照网址',([u,pn[u],subtotal(u,reg),subtotal(u,po),life(u),sum(v for k,v in rawpoints.items() if k[2]==u) if any(k[2]==u for k in rawpoints) else None,bench.get(pn[u]),record if pn[u] in bench else ''] for u in sorted(pn,key=life,reverse=True)))
for y in sorted(champ.keys()|{season(2026)}):
 for s in [reg,po,fin]:
  t=by['T',y,s];p=by['P',y,s]
  if not t:continue
  def total(li,m):return sum(v[m] for u,v in li if m in v)
  def count(li,m):return sum(m in v for u,v in li)
  gt=total(t,'g')//2;gc=sum(1 for r in vs if r[:2]==[y,s]) if s!=fin else sum(r[0]==y and (r[2] in finals or r[3] in efinal[y,r[4]]) and r[1]==po for r in vs)
  rawt=sum(v['pts'] for k,v in team.items() if k[:2]==(y,s)) if s!=fin else total(t,'pts')
  rawp=sum(val for k,val in rawpoints.items() if k[:2]==(y,s)) if s!=fin else None
  cov.append([y,s,len(t),gt,gc,len(p),count(t,'pts'),count(p,'pts'),count(t,'fg'),count(p,'fg'),rawt,total(t,'lost'),rawp,rawt-total(t,'lost'),rawt-rawp if rawp!=None else '',total(t,'pts'),total(p,'pts'),total(t,'pts')-total(p,'pts'),sum(r[0]==y and r[1]==s and r[11]=='同分' for r in vs),sum(r[0]==y and r[1]==s and r[11]=='来源冲突' for r in vs)])
  if s==reg:
   top=max(p,key=lambda i:i[1].get('pts',-1));avg=max((i for i in p if y!='2023-24' or i[1]['g']>=34),key=lambda i:i[1].get('ptspg',-1))
   ref={'2023-24':('高登','https://sports.sina.cn/cba/2024-04-06/detail-inaqxmni8074063.d.html'),'2024-25':('萨姆纳','https://sports.sina.com.cn/basketball/nba/2025-11-28/doc-infyyanx9131803.shtml')}.get(y,('',''))
   leaders.append([y,s,pn[top[0]],top[1]['pts'],pn[avg[0]],avg[1]['ptspg'],avg[1]['g'],*ref,'至少34场' if y=='2023-24' else '门槛未核'])
save('得分终审赛季对照及覆盖矩阵','赛季 阶段 球队 场次折半 已收比赛 球员 球队得分项 球员得分项 球队投篮组 球员投篮组 原球队得分 原失分 原球员得分 得失差 原队员差 交付球队分 交付球员分 交付差 新浪同分 比分冲突',cov)
save('历史得分王核验','赛季 阶段 总分领先 得分 场均领先 场均分 出场 媒体得分王 来源 门槛',leaders)
save('待复核及未取得','类型 赛季 阶段 ID 指标 状态',gaps)
refs={
1995:('胡卫东','k/2005-10-27/18411847761'),1996:('胡卫东','k/2005-10-27/18431847763'),2000:('孙军','k/2005-10-27/18501847772'),2001:('刘玉栋','k/2005-10-27/18531847774'),2003:('高德','k/2004-03-30/0150826649'),2008:('斯奈德','cba/2009-03-20/22224280611'),2012:('杜比','cba/2013-02-19/04256426436'),2013:('吉布森','cba/2014-04-08/15347110115'),2021:('高登','basketball/cba/2022-03-23/doc-imcwiwss7584514'),2025:('特奎维恩·史密斯','basketball/nba/2026-04-25/doc-inhvskfe3918014')}
for row in leaders:
 yy=int(row[0][:4])
 if yy in refs:
  name,path=refs[yy];row[7:9]=[name,'https://sports.sina.com.cn/'+path+'.shtml']
  if yy==1996:row[-1]='报道含季后赛'
  if yy==2008:row[-1]='至少40场'
save('历史得分王核验','赛季 阶段 总分领先 得分 场均领先 场均分 出场 媒体得分王 来源 门槛',leaders)
recordbook={}
def addhigh(y,s,i,d,u,n,x,src):
 if (y,s) not in recordbook or recordbook[y,s][6]<x:recordbook[y,s]=[y,s,i,d,u,n,x,src]
for y,s,i,t,u,n,*a in players:
 if not a[-1]:continue
 for b in ([s,fin] if i in finals else [s]):addhigh(y,b,i,offgames[i][2],u,n,a[-2],url+'schedule/show/'+i+'/')
suspense=[];officialcomp=[];box=defaultdict(dict)
for (y,s,u),(n,t,p,v) in pl.items():
 l=logs.get(('P',y,s,u),[])
 if not l:continue
 c=grouped[y,s,u];z=sum(i[3]['pts'] for i in l)
 officialcomp.append([y,s,u,n,v['g'],len(l),v['pts'],z,z-v['pts'],sum(not i[4] for i in l),logok('P',(y,s,u),v)])
 for day,h,op,w,ok in l:
  if (y,s,u) in splitclubs:
   c=next(j for j in splitclubs[y,s,u][:2] if (day,h,op) in teamdates(y,s,j))
  elif '|' in grouped[y,s,u]:
   opts=[j for j in grouped[y,s,u].split('|') if (day,h,op) in teamdates(y,s,j)]
   if len(opts)!=1:continue
   c=opts[0]
  i=datescores.get((y,s,day,c),[''])[0]
  if y<'2005':
   homeid='C'+day.replace('-','')+'_'+str(c if h=='主' else tid(y,op))
   if homeid in offgames and c in offgames[homeid][3:5]:i=homeid
  if y<'2005':
   cs=[cc for cc,hh,oo,_,_ in byday[y,s,day] if hh==h and oo==op]
   if len(cs)==1 and cs[0]!=c:
    target=cs[0];dest=datescores.get((y,s,day,target),[''])[0]
    if dest and ok:
     box[dest,target][u]=w['pts']
     suspense.append([y,s,day,dest,target,u,n,c,w['pts'],op,'归队候选，身份未定，不计入个人'])
    continue
  if i:box[i,c][u]=w['pts']
  if not i or not ok:continue
  for b in ([s,fin] if s==po and day in efinal[y,c] else [s]):addhigh(y,b,i,day,u,n,w['pts'],sources['logP'+y[:4]+'_'+('1' if s==reg else '2')+'_'+u])
save('早期跨队日志待核','赛季 阶段 日期 比赛ID 逐场球队 日志ID 日志姓名 累计球队 得分 对手 处理',suspense)
save('单场得分纪录','赛季 阶段 比赛ID 日期 ID 姓名 得分 来源',sorted(recordbook.values()))
save('个人日志与累计对照','赛季 阶段 ID 姓名 出场 日志场数 原分 日志分 差 公式异常 全通过',officialcomp)
# Preserve the source season totals separately from adjudicated game results.
rulings={
 '4503':(129,125,'https://sports.sohu.com/20100206/n270099235.shtml'),
 '6040':(115,102,'https://cba.sports.sina.com.cn/cba/schedule/show/6040/'),
 '14770':(137,98,'https://bnews.7m.com.cn/news/20161221/158932.shtml'),
 '18868':(76,88,'https://sports.sina.com.cn/basketball/cba/2020-06-24/doc-iirczymk8831778.shtml')}
def selected_score(i,a,x,b,op,ox,ob,state):
 if i in rulings:
  assert (x,b)==rulings[i][:2] and state=='来源冲突',i
  return rulings[i][:2]
 return (ox,ob) if op==a and state=='来源冲突' else (x,b)
assert set(rulings)<=set(offgames)
checks=[];rawside={(i,cid(y,t)):(tot,ps,qs,ok) for y,s,i,t,n,x,l,tot,ps,q,qs,ok in sides}
for r in oldrows:
 rawside[r[3],r[5]]=('',r[-3],'',int(r[-1]))
for y,s,i,day,h,a,x,b,op,ox,ob,state,d2 in vs:
 sx,sb=selected_score(i,a,x,b,op,ox,ob,state)
 for c,val,off,chosen in [(h,x,ox,sx),(a,b,ob,sb)]:
  tot,ps,qs,ok=rawside.get((i,c),('','','',''))
  if i=='20568' and c=='29135':
   assert ps==87 and any(r[0]==day and r[3]['pts']==12 for r in logs['P',y,s,'100081780'])
  if i=='3174':qs=100 if c=='29140' else 90
  v=box.get((i,c));z=sum(v.values()) if v else ''
  refs={'3174':press,'14770':'https://sports.sina.com.cn/cba/2016-12-21/doc-ifxyxusa4646359.shtml','20522':'https://sports.sina.com.cn/basketball/cba/2022-12-06/doc-imqqsmrp8804698.shtml','20568':'https://epaper.qingdaonews.com/qdzb/h5/html5/2022-12/19/content_18902_7116249.htm'}
  if i in rulings:
   assert tot==ps==qs==chosen and ok,i
   refs[i]=rulings[i][2]
  checks.append([y,s,i,day,c,val,off,state,tot,ps,qs,z,int(bool(ok) and ps==chosen),qs==chosen,tot==chosen,z==chosen,chosen,refs.get(i,sources.get(archive.get(i),'')),ok,qs==val,tot==val,z==val])
preferred=defaultdict(Counter);adj=defaultdict(Counter)
for y,s,i,day,h,a,x,b,op,ox,ob,state,d2 in vs:
 x,b=selected_score(i,a,x,b,op,ox,ob,state)
 for c,z,l in [(h,x,b),(a,b,x)]:preferred[y,s,c].update(dict(pts=z,lost=l,g=1,w=int(z>l)))
 if y=='2022-23' and str(i) in '20516 20847 20848 20849 20850 20851 20852 20853'.split():
  assert {x,b}=={0,20}
  adj[y,s,h].update(pts=x,lost=b);adj[y,s,a].update(pts=b,lost=x)
def netdiff(k,v,m):return v[m]-team[k][m]-adj[k][m]
save('优先比分逐队复算','赛季 阶段 球队ID 场数 胜场 得分 失分 场差 胜差 得分差 失分差 统计剔除得分 统计剔除失分 净得分差 净失分差',([*k,*[v[m] for m in ('g','w','pts','lost')],*[v[m]-team[k][m] for m in ('g','w','pts','lost')],adj[k]['pts'],adj[k]['lost'],netdiff(k,v,'pts'),netdiff(k,v,'lost')] for k,v in sorted(preferred.items())))
save('得分候选与逐场对照','赛季 阶段 比赛ID 日期 ID 赛果 官网日志 对照 技术表 新浪个人 分节合计 官网个人可得小计 新浪个人通过 分节同分 技术同分 官网个人同分 优先比分 补证 原赛果新浪个人通过 原赛果分节同分 原赛果技术同分 原赛果官网个人同分',checks)
for f in files:
 q,yy,m=re.fullmatch(r'(tot1|tot2|standing|players)(\d{4})_(\d)',f).groups()
 sources[f]=baseurl+(f'player-base-list?pageNumber=1&pageSize=650&season={yy}&matchTypeId={m}&countRanger=2&playerRanger=1&sort=3&rank=1' if q=='players' else f'teams/seasons/{yy}/standings' if q=='standing' else f'teams/basic-data?season={yy}&matchTypeId={m}&statisticalDimension=2&selfOrOther={q[-1]}&isAsc=false&sortStr=winRateSort&pageSize=650')
 if q=='players' and yy=='1996':sources['fix'+yy+'_'+m]=sources[f]
for u in pn:
 if u!='S1047':sources['bio'+u]='https://www.cbaleague.com/data/#/players/'+u+'/stats'
tz=timezone(timedelta(hours=8))
def snap(f):
 p=Path(f)
 if not p.is_file():return [f,sources[f],'','','','未取得']
 a=p.read_bytes()
 return [f,sources[f],datetime.fromtimestamp(p.stat().st_mtime,tz).isoformat(),len(a),hashlib.sha256(a).hexdigest(),'缓存']
with ThreadPoolExecutor(12) as workers:snapshots=list(workers.map(snap,sorted(sources)))
save('来源与快照','缓存键 URL 北京时间 字节 SHA256 状态',snapshots)
from basketball_sources import add_urls
add_urls(root,'CBA')
sys.path.insert(0,str(root))
import query
tests=[]
for q,expected in [('姚明在CBA生涯一共得到多少分',3161),('易建联的CBA生涯总得分是多少',12781),('王治郅的CBA生涯场均得分是多少',22.478),('郭艾伦2022-23赛季场均得分',17),('周琦2023-24赛季场均篮板',11.6786),('马布里在CBA一共得到多少分',7001),('朱芳雨职业生涯命中了多少个三分球',1607),('广东队获得过多少次CBA总冠军',11),('辽宁队2023-24赛季常规赛赢了多少场',43),('2023-24赛季CBA得分王是谁','高登'),('2023-24赛季CBA总得分排名前十的球员有哪些',1496),('2023-24赛季CBA三分命中数排名前十的球员有哪些',178),('2023-24赛季CBA总决赛球员得分情况如何',105),('CBA历史单场最高得分是多少','82'),('Yao Ming在CBA生涯总得分',3161),('Stephon Marbury在CBA生涯总得分',7001),('广东东莞银行获得多少次CBA冠军',11)]:
 ans=query.cba_answer(q,F);rows=ans['记录'];a=rows[0] if rows else {}
 val=a.get('数值',a.get('媒体得分王',a.get('得分'))) if isinstance(a,dict) else a
 tests.append([q,expected,val,len(rows),val==expected and ('前十' not in q or len(rows)==10),json.dumps(ans,ensure_ascii=False)])
save('中文问句实测','问句 预期首值 实际首值 结果数 通过 详情',tests)
print('tests',[(r[0],r[2]) for r in tests if not r[4]])
sizes=[('球队排名榜',len(rr)),('球队统计榜',nt),('球员统计榜',np)]
save('增量入库清单','文件 行数 候选主键 范围 处理',[(f'CBA{f}.csv',n,'联赛代码+赛季+赛事阶段+'+f[:2]+'编号'+('' if f=='球队排名榜' else '+统计指标代码'),'待与目标库做差集','未写库，先映射ID，排除冲突和未确认英文候选') for f,n in sizes])
save('字段映射','文件 列名 建议类型 目标字段',([f,k,'数值' if k in ['统计值','胜场','负场','总得分','总失分','胜率','场均得分','场均失分','净胜分','比赛场次','名次','联赛顺位','积分','主胜','主负','客胜','客负'] else '文本','待只读核对'] for f,n in sizes for k in next(stream(F/('CBA'+f+'.csv')))))
cc=Counter(r[11] for r in vs);gc=Counter(r[-1] for r in gaps);scoreok=sum(r[12]==1 or r[15] for r in checks)
extra_missing='快攻得分 内线得分 二次进攻得分 利用失误得分 替补得分 进攻效率 防守效率 比赛节奏 正负值 逐回合事件'.split()
save('未取得项目清单','范围 指标 原因',[[ '全历史',m,'无已核统一口径或无完整事件流'] for m in extra_missing]+[['早期赛季','逐节及加时','仅有终场或个人日志'],['2026-27','季后赛及总决赛','截至批次日不适用']])
save('补采及新增核验记录','轮次 对象 新增量 核对量 剩余或限制',[
 ['一','官网累计表球员阶段',len(pl)-len(supplemented)-1,sum(r[9]==True for r in pa)-len(supplemented),'个别出手或得分公式异常'],
 ['二','新浪赛果',len(games),sum(r[12]==1 for r in checks),'核对量按球队场计，另有早年缺场'],
 ['三','官网早年配对赛果',len(prior),len(prior),'同源双边配对'],
 ['三','个人日志',len(officialcomp),sum(r[-1] for r in officialcomp),'按球员赛季阶段，部分无日志或日志不全'],
 ['三','官网补列球员赛季阶段',len(supplemented),sum(supplemented.values()),'核对量按分计'],
 ['三','天津报道补列',1,956,'45场947分及1场9分，投篮仍缺'],
 ['三','比分异日匹配',0,cc['日期差异'],'异日比分一致，保留日期差异。未强行消除冲突']])
def rate(a,b):return f'{a:,}/{b:,}（{a/b:.2%}）' if b else '不适用'
def coverage(k,m):return rate(counts[k,m],counts[k]-sum(not r[-1]['g'] for r in pl.values()) if (k,m)==('P','high') else counts[k])
missing=[r for r in cov if r[1]!=fin and r[17]]
table='|赛季|阶段|球队|已收场次|球队分|球员分|交付差|\n|---|---|---:|---:|---:|---:|---:|\n'+'\n'.join('|'+ '|'.join(str(row[i]) for i in [0,1,2,4,15,16,17])+'|' for row in cov)
offagree=sum(all(v[m]==team[k][m] for m in ['g','w','pts','lost']) for k,v in preferred.items())
grade_report=f"""# CBA 得分终审

读取导出的三张 CSV 后，检查主键、得分公式、出手上下界、首发、最高分、场均、命中率、有效命中率和真实命中率。重算容差 0.000051。投篮包含三分，得分按 2 × 投篮命中 + 三分命中 + 罚球命中复算。无出手时不输出命中率。

常规赛和季后赛合计 {len(seen):,} 场，按日期和两队去重。对照官网球队场次折半为 {sum(r[3] for r in cov if r[1]!=fin):,} 场。官网双方配对 {len(prior)} 场，新浪与官网同日同分 {cc['同分']} 场，日期不同但同分 {cc['日期差异']} 场，比分冲突 {cc['来源冲突']} 场，缺官网对照 {cc['待核验']} 场。20 比 0 赛果单列复核，不给个人分配判罚得分。逐场赛果保留原值，优先比分在得分候选与逐场对照中列出。

4503 东莞 129–125 山东、6040 青岛 115–102 天津、14770 上海 137–98 浙江、18868 四川 76–88 山西采用裁定比分，逐场核对表附证据。其余比赛同日双边官网日志优先，缺日志时用新浪赛果。逐场比对标记按优先比分计算，原赛果标记另列。赛季累计榜保留官网原统计，逐队复算单列裁定后与官网的差额，避免改变原投篮数据。场次、胜场、得分与失分均吻合的球队阶段为 {rate(offagree,len(team))}。第 21787 场新浪记录 105 比 88，官网为 105 比 89，[京报体育战报](https://xinwen.bjd.com.cn/content/s67851a6fe4b068c68f0e74ac.html)支持官网。原始冲突数保留该场。

按比赛双方分别计，个人得分合计与优先比分相等且新浪公式通过或官网个人小计同分 {rate(scoreok,len(checks))}，分节含加时同分 {rate(sum(r[13] for r in checks),len(checks))}，技术表同分 {rate(sum(r[14] for r in checks),len(checks))}。缺技术表也计入分母。完整逐回合事件未取得。新浪原始技术行可能包含未出场记录，时间掩码不能按零分钟解释。

{sum(r[13]!=0 for r in cov if r[1]!=fin)} 个主阶段球队得失不平，{len(missing)} 个主阶段交付球队与球员小计不平。下表差额为交付球队减球员，原表差额另见覆盖矩阵。总决赛是季后赛子集，按最后对阵识别，单独展示，球员归属未确认的保留在审核资料。早期其他阶段沿用官网季后赛归类。生涯只累加常规赛和季后赛，均按已核小计展示。

按技术统计口径单独扣除 2022-23 赛季 20516 和 20847 至 20853 共八场判罚比分后，得失分同时吻合 {rate(sum(not netdiff(k,v,'pts') and not netdiff(k,v,'lost') for k,v in preferred.items()),len(team))}。此调整不改变胜负及原始比分。早期新浪逐场表匹配 {len(archive)} 场，跨年错日期只在双方及比分吻合时修正，保留原日期。单场最高按去重逐场得分与累计一致复算，场数不同时另核球队赛程或完整投篮累计，不据此改写出场数。广东 1999-00、青岛 2015-16 两组异常球队投篮由逐人公式通过且与球队总分一致的累计表汇总。

## 出场次数复核
官网逐场日志按比赛日期去重，核对球队赛程、得分和投篮。王守强 2004-05 常规赛 28→31 场，包含两场零分，其中 [1 月 16 日](https://sports.sohu.com/20050116/n223968004.shtml) 出场 2 分 48 秒。周军华 2004-05 季后赛 2→3 场，兰德尔-杰克逊 2005-06 季后赛 2→3 场，卢伟 2006-07 季后赛 7→8 场。原值、逐场来源见补列与归属复核。此为逐场复算，非官网累计表更正公告。

## 个人记录例外
1998-99 季后赛北京奥神官网编号 100003388 共 9 次出场、115 分，但全队仅 5 场。[新浪首场](https://cba.sports.sina.com.cn/look_scores.php?m_id=7405)分列杰文、杰杰，5 场合计分别 91、24 分。仅在审核资料保留官网原编号汇总，禁止按单人入库或用于个人问答，单场最高暂缺。2003-04 季后赛刘刚零出场，最高分不适用。白玉涛、杜江按新浪逐场投篮和得分与官网累计核对，秦鹏两站最高同为 9 分，孙贺男、范依铭有出场且累计零分。

## 仍有分差的球队
- 1998-99 北京奥神多 115 分，来自上述隔离记录。
- 1995-96 济部多 13 分。1 月 31 日和 2 月 14 日分别涉及 6 分、7 分，新浪姓名与官网归属无法同时确认。
- 1999-00 湖北多 14 分。12 月 8 日李爱军同日两队记录，保留分队候选，不合并身份。
- 2009-10 东莞、2011-12 天津各少 1 分。4503、6040 两场官网球队分别为 128、101，逐人合计分别为 129、102。
- 2016-17 上海多 6 分。14770 场官网球队为 143，逐人和[新华社战报](https://news.fznews.com.cn/dsxw/20161222/585b1bf9e1ccf.shtml)均为 137。
- 2022-23 吉林多 20 分。20522 判罚计入球队，个人无对应得分。

已核逐场最高为麦克鲁姆 82 分，见[比赛报道](https://sports.sina.com.cn/cba/2015-01-30/21457502809.shtml)。2008-09 天津按[当轮报道]({press})和[天津报道]({other})补第 34 轮 9 分，保留 S1047，不与江苏同姓球员合并。个人逐场冲突、球队归属差、公式不符分别见球员赛季得分对照、球队得分赛季对照和得分终审差异明细。

{table}
"""
(A/'得分终审.md').write_text(grade_report,encoding='utf8')
def nm(D):return len({m for v in D.values() for m in v})
def describe():
 return f"""# CBA 历史数据验收报告

## 结论

可用于本地查询和按字段复核，暂未达到全量入库标准。未取得可用的项目 MySQL 连接配置，数据库已有数据、主外键、指标编号及增量尚未比对，未写库。字段映射是建议类型，S1047 等来源键必须先映射。批次按北京时间 2026-12-21 采集，最后赛果日 {max(r[3] for r in vs)}。1995-96 至 2026-27 共 32 季，最后一季进行中。联赛正赛不含杯赛、全明星和季前赛。

## 交付规模

|文件|行数|范围|
|---|---:|---|
|CBA球队排名榜.csv|{len(rr)}|{len(set(c for y,c in tn))} 个球队编号，顺位非空 {sum(bool(r['联赛顺位']) for r in rr)} 行|
|CBA球队统计榜.csv|{nt:,}|{nm(TT)} 项|
|CBA球员统计榜.csv|{np:,}|{nm(PP)} 项，{len(pn):,} 个编号|
|合计|{np+nt+len(rr):,}|不含审核资料|

官网累计表和个人日志共 {len(pn)-1} 个球员编号，另有 1 个第三方补列。新浪逐场 {len(players):,} 行，原编号 {len(set(r[4] for r in players))} 个，含占位及异名，不可直接相加。官网日志共 {len(auditlogs):,} 行，含球队。所有赛季球队数和分差见审核资料中的得分终审及覆盖矩阵。按官网每阶段页面返回的全表读取，无 Top 50 限制，未证明历史所有实际出场者均在榜。

## 覆盖口径

以主阶段已识别的赛季、阶段和实体组合为分母，排除总决赛切片。球队得分 {coverage('T','pts')}，球员得分 {coverage('P','pts')}。投篮、两分、三分、罚球命中与出手成组，球队 {coverage('T','fg')}，球员 {coverage('P','fg')}。单场最高球队 {coverage('T','high')}，球员 {coverage('P','high')}。单场最高排除零出场，另有北京奥神一个疑似合并编号已隔离，不计入正式分母。每场比分核验及每季差额见[得分终审](../审核资料/得分终审.md)。

中文名 {sum(bool(n) for n in pn.values())}/{len(pn)}，英文或拼音候选 {sum(bool(translate(n)) for n in pn.values())}/{len(pn)}，其中常用拼写候选 {sum(n in foreign for n in pn.values())}，无统一英文官方核验。球队英文简称或拼音候选 {len(tn)}/{len(tn)}。官网名称可能为后期冠名，按球队 ID 和赛季匹配，历史名称仅供检索。球员中文名、出生信息和赛季归属以来源为准，生日缺失不推断，国籍等新浪字段仅作候选。球员分队表为新浪候选，主表按球员阶段汇总，不得叠加。

## 风险和复现

四场优先比分和四人出场复核见[得分终审](../审核资料/得分终审.md)。球队赛季累计采用官网统计，裁定比分单列在逐队复算表。已通过指该统计值通过相应的来源及逻辑检查。官网累计优先，同源公式不能证明独立核验。新浪同分只说明另一平台逐场合计相符。官网与新浪可能同源。得分公式不符的投篮组隔离，得分需有其他合计佐证。排名榜胜率是比例，统计榜是百分数。赛会制主客为赛程名义，早期季后赛资格按是否有官网阶段统计表示，不代表均参与争冠。场均按有出场分母的数据计算。得分王报道已取得 {sum(bool(r[7]) for r in leaders)} 季，未核资格时不推定获奖人。

关键缺项表有 {gc['待核验']} 项待核验、{gc['未取得']} 项未取得，按字段计，另有 {len(extra_missing)} 类整体缺项。差异明细 {len(delta)} 条，跨站比分冲突 {cc['来源冲突']} 场，球员逐场对照差异 {sum(r[15]=='来源冲突' for r in pa)} 条，各口径有重合。补采数量详见补采及新增核验记录。中文及双语查询通过 {sum(r[4] for r in tests)}/{len(tests)}，只校验预期首值及指定榜单长度，不等于全榜独立核验。

在项目根运行 .cache/nba/v/bin/python historical_cba.py 从 .cache/cba 快照重建。依赖 requests 和 pypinyin。官网为浏览器页面渲染提取，按索引 URL 的赛季参数识别，页面默认下拉标题不作为赛季。缓存键 players、tot1、tot2、standing 分别指球员、球队、对手、排名，后缀 1 和 2 分别为常规赛和季后赛。logP、logT 为个人和球队日志，bio 为主页，g、b、u 为新浪赛程、技术表、个人页。新闻补证在对应审核表中直接列网址。投篮缺失不影响有独立加总依据的得分。未出场球员的官方零值只在累计表保留，不计算其场均。保留原缓存，清空后单靠主脚本无法重新获取官网全部渲染页。
"""
(F/'CBA验收报告.md').write_text(describe(),encoding='utf8')
def signature(f):
 with f.open('rb') as h:return hashlib.file_digest(h,'sha256').hexdigest()
(A/'批次清单.json').write_text(json.dumps({'生成':datetime.now(tz).isoformat(),'正式行数':dict(sizes),'文件SHA256':{str(f.relative_to(root)):signature(f) for d in [A,F] for f in sorted(d.iterdir()) if f.suffix in ['.csv','.md']}},ensure_ascii=False,indent=2),encoding='utf8')
print('complete',nt,np,len(rr),len(seen),cc,flush=True)

# Apply the dated delivery update after regenerating the legacy long tables.
from basketball_delivery import build as build_wide, publish as publish_wide
build_wide('CBA', F)
publish_wide('CBA')
