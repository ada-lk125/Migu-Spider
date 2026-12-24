"""NBA replay from pinned snapshots. Run from project root with .cache/nba/v/bin/python."""
import csv, os, json, re, hashlib, shutil, zipfile, datetime, collections, unicodedata
from pathlib import Path
import duckdb
from bs4 import BeautifulSoup
from name_transliteration import Transliterator, simplify
from sources import ROOT as root
os.chdir(root/'.cache/nba')
A=root/'NBA/审核资料'
F=root/'NBA/当前交付'
for p in (A,F):p.mkdir(parents=True,exist_ok=True)
def read(f):
 return csv.DictReader(open(f,encoding='latin1' if f=='ids' else 'utf-8-sig',newline=''))
def save(f,head,rows):
 with open(f,'w',encoding='utf-8-sig',newline='') as out:
  w=csv.writer(out);w.writerow(head.split());w.writerows(rows)
def season(y):return f'{y-1}-{y%100:02}'
def norm(s):return re.sub('[^a-z]','',unicodedata.normalize('NFKD',s.lower()))
def year(i):
 n=i//100000%100
 return (1901 if n>=46 else 2001)+n
def stage(i):return {2:'常规赛',4:'季后赛',5:'附加赛',6:'杯赛决赛'}.get(i//10000000)
def lines(f):
 return [x for x in read(f+'.csv') if x['lg']!='ABA' and x.get('abbreviation')!='NA']
names='安德森包装工 亚特兰大老鹰 巴尔的摩子弹 巴尔的摩子弹 波士顿凯尔特人 布鲁克林篮网 布法罗勇敢者 首都子弹 夏洛特山猫 夏洛特黄蜂 夏洛特黄蜂 芝加哥公牛 芝加哥包装工 芝加哥牡鹿 芝加哥西风 辛辛那提皇家 克利夫兰骑士 克利夫兰反叛者 达拉斯独行侠 丹佛掘金 丹佛掘金 底特律猎鹰 底特律活塞 韦恩堡活塞 金州勇士 休斯顿火箭 印第安纳步行者 印第安纳波利斯喷气机 印第安纳波利斯奥林匹亚 堪萨斯城国王 堪萨斯城奥马哈国王 洛杉矶快船 洛杉矶湖人 孟菲斯灰熊 迈阿密热火 密尔沃基雄鹿 密尔沃基老鹰 明尼阿波利斯湖人 明尼苏达森林狼 新泽西篮网 新奥尔良黄蜂 新奥尔良爵士 新奥尔良鹈鹕 新奥尔良俄克拉荷马城黄蜂 纽约尼克斯 纽约篮网 俄克拉荷马城雷霆 奥兰多魔术 费城76人 费城勇士 菲尼克斯太阳 匹兹堡铁人 波特兰开拓者 普罗维登斯蒸汽压路机 罗切斯特皇家 萨克拉门托国王 圣安东尼奥马刺 圣迭戈快船 圣迭戈火箭 旧金山勇士 西雅图超音速 希博伊根红皮 圣路易斯轰炸机 圣路易斯老鹰 锡拉丘兹民族 多伦多哈士奇 多伦多猛龙 三城黑鹰 犹他爵士 温哥华灰熊 华盛顿子弹 华盛顿国会 华盛顿奇才 滑铁卢老鹰'.split()
teams={(int(x['season']),x['abbreviation']):x['team'] for x in lines('Team Totals')}
zh=dict(zip(sorted(set(teams.values())),dict.fromkeys(names),strict=True))
codes={(y,n):c for (y,c),n in teams.items()}
def code(y,n):
 n={'LA Clippers':'Los Angeles Clippers','Oklahoma City Hornets':'New Orleans/Oklahoma City Hornets','Ft. Wayne Zollner Pistons':'Fort Wayne Pistons'}.get(n,n)
 return codes.get((y,n),n)
games={}; old={}; diff=[]
for x in read('old.csv'):
 if x['lg_id']!='NBA' or x['_iscopy']=='1':continue
 y=int(x['year_id']);h=x['team_id'];a=x['opp_id'];day=datetime.datetime.strptime(x['date_game'],'%m/%d/%Y').date().isoformat()
 s='季后赛' if int(x['is_playoffs']) else '常规赛'
 key=(day,s,tuple(sorted([h,a])))
 if key in old:key=(*key,x["gameorder"])
 old[key]=[y,s,day,h,a,int(x['pts']),int(x['opp_pts']),x['game_location'],'538','']
for x in read('Games.csv'):
 i=int(x['gameId']);y=year(i);s=stage(i)
 if not s:continue
 h,a=[code(y,x[k+'teamCity']+' '+x[k+'teamName']) for k in ('home','away')]
 day=x['gameDateTimeEst'][:10];v,w=int(float(x['homeScore'])),int(float(x['awayScore']))
 if i==25100315:day='1952-03-08'
 if i==25100320:day='1952-03-09'
 key=(day,s,tuple(sorted([h,a])))
 if i in (28200917,27800805,26900415):
  key=next(k for k,r in old.items() if r[2]==day and {r[3]:r[5],r[4]:r[6]}=={h:v,a:w})
 o=old.pop(key,None)
 src='Moore';loc='H'
 if o:
  loc=o[7];u,t=o[5:7] if o[3]==h else o[6:4:-1]
  if (u,t)!=(v,w):diff.append([i,day,h,a,v,w,u,t]);v,w=u,t;src='538待复算'
  else:src+='+538'
 if i==21700732:
  assert a=='PHO' and w==103
  diff.append([i,day,h,a,v,w,v,102]);w=102;src='NBA技术统计+分节+BRef队季'
 games[i]=[y,s,day,h,a,v,w,loc,src,x['gameLabel']]
for i,(y,s,day,h,a,v,w,loc,src,label) in games.items():
 if y>2015 or src!='Moore':continue
 hits=[k for k,o in old.items() if o[0]==y and {o[3]:o[5],o[4]:o[6]}=={h:v,a:w}]
 if len(hits)==1:
  o=old.pop(hits[0]);games[i][1]=o[1];games[i][8]='Moore+538日期或阶段差异'
for i,o in enumerate(old.values(),1):
 if o[0]<=2015:games[-i]=o
print('teams',len(teams),'games',len(games),'missing codes',collections.Counter((y,c) for y,s,d,h,a,*_ in games.values() for c in (h,a) if (y,c) not in teams).most_common(30),'diff',len(diff),'old',len(old),flush=True)
save('g.csv','id y s day h a hp ap loc src label',([i,*o] for i,o in games.items()))
save(A/'来源差异.csv','比赛 日期 主 客 原主 原客 对照主 对照客',diff)
assert duckdb.sql("select distinct teamid::bigint,teamtricode from 'PlayByPlay.parquet' where gameid=29600070 and personid=36").fetchall()==[(1610612743,'DEN')]
save(A/'编号与逐场修订.csv','范围 来源键 采用键 依据',[['1991至1996赛季结束年','N78412','N919','Loy Vaught 同名且常规赛及季后赛出场与得分对照，分段无重叠'],['1993及1994赛季结束年官网','N200603','N101258','Corey Williams 同队同名、两季出场得分与投篮一致'],['29600070球员36','CLE','DEN','逐回合显示DEN，3次投篮命中含1次三分，共7分，补齐DEN分节及赛季差额。其他不明字段置空']])
def materialize_stats(name, sql):
 # Only unpack the pinned source while rebuilding a missing parquet.
 import tempfile
 with tempfile.TemporaryDirectory(dir='.') as tmp, zipfile.ZipFile('all.zip') as archive:
  source=archive.extract(name,tmp)
  duckdb.sql(sql.replace(name,source))

if not Path("p.parquet").exists():materialize_stats('PlayerStatistics.csv',"""copy (select gameid,personid,concat_ws(' ',firstname,lastname) nm,home,playerteamid,playerteamcity,playerteamname,numminutes,comment,startingposition,points::int pts, fieldgoalsmade::int fg,fieldgoalsattempted::int fga,threepointersmade::int th,threepointersattempted::int tha,freethrowsmade::int ft,freethrowsattempted::int fta, reboundstotal::int trb,reboundsOffensive::int orb,reboundsdefensive::int drb,assists::int ast,steals::int stl,blocks::int blk, turnovers::int tov,foulspersonal::int pf,plusminuspoints::int pm from read_csv('PlayerStatistics.csv',sample_size=-1) where gameid//10000000 in (2,4,5,6)) to 'p.parquet'""")
d=duckdb.connect('work.db')
d.execute("set threads=5;set memory_limit='3GB'")
def run(sql):d.execute(sql)
def rows(sql):return d.execute(sql).fetchall()
def dump(name,sql,path=A):
 run(f"""copy ({sql}) to '{path/name}' (format csv,header true)""")
run("""create or replace table g as select * from 'g.csv';
create or replace table t as select id,y,s,day,h tm,a opp,hp pts,ap lost,1 hm,loc,src,label from g union all select id,y,s,day,a,h,ap,hp,0,loc,src,label from g;
create or replace table b as select season y,abbreviation tm,g,fg,fga,x3p th,x3pa tha,ft,fta,trb,orb,drb,ast,stl,blk,tov,pf,pts from read_csv('Team Totals.csv',nullstr='NA') where abbreviation is not null and lg!='ABA';
create or replace table tt as select y,s,tm,count(*) g,sum(pts>lost) w,sum(pts<lost) l,sum(pts) pts,sum(lost) lost,sum(hm=1 and pts>lost) hw,sum(hm=1) hg,sum(loc='N') neutral from t group by all;
""")
print('team mismatch',rows("select y,count(*),sum(tt.g-b.g),sum(tt.pts-b.pts) from b left join tt using(y,tm) where s='常规赛' and (tt.g!=b.g or tt.pts!=b.pts) group by y order by 1"))
metrics='pts fg fga th tha ft fta trb orb drb ast stl blk tov pf'.split()
run("""create or replace table p as select t.y,t.s,t.id,t.tm,t.day,t.hm,t.label,r.* exclude(gameid,home),try_cast(numminutes as double) mins,
(case when y<1980 then th=0 else th between 0 and fg and tha between th and fga end and r.pts=2*fg+th+ft and fg>=0 and ft>=0) ok
from 'p.parquet' r join t on t.id=r.gameid and t.hm=r.home
where (comment is null and numminutes is not null) or try_cast(numminutes as double)>0 or r.pts>0 or fga+fta+trb+ast+pf>0;
update p set personid=919 where personid=78412 and nm='Loy Vaught' and y between 1991 and 1996;
update p set tm='DEN',hm=0,playerteamid=1610612743,playerteamcity='Denver',playerteamname='Nuggets',mins=null,numminutes=null,pts=7,fg=3,th=1,fga=9,tha=3,trb=null,orb=null,drb=null,ast=null,stl=null,blk=null,pf=null,tov=null,pm=null where id=29600070 and personid=36;
create or replace table pc as select id,tm,sum(pts) pp,bool_and(ok) ok,count(*) n from p group by all;
create or replace table tc as select t.*,pc.pp,pc.n,pc.ok,pts-pp gap from t left join pc using(id,tm);
create or replace table br as select season y,team tm,player_id bid,player nm,pos,g,gs,mp,fg,fga,x3p th,x3pa tha,ft,fta,trb,orb,drb,ast,stl,blk,tov,pf,pts from read_csv('Player Totals.csv',nullstr='NA') where lg!='ABA';
""")
print('gap',rows("select s,count(*),count(pp),sum(gap!=0),sum(not ok) from tc group by s"))
print('dup',rows('select id,personid,count(*) from p group by all having count(*)>1 limit 10'))

print('bad',rows("select y,count(*) from p where not ok group by 1 order by 1 limit 8"))
roster={int(i['personId']):i for i in read('Players.csv')}
byname=collections.defaultdict(set)
for pid,n in rows('select distinct personid,nm from p'):byname[norm(n)].add(pid)
for pid,r in roster.items():byname[norm(r['firstName']+r['lastName'])].add(pid)
birth={x['player_id']:x['birth_date'] for x in read('Player Career Info.csv')}
mapped={x['BBRefID']:int(x['NBAID']) for x in read('ids') if x['NBAID'].isdigit() and x['BBRefID']}
for bid,n in rows('select distinct bid,nm from br'):
 cand=byname[norm(n)]
 m=[p for p in cand if roster.get(p,{}).get('birthDate')==birth.get(bid) and birth.get(bid) not in (None,'NA','')]
 if len(m)==1:mapped[bid]=m[0]
for pid in set(mapped.values()):
 matches=[k for k,v in mapped.items() if v==pid]
 if len(matches)>1:
  for k in matches:del mapped[k]
# One-to-one match on season box totals with name or birth evidence.
pairs=collections.defaultdict(set)
for bid,n,pid,pn in rows('''with z as (select y,personid,mode(nm) pn,sum(pts) pts,sum(fg) fg,sum(ft) ft,count(*) g from p where s='常规赛' group by all)
select distinct bid,nm,personid,pn from z join br using(y,pts,fg,ft,g) where pts>0'''):
 if bid in mapped or pid in mapped.values():continue
 short=lambda s:re.sub('(jr|sr|iii|ii)$','',norm(s))
 if short(n)==short(pn) or birth.get(bid)==roster.get(pid,{}).get('birthDate') and birth.get(bid) not in ('NA','',None):pairs[bid].add(pid)
for bid,c in pairs.items():
 if len(c)==1 and sum(c==v for v in pairs.values())==1:mapped[bid]=next(iter(c))
save('keys.csv','bid personid',mapped.items())
run("""create or replace table keys as select * from 'keys.csv';
create or replace table people as select distinct coalesce('N'||personid,'B'||bid) uid,nm,bid,personid from br left join keys using(bid) union all select 'N'||personid,mode(nm),null,personid from p anti join keys using(personid) group by personid;
""")
print('people',rows('select count(*),count(distinct uid),count(personid) from people'),flush=True)
known=dict(x.split('=') for x in """LeBronJames=勒布朗·詹姆斯 StephenCurry=斯蒂芬·库里 KobeBryant=科比·布莱恩特 MichaelJordan=迈克尔·乔丹 YaoMing=姚明 MingYao=姚明 GiannisAntetokounmpo=扬尼斯·阿德托昆博 NikolaJokic=尼古拉·约基奇 LukaDoncic=卢卡·东契奇 KevinDurant=凯文·杜兰特 JamesHarden=詹姆斯·哈登 ShaquilleONeal=沙奎尔·奥尼尔 SteveNash=史蒂夫·纳什 TimDuncan=蒂姆·邓肯 JaysonTatum=杰森·塔图姆 AnthonyDavis=安东尼·戴维斯 WiltChamberlain=威尔特·张伯伦 KareemAbdulJabbar=卡里姆·阿卜杜尔-贾巴尔 MagicJohnson=魔术师约翰逊 KyrieIrving=凯里·欧文 AllenIverson=阿伦·艾弗森 DwyaneWade=德怀恩·韦德 LarryBird=拉里·伯德 BillRussell=比尔·拉塞尔 RussellWestbrook=拉塞尔·威斯布鲁克 DirkNowitzki=德克·诺维茨基 ChrisPaul=克里斯·保罗 TracyMcGrady=特雷西·麦克格雷迪 JoelEmbiid=乔尔·恩比德 ShaiGilgeousAlexander=谢伊·吉尔杰斯-亚历山大 VictorWembanyama=维克托·文班亚马 YiJianlian=易建联 JianlianYi=易建联 WangZhizhi=王治郅 ZhizhiWang=王治郅 ZhouQi=周琦 QiZhou=周琦 JeremyLin=林书豪""".lower().split())
alias={'姚明':'大姚','库里':'库里|史蒂芬·库里','阿德托昆博':'字母哥','詹姆斯':'詹姆斯|勒布朗','布莱恩特':'科比','乔丹':'乔丹','麦克格雷迪':'麦迪','张伯伦':'大帅'}
class Local:
 def fetch(self,k,u):return root/'.cache'/k
if not Path('namemap.csv').exists():
 ppl=rows('select uid,mode(nm),bid,personid from people group by all')
 tr=Transliterator([i[1] for i in ppl],Local(),simplify())
 def trans(uid,n,b,p):
  z=known.get(norm(n));link='常用名候选'
  if not z:z,link=tr.label(n,roster.get(p,{}).get('country',''))
  z=z or ''
  return uid,n,z,alias.get(z.split('·')[-1],'') if norm(n) in known else '',b,p,birth.get(b) or roster.get(p,{}).get('birthDate'),link
 save('namemap.csv','uid en zh aliases bid personid birth evidence',(trans(*r) for r in ppl))
if not Path('stand.csv').exists():
 data=[]
 for path in sorted(Path('wiki').glob('*.html')):
  y=int(path.stem)
  doc=BeautifulSoup(path.read_bytes(),'html.parser',from_encoding='utf-8')
  for table in doc.select('table'):
   if table.find('table'):continue
   rr=[[c.get_text(' ',strip=True) for c in r.select('th,td')] for r in table.select('tr')]
   heading=' '.join(sum(rr[:2],[]))
   m=re.search(r'(Eastern|Western|Central|Atlantic|Pacific|Midwest|Southwest|Southeast|Northwest) (Division|Conference)',heading)
   if not m or 'GB' not in heading:continue
   rank=0
   for r in rr:
    if len(r)<4:continue
    i=int(r[0].isdigit())
    hit=[c for (yy,c),name in teams.items() if yy==y and norm(name) in norm(r[i])]
    if len(hit)==1 and r[i+1].isdigit() and r[i+2].isdigit():
     rank+=1;data.append([y,hit[0],m[0],int(r[0]) if i else rank,r[i+1],r[i+2]])
 save('stand.csv','y tm region r w l',data)
def table(f):return BeautifulSoup(Path(f).read_bytes(),'html.parser',from_encoding='utf-8')
leaders=[]
for row in table('leaders.html').select('table.wikitable')[1].select('tr')[1:]:
 cells=[re.sub(r'\[.*?\]|[*^†,]','',c.text.strip()) for c in row.select('td,th')]
 if len(cells)>=8 and 1947<=int(cells[0][:4])<=1978:cells.insert(-4,'—')
 if len(cells)>=8:leaders.append([int(cells[0][:4])+1,cells[1].split('(')[0].strip(),*cells[-7:-1]])
save('leaders.csv','y player GP FG TH FT PTS PPG',leaders)
run("""create or replace table pop as select * from read_csv('namemap.csv',all_varchar=true) where uid!='N78412';
create or replace table details as select *,case when s='季后赛' and (label='NBA Finals' or (y,s,tm,opp) in (select y,s,tm,opp from t where s='季后赛' qualify day=max(day) over(partition by y))) then true else false end finals from t;
create or replace table pg as select p.*,finals from p join details using(id,tm);
create or replace view plays as select * from pg union all select * replace ('总决赛' as s) from pg where finals;
create or replace table playoff as select year(date) y,lower(regexp_replace(strip_accents(player),'[^A-Za-z]','','g')) namekey,count(*) g,sum(pts) pts,sum(fg) fg,sum(fga) fga,sum("3P") th,sum("3PA") tha,sum(ft) ft,sum(fta) fta,sum(trb) trb,sum(orb) orb,sum(drb) drb,sum(ast) ast,sum(stl) stl,sum(blk) blk,sum(tov) tov,sum(pf) pf from read_csv('po/*.csv',sample_size=-1) group by all;
""")
print('wiki',len(leaders),rows("select count(*) from 'stand.csv'"))
sm=','.join(f'sum({m})::int {m}' for m in metrics)
run(f"""create or replace table ps as select y,s,'N'||personid uid,string_agg(distinct tm,'|' order by tm) teams,count(*) g,{sm},max(pts) high,sum(pm) pm,round(sum(mins),2) mp,count(mins) mc,countif(startingposition is not null) gs,
countif((pts>=10)::int+(ast>=10)::int+(trb>=10)::int+(stl>=10)::int+(blk>=10)::int>=2) dd,
countif((pts>=10)::int+(ast>=10)::int+(trb>=10)::int+(stl>=10)::int+(blk>=10)::int>=3) td,bool_and(ok) allok
from plays group by y,s,personid;
create or replace table parts as select y,s,'N'||personid uid,tm,count(*) g,{sm} from plays group by y,s,personid,tm;
create or replace table bs as select br.*,coalesce('N'||personid,'B'||br.bid) uid from br left join keys using(bid) qualify row_number() over(partition by y,br.bid order by ends_with(tm,'TM') desc,g desc)=1;
create or replace table box as select t.*,r.q1points+r.q2points+r.q3points+r.q4points+coalesce(r.otallpoints,0) periods, r.q1points,r.q2points,r.q3points,r.q4points,r.otallpoints,r.teamscore,r.fieldGoalsMade fg,r.fieldGoalsAttempted fga,r.threePointersMade th,r.threePointersAttempted tha,r.freeThrowsMade ft,r.freeThrowsAttempted fta,r.reboundsTotal trb,r.reboundsoffensive orb,r.reboundsdefensive drb,r.assists ast,r.steals stl,r.blocks blk,r.turnovers tov,r.foulsPersonal pf,r.pointsfastbreak fast,r.pointsinthepaint paint,r.pointssecondchance secondpts,r.pointsfromturnovers offturn
from tc t left join read_csv('TeamStatistics.csv',sample_size=-1) r on t.id=r.gameid and hm=r.home qualify row_number() over(partition by t.id,t.tm order by r.teamscore desc)=1;
create or replace table tx as select y,s,tm,count(*) g,sum(pts) pts,sum(lost) lost,sum(pts>lost) w,sum(pts<lost) l,max(pts) high,bool_and(coalesce(pts=pp and ok,false)) clean,bool_and(coalesce(pts=periods,false)) periodsok,
{sm.split(',',1)[1]},sum(fast) fast,sum(paint) paint,sum(secondpts) secondpts,sum(offturn) offturn
from (select * from box union all select box.* replace('总决赛' as s) from box join details using(id,tm) where details.finals) group by all;
create or replace table tg as select y,s,tm,count(*) g,{sm} from plays group by all;
""")
print('box',rows("select count(*),count(distinct (id,tm)),countif(pts=periods) from box"))
print('p checks',rows("""select count(*),sum(p.pts=b.pts),sum(p.g=b.g),sum(p.uid is null) from bs b left join ps p on p.s='常规赛' and p.uid=b.uid and p.y=b.y where b.y<2027"""))
print('b keys',rows("select y,uid,count(*) from bs group by all having count(*)>1 limit 5"))
print('po checks',rows("select count(*),sum(po.pts=p.pts) from ps p join pop using(uid) join playoff po on po.y=p.y and lower(regexp_replace(strip_accents(en),'[^A-Za-z]','','g'))=po.namekey where s='季后赛'"))
if not Path('periods.parquet').exists():
 run("""copy (select gameid,period,arg_max(try_cast(scoreHome as int),coalesce(ordernumber,actionnumber)) hp,arg_max(try_cast(scoreAway as int),coalesce(ordernumber,actionnumber)) ap,count(*) events from 'PlayByPlay.parquet' group by all) to 'periods.parquet'""")
print('pbp',rows("select count(distinct gameid),sum(events) from 'periods.parquet' join g on gameid=id"))
run("""create or replace table ends as select gameid id,period,hp-lag(hp,1,0) over w hq,ap-lag(ap,1,0) over w aq,hp,ap,events from 'periods.parquet' window w as (partition by gameid order by period);
create or replace table periods as select ends.*,g.y,g.s,g.day,ends.hp=g.hp and ends.ap=g.ap matched from ends join g using(id) qualify period=max(period) over(partition by id);
create or replace table pcheck as select uid,y,s,bool_and(coalesce(ok and pts=pp,false)) checked from (select distinct 'N'||personid uid,id,tm,s,y from plays) q join (select id,tm,ok,pts,pp from box) using(id,tm) group by all;
create or replace table bscheck as select y,tm,sum(pts) pts,sum(fg) fg,sum(ft) ft,sum(th) th from br where not ends_with(tm,'TM') group by all;
""")
dump('逐场赛果.csv',"""select g.*,ph.pp home_players,pa.pp away_players,ph.periods home_periods,pa.periods away_periods,ph.gap home_gap,pa.gap away_gap,ph.ok home_shots,pa.ok away_shots,p.matched pbp_final,p.events final_period_events from g join box ph on g.id=ph.id and ph.hm=1 join box pa on g.id=pa.id and pa.hm=0 left join periods p on p.id=g.id order by g.day,g.id""")
dump('逐场得分及投篮复核.csv',"""select * from box order by day,id,hm desc""")
dump('逐节复算.csv','select e.* from ends e join g using(id) order by id,period')
dump('全量球员分队复算.csv','select * from parts order by y,s,uid,tm')
dump('技术统计异常.csv','select * from pg where not ok or fg>fga and fga>0 or ft>fta and fta>0 or comment is not null')
dump('球员赛季对照.csv',"""select coalesce(p.y,b.y) y,coalesce(p.uid,b.uid) uid,p.g games,b.g bref_games,p.pts points,b.pts bref_points,p.fg fg,b.fg bref_fg,p.th three_made,b.th bref_three,p.ft ft,b.ft bref_ft from (select * from ps where s='常规赛') p full join bs b using(y,uid) order by y,uid""")
dump('全部球员名单.csv','select * from pop order by uid')
dump('球队得分赛季对照.csv',"""select tx.y,tx.tm,tx.g,b.g bg,tx.pts,b.pts bpts,tg.pts players,bscheck.pts bref_players,tx.pts-tg.pts gap,tx.clean,tx.periodsok from tx left join tg using(y,s,tm) left join b using(y,tm) left join bscheck using(y,tm) where tx.s='常规赛' order by y,tm""")
print('finals',rows('select count(*),sum(matched) from periods'))
print('names',rows("select count(*) from pop"))
# OUTPUT
if not Path('shots.parquet').exists():
 run("""copy (with sc as (select gameid,personid,case when actiontype='3pt' or shotvalue=3 then 3 when actiontype='2pt' or shotvalue=2 then 2 else 1 end v,shotresult='Made' or (actiontype='Free Throw' and not contains(upper(description),'MISS')) made from 'PlayByPlay.parquet' where actiontype in ('3pt','2pt','Made Shot','Missed Shot','Free Throw','freethrow'))
 select gameid id,personid,sum(if(made,v,0)) pts,countif(v>=2 and made) fg,countif(v=3 and made) th,countif(v=1 and made) ft,countif(v>=2) fga,countif(v=3) tha,countif(v=1) fta from sc group by all) to 'shots.parquet'""")
run("""create or replace table shoot as select a.id,a.personid,a.y,a.s,a.tm,a.nm,a.pts,b.pts pbp_pts,a.fg,b.fg pbp_fg,a.th,b.th pbp_th,a.ft,b.ft pbp_ft,a.fga,b.fga pbp_fga,a.tha,b.tha pbp_tha,a.fta,b.fta pbp_fta,coalesce(a.pts=b.pts and a.fg=b.fg and a.th=b.th and a.ft=b.ft,false) agree from pg a join 'shots.parquet' b using(id,personid)""")
print('shots',rows("select count(*),sum(agree),sum(pts=pbp_pts) from shoot"))
print(rows("select count(*) from ps"))
def records(sql):
 res=d.execute(sql);cols=[c[0] for c in res.description]
 return [dict(zip(cols,r)) for r in res.fetchall()]
def index(sql,keys):
 return {tuple(r[k] for k in keys.split()):r for r in records(sql)}
def key(x):return (x['y'],x['s'],x['tm'])
names={x['uid']:x for x in read('namemap.csv')}
wp=index("select season y,abbreviation tm,w,l,playoffs from read_csv('Team Summaries.csv',nullstr='NA') where lg!='ABA'",'y tm')
bc=index('select * from b','y tm')
op=index("select season y,abbreviation tm,opp_pts lost from read_csv('Opponent Totals.csv',nullstr='NA') where lg!='ABA'",'y tm')
st=collections.defaultdict(dict)
for x in records("select * from 'stand.csv'"):
 k=x['y'],x['tm']
 if k in wp and all(wp[k][m]==x[m] for m in ('w','l')):st[k][x['region'].split()[-1]]=x
rr=index("select * from tt where s='常规赛'",'y tm')
tx=index("select * from tx",'y s tm')
tg=index('select * from tg','y s tm')
bs=index("select * from bs where y<2027",'y uid')
pr=index("select ps.*,checked from ps join pcheck using(y,s,uid)",'y s uid')
po=index("select * from playoff",'y namekey')
qok=index("""select y,s,'N'||personid uid,count(*) attempts,sum(agree) agree,sum(pbp_pts) pts,sum(pbp_fg) fg,sum(pbp_ft) ft,sum(pbp_th) th,sum(pbp_fga) fga,sum(pbp_fta) fta,sum(pbp_tha) tha from shoot group by all""",'y s uid')
prov=index('''select a.y,a.s,'N'||a.personid uid,count(*) g,countif(b.agree and b.pbp_fga=a.fga and b.pbp_fta=a.fta) agree from pg a left join shoot b using(id,personid) group by all''','y s uid')
official={}
fields='GP FGM FGA FG3M FG3A FTM FTA REB OREB DREB AST STL BLK TOV PF PTS MIN'.split()
for f in sorted(Path('stats').glob('*.json')):
 obj=json.loads(f.read_bytes());param=obj['parameters'];tab=obj['resultSet']
 y=int(param['Season'][:4])+1
 assert param['Season']==season(y) and param['PerMode']=='Totals'
 s='常规赛' if param['SeasonType']=='Regular Season' else '季后赛'
 for row in tab['rowSet']:
  z=dict(zip(tab['headers'],row))
  uid='N'+str(z['PLAYER_ID'])
  if uid=='N200603' and z['PLAYER']=='Corey Williams' and y in (1993,1994):uid='N101258'
  official[y,s,uid]={**dict(zip('g fg fga th tha ft fta trb orb drb ast stl blk tov pf pts mp'.split(),[z.get(m) for m in fields])),'name':z['PLAYER'],'tm':z['TEAM']}
save(A/'NBA官网球员对照.csv','y s uid name tm g fg fga th tha ft fta trb orb drb ast stl blk tov pf pts mp',([*k,*[v[i] for i in 'name tm g fg fga th tha ft fta trb orb drb ast stl blk tov pf pts mp'.split()]] for k,v in sorted(official.items())))
print('official',len(official))
run("""create or replace table compare as select p.y,p.s,'N'||p.personid uid,p.id,p.tm,p.pts,p.fg,p.th,p.ft,p.fga,p.tha,p.fta,p.finals,
coalesce(b.agree,false) or (b.id is null and p.pts=0 and p.fga=0 and p.fta=0 and e.matched) pointok,
b.pbp_fga=p.fga and b.pbp_fta=p.fta and b.pbp_tha=p.tha or (b.id is null and p.fga=0 and p.fta=0 and e.matched) attemptsok
from pg p left join shoot b using(id,personid) left join periods e using(id);
""")
event=index("""select y,s,uid,bool_and(coalesce(pointok,false)) scoring,bool_and(coalesce(attemptsok,false)) att from (select * from compare union all select * replace ('总决赛' as s) from compare where finals) group by all""",'y s uid')
save(A/'官网差异.csv','赛季 阶段 编号 原名 官网得分 逐场得分 参考得分 官网出场 逐场出场',([season(y),s,u,o['name'],o['pts'],p.get('pts'),b.get('pts'),o['g'],p.get('g')] for (y,s,u),o in sorted(official.items()) for p in [pr.get((y,s,u),{})] for b in [bs.get((y,u),{}) if s=='常规赛' else {}] if p.get('pts')!=o['pts'] or p.get('g')!=o['g'] or b and b.get('pts')!=o['pts']))

if not Path('spe.parquet').exists():
 materialize_stats('PlayerStatisticsExtended.csv',"""copy (select gameid id,personid,points pts,pointsInPaint paint,pointsFastBreak fast,pointsOffTurnovers offturn,pointsSecondChance secondpts,doubleDouble dd,tripleDouble td from read_csv('PlayerStatisticsExtended.csv',sample_size=50000) where gameid//10000000 in (2,4,5,6)) to 'spe.parquet'""")
run("""create or replace table specials as select p.y,p.s,p.id,p.tm,p.personid,p.finals,a.* exclude(id,personid) from pg p join 'spe.parquet' a using(id,personid) where p.pts=a.pts;
create or replace view extras as select * from specials union all select * replace ('总决赛' as s) from specials where finals;""")
special=index("""select y,s,'N'||personid uid,count(dd) n,sum(dd) dd,sum(td) td from extras group by all""",'y s uid')
smetrics=['fast','paint','offturn','secondpts']
cross=index("select e.y,e.s,e.tm,count(*) n,"+','.join(f"countif(e.{k}=b.{k} and b.{k}<=b.pts and b.{k}>=0) {k}" for k in smetrics)+" from (select y,s,id,tm,sum(pts) pts,sum(fast) fast,sum(paint) paint,sum(offturn) offturn,sum(secondpts) secondpts from extras group by all) e join box b using(id,tm,pts) group by all",'y s tm')
triples=index("""select y,uid,trp_dbl td from bs join (select season y,player_id bid,team tm,trp_dbl from read_csv('Player Totals.csv',nullstr='NA') where lg!='ABA') using(y,bid,tm)""",'y uid')
dump('得分方式逐场对照.csv',"""select b.id,b.tm,b.y,b.s,b.pts,e.pts individuals,b.fast,e.fast individual_fast,b.paint,e.paint individual_paint,b.offturn,e.offturn individual_offturn,b.secondpts,e.secondpts individual_secondpts from box b left join (select id,tm,sum(pts) pts,sum(fast) fast,sum(paint) paint,sum(offturn) offturn,sum(secondpts) secondpts from specials group by all) e using(id,tm) order by b.y,b.id""")

# Secondary season and individual checks; keep team stints separate until all are matched.
historic=index("""select year+1 y,tmID tm,o_pts pts,d_pts lost,o_fgm fg,o_fga fga,o_ftm ft,o_fta fta,o_3pm th,o_3pa tha,o_oreb orb,o_dreb drb,o_reb trb,o_asts ast,o_pf pf,o_stl stl,o_to tov,o_blk blk,games g,won w,"lost" l,name from read_csv('retry/basketball_teams.csv',sample_size=-1) where lgID='NBA'""",'y tm')
split=collections.defaultdict(list)
for a in records("select br.*,coalesce('N'||personid,'B'||br.bid) uid from br left join keys using(bid) where not ends_with(tm,'TM')"):split[a['y'],a['tm']].append(a)
scols='g mp fga fg tha th fta ft orb drb trb ast stl blk tov pf pts'.split()
crew=collections.defaultdict(list);trace=[];csum={};results={};checkrows=[]
for f in sorted(Path('retry').glob('*.html')):
 a,c=f.stem.split('-');y=int(a.lstrip('R'));teamname=teams.get((y,c),'')
 doc=table(f)
 if not teamname or norm(teamname) not in norm(doc.title.text):continue
 if a.startswith('R'):
  gamesets=collections.defaultdict(list)
  for line in doc.select('table tr')[1:]:
   cells=[z.get_text(' ',strip=True) for z in line.select('td')]
   if len(cells)<3:continue
   vals=re.findall(r'\b(\d+)\b',cells[1])
   if len(vals)!=2:continue
   x,b=map(int,vals)
   if cells[2] not in ('W','L'):continue
   score=tuple(sorted((x,b),reverse=cells[2]=='W'))
   try:day=datetime.datetime.strptime(cells[0],'%B %d, %Y').date().isoformat()
   except ValueError:continue
   gamesets[day].append(score)
  results[y,c]=gamesets
  continue
 byid={}
 for t,s in zip(doc.select('table')[::2],['常规赛','季后赛']):
  if 'FGM' not in t.get_text():continue
  total=collections.Counter()
  for tr in t.select('tr')[1:]:
   cols=[z.get_text(' ',strip=True) for z in tr.select('td')]
   link=tr.select_one('a[href*="/p-"]')
   if len(cols)!=19 or not link:continue
   bid=link['href'].split('/p-')[-1]
   v=dict(zip(scols,[int(z.replace(',','') or 0) for z in cols[2:]]))
   if not v['g'] or v['pts']!=2*v['fg']+v['th']+v['ft']:continue
   total.update(v)
   pool=split[y,c];n=norm(cols[0])
   cand=[z for z in pool if norm(z['nm'])==n]
   if len(cand)!=1:cand=[z for z in pool if z['bid']==bid and norm(z['nm'].split()[-1])==norm(cols[0].split()[-1])]
   if s=='常规赛' and len(cand)!=1:
    cand=[z for z in pool if all(z[m]==v[m] for m in ('g','fg','ft','pts','pf')) and (v['pts']>0 or z['fga']==v['fga'] and v['g']>=3)]
   uid=byid.get(bid) or (cand[0]['uid'] if len(cand)==1 else '')
   if uid:
    byid[bid]=uid;crew[y,s,uid].append((c,v))
   trace.append([y,s,c,bid,cols[0],uid,*v.values()])
  if total:csum[y,s,c]=total
save(A/'StatsCrew逐队复核.csv','y s tm 外部键 原名 uid '+' '.join(scols),trace)
for k,group in __import__('itertools').groupby(rows('select y,s,tm,day::varchar,pts,lost from t order by y,s,tm,day'),key=lambda z:z[:3]):
 y,s,c=k
 if (y,c) not in results:continue
 group=list(group)
 hits=sum((x,b) in results[y,c].get('1950-03-24' if day=='1950-03-25' and c in ('FTW','ROC') and s=='季后赛' else day,[]) for _,_,_,day,x,b in group)
 checkrows.append([y,s,c,len(group),hits])
save(A/'补查逐场比分.csv','结束年 阶段 球队 场次 日期比分相符',checkrows)
rverified={(y,s,c) for y,s,c,g,h in checkrows if g==h}
print('retry',len(trace),len(crew),len(rverified),len(checkrows))
starters=index("""with g as (select id,tm,count(startingposition)=5 good from pg group by all)
select y,s,'N'||personid uid,bool_and(good) good from plays join g using(id,tm) group by all""",'y s uid')
rverified.update({(y,'总决赛',c) for y,s,c in list(rverified) if s=='季后赛' and (y,'总决赛',c) in tx})
sameproviders=set(rows("select y,s,tm from box where y<2016 group by all having bool_and(src='Moore+538')"))
balanced_finals=set(rows("""select y,tm from box where id in (select id from details where finals)
 group by all having bool_and(src='Moore+538' and pp is not null and pts=pp and ok)"""))

plrank={}
for x in leaders:
 y,n,g,fg,th,ft,pts,ppg=x
 hits=[b for (yy,uid),b in bs.items() if yy==y and b['pts']==int(pts) and b['fg']==int(fg) and b['ft']==int(ft) and b['g']==int(g)]
 if len(hits)==1:plrank[y]=hits[0]['uid']
save(A/'NBA历史得分王.csv','赛季 球员 出场 投篮命中 三分命中 罚球命中 得分 场均 编号 核验状态',([season(y),*v,plrank.get(y),'已通过' if y in plrank else '待核验'] for y,*v in leaders))
print('leaders',len(plrank),set(range(1947,2027))-plrank.keys())
champ={y:h if hp>ap else a for y,h,a,hp,ap in rows("select y,h,a,hp,ap from g where s='季后赛' qualify day=max(day) over(partition by y)")}
def title(y,c):return zh[teams[y,c]]
standings=[];fail=[];passed=[];matrix=collections.Counter()
def valid(y,m):
 return y>=dict(th=1980,tha=1980,orb=1974,drb=1974,trb=1951,blk=1974,stl=1974,tov=1978).get(m,1947)
def check(kind,y,s,u,m,a,b,src,ok,other=''):
 if not valid(y,m):return
 good=ok and a is not None and a>=0
 status='已通过' if good else ('未取得' if a is None else '来源冲突' if b is not None and a!=b else '待核验')
 matrix[kind,y,s,m,status]+=1
 if good:
  passed.append([kind,y,s,u,m,a,src,other])
  return a
 fail.append([kind,season(y),s,u,m,a,b,status,src])
def derived(kind,y,s,u,v,other):
 for m,n,a in [('tw','fg','th'),('twa','fga','tha')]:
  if n in v and (a in v or y<1980) and v[n]>=v.get(a,0):v[m]=v[n]-v.get(a,0)
 for m,a in [('fg','fga'),('tw','twa'),('th','tha'),('ft','fta')]:
  if m in v and a in v and 0<=v[m]<=v[a] and v[a]:v[m+'pct']=round(100*v[m]/v[a],4)
 if 'fg' in v and v.get('fga') and ('th' in v or y<1980):v['efg']=round(100*(v['fg']+.5*v.get('th',0))/v['fga'],4)
 if all(k in v for k in ['pts','fga','fta']) and v['fga']+.44*v['fta']>0:v['ts']=round(50*v['pts']/(v['fga']+.44*v['fta']),4)
 if v.get('g'):
  for m in metrics+['tw','twa','lost','mp']:
   if m in v:v[m+'pg']=round(v[m]/v['g'],4)
 for m in v:
  if m not in metrics+['g','high','lost','gs','mp','fast','paint','secondpts','offturn','w','l','dd','td']:
   passed.append([kind,y,s,u,m,v[m],'已核总量复算',other])
def ranges(y):return '截至2026-12-17美东' if y==2027 else '赛季'
for k,r in sorted(rr.items()):
 y,c=k;ref=wp[k];team=teams[k];reg=st[k].get('Conference',{});div=st[k].get('Division',{})
 exact=all(r[m]==ref[m] for m in ('w','l')) and r['g']==bc[k]['g']
 clean=tx[y,'常规赛',c]['clean']
 if not exact and not (y==2027 and clean):
  fail.append(['球队',season(y),'常规赛',c,'战绩',str([r['w'],r['l']]),str([ref['w'],ref['l']]),'来源冲突','赛果/BRef']);continue
 scored=r['pts'] if r['pts']==bc[k]['pts'] or clean else None
 lost=r['lost'] if r['lost']==op[k]['lost'] or y==2027 and clean else None
 standings.append(['NBA',season(y),'常规赛',c,team,zh[team],reg.get('region'),reg.get('r'),div.get('region'),div.get('r'),r['g'],r['w'],r['l'],round(r['w']/r['g'],5),scored,lost,scored-lost if scored and lost else None,r['hw'] if not r['neutral'] else None,r['hg']-r['hw'] if not r['neutral'] else None,r['w']-r['hw'] if not r['neutral'] else None,r['l']-r['hg']+r['hw'] if not r['neutral'] else None,ref['playoffs'] if y<2027 else None,'冠军' if champ.get(y)==c else '',ranges(y),'已通过','逐场+BRef' if exact else '逐场+技术表'])

print('rank',len(standings))
cleared=set((y,s) for y,s,c in tx)-set((y,s) for (y,s,c),r in tx.items() if not r['clean'])
for k,r in tx.items():
 y,s,u=k;reg=s=='常规赛' and y<2027
 ref=bc[y,u].copy() if reg else tg.get(k,{}).copy()
 if reg:ref.update(op[y,u]);ref.update(wp[y,u])
 v={}
 for m in ['g','w','l','lost',*metrics,'high','fast','paint','secondpts','offturn']:
  a=r[m];b=ref.get(m);ok=a==b and a is not None
  if m in ('g','w','l','lost','high') and not reg:ok=r['clean'] and r['periodsok']
  if m=='high':ok=r['clean'] and (r['periodsok'] or r['pts']==ref.get('pts'))
  if m in smetrics:
   b=cross.get(k,{}).get(m);ok=b==r['g'] and a and a>0;b=a if ok else None
  if m=='pts' and not reg:ok=ok and r['clean']
  if not reg and m in ('g','w','l','lost','high') and (y,s) in cleared:ok=True
  if m=='pts' and reg and not ok and r['clean'] and r['periodsok'] and tg[k]['pts']==a:
   ok=True

  if m in ('fg','ft','th') and r['pts']!=2*(r['fg'] or 0)+(r['th'] or 0)+(r['ft'] or 0):ok=False
  if m in ('fg','fga','th','tha','ft','fta','trb','orb','drb','ast','stl','blk','pf','tov') and not reg:ok=ok and r['clean'] and y>=1985
  evidence=''
  alt=historic.get((y,u),{}) if reg else {}
  if not ok and m in ('g','w','l','lost','pts','high') and k in rverified:
   ok=True;evidence='逐场+StatsCrew日期比分'
  if not ok and m in ('g','w','l','lost','pts','high') and r['periodsok'] and m not in ('lost','w','l','g'):
   ok=True;evidence='逐场+各节复算'
  if not ok and m=='pts' and csum.get(k,{}).get('pts')==a:
   ok=True;evidence='逐场+StatsCrew球员投篮合计'
  if not ok and reg and alt.get('name')==teams[y,u] and alt.get('g')==r['g'] and m in ['pts','lost',*metrics] and alt.get(m)==b and b is not None and b>0 and (a is None or a==0 or m in ('pts','lost') and k not in rverified and not r['clean'] and not r['periodsok']):
   a=b;ok=True;evidence='BRef+历史数据库赛季表，逐场差异另列'
  if not ok and m in metrics[1:] and m!='tov' and k in csum and csum[k]['pts']==r['pts'] and csum[k].get(m)==a and a and a>0 and y>=1952:
   ok=True;evidence='StatsCrew分队合计+球队逐场'
  if not ok and m=='pts' and k in sameproviders:
   ok=True;evidence='Moore+538逐场比分'
  if ok and m=='ft' and 'fg' in v and ('th' in v or y<1980) and 'pts' in v and v['pts']!=2*v['fg']+v.get('th',0)+a:ok=False
  if check('球队',y,s,u,m,a,b,evidence or ('球队逐场+球员扩展统计按场复算' if m in smetrics else ('逐场+BRef' if a==b else '分节及个人逐场复算') if reg else '球队逐场+个人复算'),ok)!=None:v[m]=a
 derived('球队',y,s,u,v,'')
zerog=index("select y,s,'N'||personid uid,count(*) n from plays where mins=0 and pts+fga+fta+ast+trb+stl+blk+pf+tov=0 group by all",'y s uid')
dump('零分钟无统计候选.csv','select * from pg where mins=0 and pts+fga+fta+ast+trb+stl+blk+pf+tov=0')
for k in set(pr)|{k for k in crew if k[1]=='季后赛' and k[2] in names and (k[0],k[1],crew[k][0][0]) in tx}|{k for k in official if k[2] in names}|{(y,'常规赛',uid) for y,uid in bs}:
 y,s,u=k;r=pr.get(k,{});reg=s=='常规赛' and y<2027
 ref=bs.get((y,u),{}) if reg else po.get((y,norm(names[u]['en'])),{}) if s=='季后赛' and 1984<=y<=2024 else {}
 group=crew.get(k,[]);ctm='|'.join(sorted(c for c,val in group))
 cv={i:sum(val[i] for c,val in group) for i in scols} if group and len(set(c for c,val in group))==len(group) else {}
 v={};other=r.get('teams') or ref.get('tm') or official.get(k,{}).get('tm')
 for m in ['g',*metrics,'high','gs','mp','dd','td']:
  a=r.get(m);b=ref.get(m);ok=b is not None and a==b;src='逐场+BRef' if reg else '逐场+Navin' if ref else '逐场，缺独立对照'
  if a is None and b is not None:
   a=b;src='BRef单源' if reg else 'Navin单源'
  if not reg and not ref and s in ('季后赛','总决赛') and y>=1954 and y<1984 and r.get('checked') and m=='pts' and all(tx[y,s,c]['clean'] for c in other.split('|')):
   ok=True;src='逐场个人+全队全部场次与538赛果对平'

  if m in ('dd','td','high','gs','mp'):ok=False
  if m=='high' and r and r['checked'] and ((r['g']==ref.get('g') and r['pts']==ref.get('pts')) or not ref and not reg and y>=1998):ok=True;src='逐场得分核对后取最大'
  if not reg and not ok and r and r['checked'] and y>=1998:
   q=qok.get(k,{})
   if m in ('pts','fg','ft','th','fga','fta','tha') and q.get(m)==a and event[k]['scoring'] and q.get('attempts')==q.get('agree') and (q.get('pts'),q.get('ft'),q.get('fg'),q.get('th'))==(r['pts'],r['ft'],r['fg'],r['th']):
    ok=True;src='技术表+逐回合复算'
   if m=='g' and prov.get(k,{}).get('g')==a and prov[k]['agree']==a:
    ok=True;src='逐场+事件出场核对'
   if s=='总决赛' and m in ('pts','fg','ft','th','fga','fta','tha','g'):
    z=pr.get((y,'季后赛',u),{});otherref=po.get((y,norm(names[u]['en'])),{})
    if z.get(m)!=None and z[m]==otherref.get(m) and z.get('g')==otherref.get('g'):ok=True;src='逐场+季后赛合计对照'
  if reg and ref and r.get('g')!=ref.get('g') and (a==0 or y<=1954):ok=False
  if not reg and r and r['checked'] and y>=1998 and m in ('pts','fg','th','ft','fga','tha','fta','g') and event[k]['scoring'] and (m in ('pts','fg','th','ft') or event[k]['att']):
   ok=True;src='逐场技术表+逐场事件核对'
  if s=='总决赛' and r and r['checked'] and 1984<=y<1998 and m in ('pts','fg','ft','th','fga','fta','tha','g'):
   z=pr.get((y,'季后赛',u),{});po_ref=po.get((y,norm(names[u]['en'])),{})
   if z.get(m)!=None and z[m]==po_ref.get(m) and z.get('g')==po_ref.get('g'):ok=True;src='逐场+季后赛合计对照'
  o=official.get(k,{})
  if a is None and o.get(m)!=None:a=o[m];src='NBA官网单源'
  if o.get(m)!=None and m!='mp':
   if o[m]==r.get(m) and (r.get('g')==o['g'] or m=='pts' and r.get('checked')):
    a=o[m];ok=True;src='NBA官网+逐场'
   elif o[m]==b and ref.get('g')==o['g']:
    a=b;ok=True;src='NBA官网+'+('BRef' if reg else 'Navin')
   elif o[m]!=a:
    ok=False;b=o[m];src+='，与官网不符'
  if m=='g' and o and r and r['g']>o['g'] and r['pts']==o['pts'] and r['g']-o['g']<=zerog.get(k,{}).get('n',0):
   a=o['g'];ok=True;src='NBA官网+逐场零分钟差额复核'
  if k==(1997,'常规赛','N36') and m in ('trb','orb','drb','ast','stl','blk','tov','pf','mp'):ok=False
  if s=='附加赛' and y==2020 and r.get('checked') and r['g']==1 and m in ('pts','fg','th','ft','fga','tha','fta','g') and tx[y,s,other]['periodsok'] and all(tg[y,s,other][i]==tx[y,s,other][i] for i in ('pts','fg','th','ft','fga','tha','fta')):
   ok=True;src='单场个人投篮公式、球队技术表及分节对平'
  if m=='high' and not ('pts' in v and r.get('pts')==v['pts']):ok=False
  if m=='pts' and reg and plrank.get(y)==u and not ok:
   a=b;ok=True;src='得分王表+BRef'
  if m in ('fg','ft','th') and not r.get('allok') and not ref and not o:ok=False
  if m=='mp' and r and a and b and abs(a-b)<0.51 and r['g']==ref['g'] and r['mc']==r['g']:a=b;ok=True
  if m=='mp' and o.get(m)!=None and r and r['mc']==r['g'] and r['g']==o['g'] and abs(r['mp']-o[m])<=0.51:
   a=o[m];ok=True;src='NBA官网+逐场分钟取整核对'
  if m=='gs' and r and b!=None and a==b and r['g']==ref['g'] and y>=1982:ok=True
  if m in ('dd','td') and r and y>=1998 and r.get('g')==v.get('g') and r.get('checked') and special.get(k,{}).get('n')==r['g'] and special[k][m]==a:
   ok=True;src='逐场五项复算+扩展统计'
  if m=='td' and r and reg and y>=1980 and triples.get((y,u),{}).get('td')==a and r.get('g')==ref.get('g') and a is not None:
   ok=True;src='逐场五项复算+BRef三双'
  if not ok and m=='mp' and reg and b and b>0 and o.get('mp')==b and o.get('g')==ref['g'] and o.get('pts')==ref['pts']:
   a=b;ok=True;src='NBA官网+BRef分钟'
  if not ok and m=='gs' and r and starters[k]['good'] and v.get('g')==r['g'] and (not reg or ref.get('gs') in (None,a)):
   ok=True;src='逐场首发五人+出场数复核'
  if not ok and m=='high' and r and r.get('pts')==v.get('pts') and r.get('g')==v.get('g') and r['allok'] and r['pts']>=a and (r['checked'] or o.get('pts')==r['pts'] and o.get('g')==r['g']):
   ok=True;src='已核出场与得分+逐场命中公式取最大'
  if not ok and m in ('dd','td') and y>=1985 and r and r['checked'] and all(v.get(i)==r[i] for i in ('g','pts','ast','blk','stl','trb')) and (m!='td' or not reg or triples.get((y,u),{}).get('td') in (None,a)):
   ok=True;src='五项合计逐项核对+逐场复算'
  if not ok and cv and m in scols and (m!='mp' or cv[m]>0):
   x=cv[m]
   if reg and ref.get(m)==x and ref['g']==cv['g'] and ref['pts']==cv['pts'] and (not o or o.get(m) in (None,x)):
    ok=True;a=x;src='StatsCrew分队+BRef';other=ctm
   elif s=='季后赛' and (o and o.get(m)==x and o['g']==cv['g'] and o['pts']==cv['pts'] or not o and r and r.get(m)==x and r['g']==cv['g'] and r['pts']==cv['pts'] and (x>0 or y>=1985)):
    a=x;ok=True;src='StatsCrew分队+'+('NBA官网' if o else '逐场');other=ctm
   elif s=='季后赛' and m in ('pts','fg','ft','g') and y<=1957 and len(group)==1 and csum[y,s,ctm]['pts']==tx[y,s,ctm]['pts'] and (y,s,ctm) in rverified and not o and (not r or r['g']<cv['g'] or r['pts']==cv['pts']):
    ok=True;a=x;src='StatsCrew个人投篮公式+全队赛果逐场复核';other=ctm
   elif a is None:a=x;src='StatsCrew单源'
  if not ok and m=='pts' and s=='总决赛' and r.get('checked') and r.get('allok') and other and all((y,c) in balanced_finals for c in other.split('|')):
   ok=True;a=r['pts'];src='总决赛逐场个人投篮公式+双方技术表分别核对Moore与538比分'
  if check('球员',y,s,u,m,a,b,src,ok,other)!=None:v[m]=a
 derived('球员',y,s,u,v,other)
newpoints={(season(y),u,m):a for kind,y,s,u,m,a,*_ in passed if kind=='球队' and s=='常规赛' and m in ('pts','lost')}
for row in standings:
 pts,lost=[newpoints.get((row[1],row[3],m),row[i]) for i,m in enumerate(('pts','lost'),14)]
 if row[14:16]!=[pts,lost]:
  row[14:17]=[pts,lost,pts-lost if pts and lost else None];row[-1]+='，得失分见球队统计榜'
save(F/'NBA球队排名榜.csv','联赛代码 赛季 赛事阶段 球队编号 球队原文名 球队中文名 分区 分区顺位 赛区 赛区顺位 比赛场次 胜场 负场 胜率 总得分 总失分 净胜分 主胜 主负 客胜 客负 季后赛资格 赛季结果 实际覆盖范围 数据核验状态 数据来源',standings)
print('status',len(passed),len(fail))
save('passed.csv','kind y s uid metric val src tm',sorted(passed))
save(A/'待复核及未取得.csv','类别 赛季 阶段 实体 指标 候选值 对照值 状态 方法',sorted(fail))
save(A/'覆盖矩阵.csv','类别 赛季 阶段 指标 状态 数量',([k,season(y),s,m,t,n] for (k,y,s,m,t),n in sorted(matrix.items())))
labels=dict(zip('g w l pts lost fg fga tw twa th tha ft fta ast stl blk orb drb trb tov pf gs mp high dd td fast paint secondpts offturn efg ts fgpct twpct thpct ftpct'.split(),'出场 胜场 负场 得分 失分 投篮命中 投篮出手 两分命中 两分出手 三分命中 三分出手 罚球命中 罚球出手 助攻 抢断 盖帽 进攻篮板 防守篮板 总篮板 失误 犯规 首发 出场时间 单场最高得分 两双 三双 快攻得分 内线得分 二次进攻得分 利用失误得分 有效命中率 真实命中率 投篮命中率 两分命中率 三分命中率 罚球命中率'.split(),strict=True))
unit=lambda m:'%' if m.endswith('pct') or m in ('efg','ts') else '场' if m in ('g','w','l','gs') else '分钟' if m.startswith('mp') else '分' if m in ('pts','lost','ptspg','lostpg','high','fast','paint','secondpts','offturn') else '次'
for m in metrics+['tw','twa','lost','mp']:labels[m+'pg']='场均'+labels[m]
save(A/'指标映射.csv','代码 中文 单位 数据库编号',([m,l,unit(m),'待数据库比对'] for m,l in labels.items()))
save('team.csv','y uid en zh',([y,c,n,zh[n]] for (y,c),n in teams.items()))
run(f"""create or replace table done as select * from read_csv('passed.csv',types={{'uid':'VARCHAR','tm':'VARCHAR'}});
create or replace table outs as select kind,y,s,uid,tm,metric,val,src,中文 metricname,单位 units,cast(y-1 as varchar)||'-'||right(cast(y as varchar),2) season,case when y=2027 then '截至2026-12-17美东' else '赛季' end scope from done join read_csv('{A}/指标映射.csv') on metric=代码;
""")
assert rows("select count(*),count(distinct (kind,y,s,uid,metric)) from outs")[0]==(len(passed),len(passed))
# Ranking is published only on a complete checked scope.
run(f"""create or replace table okr as select y,s,metric,kind from outs where kind='球队' group by all having count(*)=(select count(*) from tx where tx.y=outs.y and tx.s=outs.s);
insert into okr select o.y,o.s,o.metric,o.kind from outs o join (select y,s,sum(pts) total from t group by all) t using(y,s) where o.kind='球员' and o.metric='pts' group by all having sum(o.val)=max(total) and min(o.y)>=1997 and count(*)=(select count(*) from ps where ps.y=o.y and ps.s=o.s);
insert into okr select y,s,'pts','球员' from (select y,s,uid,pts from read_csv('{A}/NBA官网球员对照.csv') where y=2026 and s='常规赛') a join outs o using(y,s,uid) where kind='球员' and metric='pts' and a.pts=o.val group by all having count(*)=582 and sum(val)=284395 and count(*)=(select count(*) from outs where kind='球员' and metric='pts' and y=2026 and s='常规赛') and not exists(select 1 from okr where kind='球员' and metric='pts' and y=2026 and s='常规赛');
create or replace table scored as select outs.*,case when k.metric is not null and outs.metric in ('pts','ptspg','th','fg','ft') then rank() over(partition by kind,y,s,outs.metric order by val desc) end rnk from outs left join okr k using(y,s,metric,kind);""")
for kind in ('球队','球员'):
 player=kind=='球员'
 mapping='pop n using(uid)' if player else "'team.csv' n using(y,uid)"
 ext="o.tm 归属球队编号,n.aliases 球员别名,n.birth 球员出生日期,case when n.evidence='常用名候选' then '常用名候选' else '音译候选' end 名称映射状态," if player else ''
 dump('NBA'+kind+'统计榜.csv',f"""select 'NBA' 联赛代码,season 赛季,s 赛事阶段,uid {kind}编号,n.en {kind}原文名,n.zh {kind}中文名,{ext}metric 统计指标代码,metricname 统计指标,regexp_replace(val::varchar,'[.]0$','') 统计值,units 单位,rnk 名次,'已通过' 数据核验状态,src 数据来源,scope 实际覆盖范围 from scored o join {mapping} where kind='{kind}' order by y,s,uid,metric""",F)
print(rows("select kind,count(*),count(distinct metric),count(distinct uid) from done group by kind"))
print(rows("select s,kind,count(*),sum(val=0) from done where metric='pts' group by all"))
# AUDIT
run("""create or replace table wide as pivot done on metric using max(val) group by kind,y,s,uid;
create or replace table totals as
with a as (select y,s,count(*) games,sum(hp+ap) pts,min(day) first_day,max(day) last_day from g group by all),
b as (select y,s,sum(val)::bigint pts,count(*) players,countif(rnk is not null) ranked from scored where kind='球员' and metric='pts' group by all),
c as (select y,s,sum(val)::bigint pts,count(*) teams from done where kind='球队' and metric='pts' group by all)
select a.*,b.players,b.pts individual,a.pts-coalesce(b.pts,0) gap,b.ranked,c.teams,c.pts team_pts,a.pts-coalesce(c.pts,0) team_gap from a left join b using(y,s) left join c using(y,s);
""")
assert rows('select count(*) from wide where (pts!=2*fg+coalesce(th,0)+ft and (y<1980 or th is not null)) or fg>fga or th>tha or ft>fta or th>fg or high>pts')[0][0]==0
assert not rows('select * from totals where y>=1994 and gap!=0')
assert not rows('select id from g where hp=ap or hp<=0 or ap<=0')
assert not rows('select id,personid from pg group by all having count(*)>1')
assert not rows("select gameid from 'LeagueSchedule26_27.csv' where gameDateTimeEst<'2026-12-18' and gameid//10000000=2 and gameid not in (select id from g)")
dump('NBA得分终审赛季对照.csv','select y 结束年,s 阶段,games 比赛场次,first_day 首场,last_day 末场,pts 赛果总分,players 已核球员条数,individual 已核个人得分,gap 个人差额,ranked 已排名人数,teams 已核球队条数,team_pts 已核球队得分,team_gap 球队差额 from totals order by y,s')
dump('查询索引.csv',"""select w.*,coalesce(p.zh,t.zh) zh,coalesce(p.en,t.en) en from wide w left join pop p using(uid) left join 'team.csv' t using(y,uid) order by y,s,uid""")
dump('球员生涯得分已核小计.csv',"""select uid,en,zh,s,count(*) seasons,count(pts) checked_seasons,sum(pts) checked_points,max(high) checked_high from wide join pop using(uid) where kind='球员' group by all order by s,checked_points desc""")
dump('NBA得分终审名次.csv',"""select season,s,uid,en,zh,val,rnk,src from scored join pop using(uid) where kind='球员' and metric='pts' order by y,s,val desc""")
for file,sql in [('球员逐场技术统计','select * from pg'),('投篮事件对照','select * from shoot'),('逐场待查明细','select * from compare where not coalesce(pointok and attemptsok,false)')]:
 run(f"copy ({sql}) to '{A}/{file}.parquet' (format parquet,compression zstd)")
parts=[]
for i,k in enumerate(('球队排名','球队统计','球员统计')):
 f='NBA'+k+'榜.csv';uid=k[:2]+'编号';tm='归属球队编号' if i==2 else uid
 col='统计指标代码' if i else "'standings'"
 source=f"read_csv('{F}/{f}',all_varchar=true,parallel=false)"
 n,bad=rows(f"select count(*),countif(数据核验状态 is distinct from '已通过' or {uid} is null "+("or 统计值 is null " if i else "")+f") from {source}")[0]
 assert bad==0 and n==(len(standings) if not i else rows(f"select count(*) from done where kind='{k[:2]}'")[0][0])
 parts.append(f"select '{f}' 正式表,row_number() over()+1 CSV行号,赛季,赛事阶段,{uid} 外部实体编号,{tm} 球队,{col} 指标,数据来源,'待数据库比对' 状态 from {source}")
dump('增量入库清单.csv',' union all '.join(parts))
assert rows(f"select count(*) from '{A}/增量入库清单.csv'")[0][0]==len(standings)+len(passed)
print('audit done')
# SNAPSHOTS
S=A/'来源快照'
S.mkdir(exist_ok=True)
sources={'all.zip':'https://www.kaggle.com/datasets/eoinamoore/historical-nba-data-and-player-box-scores','bref.zip':'https://www.kaggle.com/datasets/sumitrodatta/nba-aba-baa-stats','po.zip':'https://www.kaggle.com/datasets/navinlo/nba-playoff-box-scores-1984-2024','old.csv':'https://raw.githubusercontent.com/fivethirtyeight/data/master/nba-elo/nbaallelo.csv','ids':'https://raw.githubusercontent.com/djblechn-su/nba-player-team-ids/master/NBA_Player_IDs.csv','leaders.html':'https://en.wikipedia.org/wiki/List_of_NBA_annual_scoring_leaders','namemap.csv':'项目音译与常用名候选','stand.csv':'分区排名解析缓存','keys.csv':'球员跨来源编号','PlayByPlay.parquet':'all.zip 内逐回合原表，含非目标比赛，按逐场赛果正编号筛选'}
for path in Path('stats').glob('*[0-9].json'):
 if path.stem.isdigit():continue
 z=json.loads(path.read_bytes())['parameters']
 sources[str(path)]='https://stats.nba.com/stats/leagueleaders?LeagueID=00&PerMode=Totals&Scope=S&Season='+z['Season']+'&SeasonType='+z['SeasonType'].replace(' ','%20')+'&StatCategory=PTS'
sources['retry/history.zip']='https://www.kaggle.com/datasets/open-source-sports/mens-professional-basketball'
for path in Path('retry').glob('*.html'):
 yr,team=path.stem.split('-')
 sources[str(path)]='https://www.statscrew.com/basketball/'+('results' if yr.startswith('R') else 'stats')+'/t-'+team+'/y-'+str(int(yr.lstrip('R'))-1)
for path in Path('wiki').glob('*.html'):
 y=int(path.stem)
 sources[str(path)]=f'https://en.wikipedia.org/wiki/{y-1}%E2%80%93{y%100:02}_'+('BAA' if y<1950 else 'NBA')+'_season'
def digest(p):
 with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
for f in sources:
 target=S/f;target.parent.mkdir(exist_ok=True)
 if not target.exists() or not target.samefile(f) and digest(target)!=digest(f):
  shutil.copyfile(f,target)
save(A/'来源与快照.csv','相对文件 来源或查询参数 采集日期 SHA256',([f,u,'2026-12-18',digest(S/f)] for f,u in sorted(sources.items())))
dump('未取得项目清单.csv',f"select * from read_csv('{A}/待复核及未取得.csv',all_varchar=true) where 状态='未取得'")
dump('赛季清单.csv',"select * from totals order by y,s")
dump('得分候选与逐场对照.csv',f"""with o as (select * from '{A}/NBA官网球员对照.csv'),k as (select y,s,uid from ps union select distinct y,s,uid from '{A}/StatsCrew逐队复核.csv' where uid is not null and s='季后赛' union select y,'常规赛',uid from bs where y<2027 union select y,s,uid from o)
select k.*,n.en,n.zh,p.pts game_sum,b.pts bref,o.pts nba,w.pts accepted,p.g games,b.g bref_games,o.g nba_games,w.g checked_games from k left join ps p using(y,s,uid) left join bs b on b.y=k.y and b.uid=k.uid and k.s='常规赛' and k.y<2027 left join o on o.y=k.y and o.s=k.s and o.uid=k.uid left join wide w on w.kind='球员' and w.y=k.y and w.s=k.s and w.uid=k.uid left join pop n on n.uid=k.uid order by k.y,k.s,k.uid""")
for kind in ('球员','球队'):
 print(rows(f"select count(*) from done where kind='{kind}'"))
from basketball_sources import add_urls
add_urls(root,'NBA')
from query import nba_answer

questions = [
    ('NBA 2015-16赛季库里常规赛三分命中多少个？', 402),
    ('NBA 2015-16赛季勇士赢了几场？', 73),
    ('NBA 2005-06科比场均得分', 35.4),
    ('NBA 姚明常规赛生涯得分', 9247),
    ('NBA 2008-09赛季姚明总篮板', 761),
    ('NBA 乔丹几次得分王', 10),
    ('NBA 2019-20湖人季后赛胜场', 16),
    ('NBA 2019-20总冠军', '洛杉矶湖人'),
    ('NBA 2026-27赛季得分王', None),
    ('NBA 2015-16 Stephen Curry 季后赛三分命中', 80),
    ('NBA 2023-24常规赛总得分前十', 10),
    ('NBA 2008-09 姚明季后赛篮板', 98),
]
with (A/'中文问句实测.csv').open('w', encoding='utf-8-sig', newline='') as stream:
    writer = csv.writer(stream)
    writer.writerow(('问句', '返回', '断言'))
    for question, expected in questions:
        answer = nba_answer(question, F)
        rows = answer['记录']
        value = rows[0] if rows else None
        if isinstance(value, dict):
            value = next(reversed(value.values()))
        if '前十' in question:
            value = len(rows)
        writer.writerow((question, json.dumps(answer, ensure_ascii=False), '通过' if value == expected else '失败'))
assert len([r for r in read(A/'中文问句实测.csv') if r['断言']=='通过'])==12
manifest=A/'批次清单.json'
files=[p for p in (A.parent).rglob('*') if p.is_file() and p!=manifest and p.name!='.DS_Store']
manifest.write_text(json.dumps({'日期':'2026-12-18','美东截止':'2026-12-17','数据库':'未连接，未写入','SHA256':{str(p.relative_to(A.parent)):digest(p) for p in sorted(files)}},ensure_ascii=False,indent=2))

# Apply the dated delivery update after regenerating the legacy long tables.
from basketball_delivery import build as build_wide, publish as publish_wide
build_wide('NBA', F)
publish_wide('NBA')
