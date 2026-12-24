"""Build, validate, and publish Chinese World Cup history CSVs."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import shutil
from os import link
from tempfile import TemporaryDirectory
import argparse
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from delivery_layout import publication_lock, replace_delivery_views, verify_files
from metrics import competition_ranks
from sources import digest, write_compact_csv
from 世界杯.core import *
from 世界杯.labels import Names
from 世界杯.technical import *

DELIVERY = ROOT / '当前交付'
FILES = ('世界杯球队积分与名次.csv','世界杯球队统计榜.csv','世界杯球员统计榜.csv','世界杯验收报告.md')
BOARD_HEAD = ('赛事编号','届次','统计指标','统计指标代码','名次','统计值','单位','球队中文名','球队原文名','球队编号',
              '球员中文名','球员原文名','球员编号')
STAND_HEAD = ('赛事编号','届次','表类型','阶段','小组','球队中文名','球队原文名','球队编号','组内名次','最终名次',
    '场次','胜','平','负','进球','失球','净胜球','积分','晋级','赛事结果','止步阶段','核验状态')
FIFA_SCORERS = 'https://www.fifa.com/en/articles/fontaine-mbappe-ronaldo-and-more-every-world-cup-top-scorer'
FIFA_AWARDS = 'https://inside.fifa.com/en/tournaments/mens/worldcup/2018russia/news/will-world-cup-stars-shine-at-the-best'
OLYMPIC_BOOT = 'https://www.olympics.com/ioc/news/fifa-world-cup-golden-boot-winners-top-goal-scorers'

def enrich_group_evidence(rows):
    official = {(int(r['year']),r['group'],r['id']):r for r in csv_read('fifa-2014-2018-group-tables.csv')}
    archive={(int(r['year']),r['id']):r for r in csv_read('fifa-history-groups.csv')}
    mapping={'组内名次':'rank','场次':'played','胜':'wins','平':'draws','负':'losses',
             '进球':'gf','失球':'ga','净胜球':'diff','积分':'pts'}
    verified=[]
    for r in rows:
        if r['表类型']!='小组积分':
            continue
        x=official.get((r['届次'],r['小组'],r['球队编号'].split(':')[-1]))
        if not x:
            x=archive.get((r['届次'],r['球队编号'].split(':')[-1]))
        if x:
            assert all(int(x[v])==r[k] for k,v in mapping.items()), (r,x)
            r['数据来源']=x['url']+' | '+r['数据来源']
            r['名次依据']='FIFA 技术报告最终小组表逐项对照；逐场复算'
            verified.append({'届次':r['届次'],'小组':r['小组'],'球队编号':r['球队编号'],'组内名次':r['组内名次'],
                             '状态':'所有数值及名次一致','证据':x['url']})
    assert len(verified)==64+len(archive)
    return verified

def official_final_rankings(rows):
    source={(2014,r['id']):r for r in csv_read('fifa-2014-tsg-placements.csv')}
    source.update({(int(r['year']),r['id']):r for r in csv_read('fifa-history-placements.csv')})
    published_1998={
        'Morocco':(18,41),'South Africa':(24,42),'Cameroon':(25,43),'Tunisia':(26,44),
        'Iran':(20,47),'Saudi Arabia':(28,49),'South Korea':(30,51),'Japan':(31,52),
        'Jamaica':(22,55),'United States':(32,57),'Colombia':(21,59),'Spain':(17,61),
        'Belgium':(19,62),'Austria':(23,63),'Scotland':(27,66),'Bulgaria':(29,1),
    }
    if (RAW/'fifa98-tsg-1.pdf').exists() and (RAW/'fifa98-tsg-2.pdf').exists():
        base='https://www.ussoccerhistory.org/wp-content/uploads/2025/01/'
        for team,(rank,page) in published_1998.items():
            doc='cdss2jypfpayjhdbkpom-compressed.pdf' if page!=1 else 'zauhenrg5nnnhxeurhlh-compressed.pdf'
            source[1998,TEAMBK[team]]={'rank':rank,'url':base+doc+f'#page={page}'}
    for row in rows:
        if row['表类型']!='赛事最终名次': continue
        rec=source.get((row['届次'],row['球队编号'].split(':')[-1]))
        if not rec: continue
        assert not row.get('最终名次') or row['最终名次']==int(rec['rank'])
        row.update({'最终名次':int(rec['rank']),'核验状态':'已通过','名次依据':'FIFA 技术报告团队档案或最终名次表',
                    '数据来源':rec['url']+' | '+row['数据来源']})

def historical_official_metrics(matches, metrics, differences):
    source_totals=defaultdict(list)
    for r in csv_read('fifa-history-assists.csv'):
        source_totals[int(r['year'])].append(r)
    table_2014=csv_read('fifa-2014-tsg-assists.csv')
    if table_2014:
        source_totals[2014]=table_2014
    published={}
    for y,tab in source_totals.items():
        official_ids={r['id'] for r in tab}
        historical=metrics[y,'p_goal']
        for r in tab:
            pid=r['id']
            assert int(r['goals'])==historical[pid], (y,r)
            if int(r['assists']):
                metrics[y,'p_assist'][pid]=int(r['assists'])
        absent=set(historical)-official_ids
        if absent:
            assert y==2002 and len(absent)==1 and full_name(PLAYERS[next(iter(absent))])=='Teboho Mokoena'
            pid=next(iter(absent))
            differences.append({'届次':y,'比赛编号':'M-2002-06','实体编号':pid,'字段':'球员进球归属',
                '来源':'FIFA 技术报告射手汇总（第 130–131 页）','来源值':'未列个人进球',
                '采用值':1,'结论':'同一 FIFA 报告的逐场记载确认莫科埃纳进球',
                '说明':'赛后曾按斯特鲁韦乌龙记载，已查 FIFA 单场记载和德国足协档案，采用莫科埃纳',
                '证据':'https://www.ussoccerhistory.org/wp-content/uploads/2025/01/bw96axitsmtrojpaeugz-compressed.pdf#page=114 | '
                        'https://datencenter.dfb.de/en/data-center/fifa-world-cup/2002-in-japan-south-korea/group-b/paraguay-south-africa-137363'})
        published[y,'p_goal']=official_ids & set(historical)
        published[y,'p_assist']={p for p in metrics[y,'p_assist']}
    evidence=[]
    for y,filename in ((2014,'fifa-2014-tsg-possession.csv'),(2010,'fifa-history-possession.csv')):
        data=csv_read(filename)
        if not data: continue
        table={score_key(r['球队甲'],r['球队乙']):r for r in matches if r['届次']==y}
        values=defaultdict(list)
        since=len(evidence)
        for r in data:
            a,b=r['home'],r['away']
            if b=='Korea': b='South Korea'
            m=table[score_key(a,b)]
            a_side='甲' if a==m['球队甲'] else '乙'
            b_side='乙' if a_side=='甲' else '甲'
            expected=f"{m['完赛'+a_side]}-{m['完赛'+b_side]}"
            ps=f"{m['点球'+a_side]}-{m['点球'+b_side]}"
            if r['ref_score'] not in (expected,ps):
                differences.append({'届次':y,'比赛编号':m['比赛编号'],'字段':'技术报告附比分',
                    '来源':'FIFA 技术报告','来源值':r['ref_score'],'采用值':expected,'结论':'以 FIFA 赛果档案核对',
                    '说明':'球队与当届唯一对阵匹配；逐场控球率单列','证据':r['url']})
            assert int(r['home_poss'])+int(r['away_poss'])==100
            for side,n in [('home',a),('away',b)]:
                t=TEAMBK[n]
                val=int(r[f'{side}_poss']);values[t].append(val)
                evidence.append({'届次':y,'比赛编号':m['比赛编号'],'球队编号':t,'统计值':val,
                                  '原始精度':'整数百分比','来源':r['url']})
        assert len({r['比赛编号'] for r in evidence[since:]})==64 and len(values)==32
        assert all(len(s)==sum(t in (r['球队甲编号'],r['球队乙编号']) for r in matches if r['届次']==y)
                   for t,s in values.items())
        metrics[y,'t_poss'].update({t:(Decimal(sum(s))/len(s)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                                      for t,s in values.items()})
        published[y,'t_poss']=set(values)
    return evidence,published

def basic_metrics(matches, goal_events, differences, metrics):
    for (y,t),row in team_totals(matches).items():
        metrics[y,'t_goal'][t]=row['进球']
    for m in matches:
        y=m['届次']
        for e in goal_events[m['比赛编号']]:
            if e['own_goal']=='0':
                assert (y,e['player_id']) in SQUADS
                assert SQUADS[y,e['player_id']]['team_id']==e['player_team_id']
                metrics[y,'p_goal'][e['player_id']]+=1
    official=[r for r in csv_read('fifa-2018-tsg-extract.csv') if r['code']=='p_goal']
    for r in official:
        prev=metrics[2018,'p_goal'].get(r['id'],0)
        val=int(r['value'])
        if prev!=val:
            differences.append({'届次':2018,'字段':'球员进球','实体编号':r['id'],'来源':'逐球记录','来源值':prev,
                '采用值':val,'结论':'采用 FIFA 技术报告','说明':r['ref'],'证据':r['url']})
            if val: metrics[2018,'p_goal'][r['id']]=val
            else: metrics[2018,'p_goal'].pop(r['id'],None)
    for y in YEARS:
        own=sum(g['own_goal']=='1' for m in matches if m['届次']==y for g in goal_events[m['比赛编号']])
        assert sum(metrics[y,'t_goal'].values())==sum(metrics[y,'p_goal'].values())+own, y
    return {r['id'] for r in official}

def check_event_lines(inventory, events, book, differences):
    """Second aggregation from persistent event identity, with duplicate checks."""
    identities=[(r['统计指标代码'],r['事件编号']) for r in events]
    assert len(identities)==len(set(identities))
    reverse=Counter((r['届次'],r['统计指标代码'],r['球员编号'] or r['球队编号']) for r in events)
    assert all(book[(y,k)][i]==v for (y,k,i),v in reverse.items())
    b_count=Counter(r['届次'] for r in inventory if r['状态']=='比赛已对照')
    for y in YEARS:
        for t in ('t_int','t_clear','t_save'):
            assert set(book[y,t]) <= {team for yr,team in QUALIFIED if yr==y}
    evidence=[{'届次':y,'统计指标代码':k,'实体编号':p,'记录值':total,'复算值':reverse[y,k,p],
                 '核验范围':'StatsBomb 公开事件实际覆盖','比赛数':b_count[y],'来源':SB}
              for (y,k),c in sorted(book.items()) if k not in ('shootout_save',) for p,total in sorted(c.items())]
    return evidence,b_count

def rule_for(y,k,known, full_sb, gks, metrics):
    t_num=sum(1 for iy,t in QUALIFIED if iy==y)
    total=EXPECTED[y]
    data=metrics[y,k]
    p=(METRICS[k][1]=='球员')
    got=len(data)
    if k in ('p_goal','t_goal'):
        official_n=len(known.get((y,k),[]))
        scope_label='全届全部进球者（排除乌龙、点球大战）' if p else '全届全部参赛球队（包含对手乌龙，排除点球大战）'
        note=('逐进球复算；每场两队进球合计对照 FIFA 赛果；全量逐人官方表另见证据'
              if p else '逐场完赛比分复算，逐场对照 FIFA 赛果档案')
        return ('已通过',total,got if p else t_num,got,official_n if p else got,scope_label,note,
                (FJ+'goals.csv | '+FIFA_SCORERS if p else FIFA_MIRROR+'results.csv')+
                 (' | '+TSG if y==2018 else '')+
                 (' | '+history_sources(y,'p_assist') if y in (2002,2006,2010,2014) and p else ''))
    if y==2018 and k in ('p_save','t_save','p_assist','t_poss') and known.get((y,k)):
        expected={'p_save':41,'t_save':32,'p_assist':736,'t_poss':32}[k]
        descriptor={'p_save':'全届全部 41 名登场门将；点球大战另记',
             't_save':'全届全部参赛球队，按 FIFA 门将表归队相加',
             'p_assist':'全届 736 人官方名单，含明确零值和未登场球员',
             't_poss':'全届 32 队的 FIFA 每场平均控球率；采用报告公布的整数精度'}[k]
        return '已通过',total,expected,got,len(known[y,k]),descriptor,'FIFA 技术报告逐实体核对，覆盖全届',TSG
    if y in (2002,2006,2010,2014) and k in ('p_assist','t_poss') and known.get((y,k)):
        descr=('FIFA 逐场整数控球率，按单场等权，保留两位小数' if k=='t_poss' else
               'FIFA 最终进球与助攻表，交付所有正助攻球员')
        url=history_sources(y,k)
        return ('已通过',total,t_num if not p else got,got,got,descr,
                'FIFA 技术报告全届数据，助攻按球队及号码核对；控球率逐场复算',url)
    if (y,k) in ((2010,'p_save'),(2010,'t_save')) and gks:
        return '部分核验',62,t_num if not p else '',got,got,'2010-07-09 开赛前 62 场的来源快照，整届名次留空',
        # source URL is supplied below for the 2010 Opta extract.
    if data and full_sb[y]:
        hit=full_sb[y]
        budget=got if hit==total and p else (t_num if not p else '')
        scope_label=(f'StatsBomb {hit}/{total} 场公开事件；'+('仅正值球员' if p else '参赛队'))
        if y==2018 and k in ('t_int','t_clear','p_key') and hit==total:
            descr={'t_int':'Interception 事件及首次触球直接传球的 Interception pass',
                   't_clear':'Clearance 事件',
                   'p_key':'Shot assist 标记事件，排除助攻'}[k]
            return '已通过',hit,budget,got,0,scope_label,descr+'；独立重聚合，口径限 StatsBomb',SB+' | '+STATS_NOTE
        return ('部分核验',hit,budget,got,0,scope_label,
                '逐事件回算；' + ('外部射正口径及球员逐条对照待补' if hit==total else '其余比赛缺事件，整届名次留空'),SB+' | '+STATS_NOTE)
    return ('未取得',0,t_num if not p else '',0,0,'未取得同届同口径的可入表统计',
            '已检查 FIFA 赛果档案字段及 StatsBomb 开放目录；更多入口见取数记录',FIFA_MIRROR+'results.csv | '+SB)

def history_sources(y,k):
    reports={2002:('bw96axitsmtrojpaeugz-compressed.pdf',130),2006:('ddjn8odoi3vcgscxqds3-compressed.pdf',62),
             2010:('va33g8lvjew7h8lcmdwm-compressed.pdf',185 if k=='t_poss' else 175)}
    if y==2014:
        return 'https://wheecorea.com/wp-content/uploads/2014/08/2014report.pdf#page='+('181' if k=='t_poss' else '173')
    file,page=reports[y]
    return f'https://www.ussoccerhistory.org/wp-content/uploads/2025/01/{file}#page={page}'

def complete_rule(y,k,known,full_sb,gks,metrics):
    r=rule_for(y,k,known,full_sb,gks,metrics)
    if len(r)==8: return r
    if y==2010:
        return (*r,'Opta 截至 7 月 9 日的公开名单，仍缺季军赛及决赛，完整名单待核',GUARDIAN)
    raise AssertionError((y,k,r))

def coverage_and_tables(metrics, known, counts, gks, names, supplements, third_entities):
    coverage=[]; players=[]; teams=[]
    for y in YEARS:
        for k,(label,subject,unit) in METRICS.items():
            st,matches,expect,checked,ext,scope_label,how,url=complete_rule(y,k,known,counts,gks,metrics)
            data=metrics[y,k]
            if (y,k) in supplements:
                entry=supplements[y,k]
                st,matches,expect,checked,ext,scope_label,how,url=entry
            rank=competition_ranks(data.values()) if st=='已通过' else {}
            coverage.append({'届次':y,'统计指标':label,'统计指标代码':k,'核验状态':st,'取得实体数':len(data),
                '预期实体数':expect,'实核实体数':checked,'处理后匹配数':checked,
                '官网或可比外部实体对照数':ext if ext else '', '取数场次':matches,
                '全届场次':EXPECTED[y],'收录范围':scope_label,'统计方法':how,'数据来源':url,
                '备注':'部分取得、口径待核或版本待核见收录范围' if st=='部分核验' else
                       ('未确认当届未统计；仍可追查官方技术报告、逐场档案或供应商' if st=='未取得' else '')})
            table=players if subject=='球员' else teams
            for i,val in sorted(data.items(),key=lambda x:(-x[1],x[0])):
                if subject=='球员':
                    tid=SQUADS[y,i]['team_id'] if (y,i) in SQUADS else names.additional[i]['team_id']
                    player={**names.label(i),**names.identity(y,i)}
                else:
                    tid=i;player={}
                entries=third_entities.get((y,k,i),[])
                entity_scope=scope_label
                if entries:
                    entity_games={r['比赛编号'] for r in entries if r['比赛编号']}
                    entity_scope+='；'+entries[0]['范围性质']
                    if entity_games:
                        entity_scope+=f'，该实体有来源记录的比赛 {len(entity_games)} 场'
                table.append({'赛事编号':'FIFA-MWC','届次':y,'统计指标':label,'统计指标代码':k,'名次':rank.get(val,''),
                    '统计值':val,'单位':unit,**with_team(tid,y),**player,'核验状态':st,
                    '取数场次':matches,'全届场次':EXPECTED[y],'收录范围':entity_scope,
                    '统计方法':how,'数据来源':url})
    return coverage,players,teams

def official_awards(names):
    award_names={'Golden Boot':'金靴奖','Silver Boot':'银靴奖','Bronze Boot':'铜靴奖',
                 'Golden Ball':'金球奖','Silver Ball':'银球奖','Bronze Ball':'铜球奖',
                 'Golden Glove':'金手套奖','Best Young Player':'最佳年轻球员'}
    rows=[]
    for r in scope('award_winners'):
        y=year(r); pid=r['player_id']; nm=r['award_name']
        if y<1982:
            if nm!='Golden Boot': continue
            source=FIFA_SCORERS+' | '+OLYMPIC_BOOT
            category='历届射手资料中的最佳射手；当届无正式金靴'
        else:
            category='赛事奖项'
            source=FIFA_AWARDS if y==2018 else FJ+'award_winners.csv'
        if y>=1982 and nm=='Best Young Player' and y<2006: continue
        if y>=1982 and nm=='Golden Glove' and y<1994: continue
        rows.append({'届次':y,'奖项':'历届最佳射手' if y<1982 else award_names[nm],
            '原奖项名称':nm if y>=1982 else 'Top scorer','记录性质':category,'共同获奖标记':r['shared'] if y>=1982 else '',
            **names.label(pid),**with_team(r['team_id'],y),'数据来源':source,
            '核验状态':'已通过' if y==2018 else '历史资料；逐届官方对照待补'})
    return rows

def run(review_input=None, check_only=False):
    manifest=AUDIT / '交付文件SHA256.csv'
    expected_revision=digest(manifest) if manifest.is_file() else None
    baseline={}
    for row in csv_read(manifest):
        file=DELIVERY/row['数据表']
        assert file.is_file() and digest(file)==row['SHA-256'], file
        if file.suffix=='.csv':
            baseline[file.name]=csv_read(file)
            assert len(baseline[file.name])==int(row['行数'])
    snapshot_manifest=csv_read(AUDIT/'快照SHA256.csv')
    for raw in snapshot_manifest:
        assert digest(RAW/raw['快照'])==raw['SHA-256'], raw['快照']
    matches,goals,diff=match_rows()
    standing,group_diff=standings(matches)
    assert not group_diff, group_diff
    verified_groups=enrich_group_evidence(standing)
    official_final_rankings(standing)
    metrics,extras,bridges,inventory,event_lines=statsbomb(matches,diff)
    sb_check,sb_moves=check_event_lines(inventory,event_lines,metrics,diff)
    goals_control=basic_metrics(matches,goals,diff,metrics)
    poss,poss_evidence=open_possession(matches,diff)
    metrics[2018,'t_poss'].update(poss)
    official_known,official_checks=official_controls(matches,diff,metrics)
    official_known[2018,'p_goal']=goals_control
    gks=guardian_controls(metrics,diff)
    old_poss,old_known=historical_official_metrics(matches,metrics,diff)
    official_known.update(old_known)
    ids={p for (y,k),vals in metrics.items() if k.startswith('p_') for p in vals}
    ids.update(r['player_id'] for r in scope('award_winners'))
    names=Names(ids,extras)
    shot_check,team_shot_check,shot_proof=shooting_controls(matches,bridges,event_lines,metrics,names)
    def supplement_file(name):
        candidate=review_input/name if review_input else RAW/name
        return candidate if candidate.is_file() else RAW/name

    espn,espn_lines,espn_inventory=espn_controls(matches,supplement_file('espn-worldcup-matchboxes.zip'))
    supplements={}
    espn_selections={}
    if espn:
        for y,k in ((2018,'p_target'),(2014,'p_target'),(2014,'p_save'),(2014,'t_save'),
                    (2014,'t_clear'),(2014,'p_key'),(2010,'p_target'),(2010,'t_save'),(2010,'t_clear')):
            data,n=espn[y,k]
            full=n==EXPECTED[y]
            if y==2018:
                assert full and len(data)==253 and sum(data.values())==502
                assert data['P-58924']==6 and data['P-87008']==13 and data['P-90908']==11
            if k.startswith('t_'):
                assert set(data)<={tid for iy,tid in QUALIFIED if iy==y}
            old=metrics[y,k]
            for pid in sorted(old.keys() | data.keys()):
                if old.get(pid)!=data.get(pid):
                    diff.append({'届次':y,'字段':METRICS[k][0],'实体编号':pid,'来源':'上一版取数',
                       '来源值':old.get(pid,''),'采用值':data.get(pid,''),'结论':'采用 ESPN 逐场汇总',
                       '说明':f'实际详细字段覆盖 {n}/{EXPECTED[y]} 场','证据':ESPN_SOURCE})
            old.clear()
            old.update(data)
            espn_selections[y,k]=data
            unit={'p_target':'正射正球员','p_save':'出场门将','p_key':'明确传球人的非进球射门事件'}.get(k,'参赛球队')
            raw_field={'p_target':'shotsOnTarget','p_save':'saves','t_save':'saves','t_clear':'totalClearance',
                       'p_key':'逐场文字事件中的 Assisted by'}[k]
            scope_label=f'ESPN {n}/{EXPECTED[y]} 场；{unit}'+('；整届排名留空' if not full else '')
            method=f'按 ESPN {raw_field} 逐场汇总；球员以当届球队、号码和出场名单核验，球队以完赛对阵核验'
            if y==2014 and k=='t_save':
                method+='；两场球队双零占位改用同一来源的完整门将记录相加'
            if y==2014 and k=='t_clear':
                method+='；两场双零占位排除'
            if k=='p_key':
                method='ESPN 文字事件回算；只收录明确传球人的非进球射门，匹配出场球员，逐队射门数与箱分勾稽'
            if y==2018:
                method+='；凯恩 6 次与 FIFA 公开报道对照'
            supplements[y,k]=('已通过' if full else '部分核验',n,len(data) if full else '',
                len(data),1 if y==2018 else 0,scope_label,method,ESPN_SOURCE)
    opta_2014=huffpost_team_controls(supplement_file('huffpost-2014.html'))
    if opta_2014:
        data={r['球队编号']:r['来源值'] for r in opta_2014 if r['指标代码']=='t_int'}
        assert len(data)==32 and data[TEAMBK['Netherlands']]==108
        metrics[2014,'t_int'].update(data)
        supplements[2014,'t_int']=('已通过',64,32,32,32,'Opta 全届 32 支参赛队',
            '按 Opta 整届 Interceptions 逐队核对，普通拦截次数',HUFFPOST_2014)
        for entry in opta_2014:
            k,tid=entry['指标代码'],entry['球队编号']
            entry['采用值']=metrics[2014,k].get(tid,'')
            entry['对照结论']='一致' if entry['来源值']==entry['采用值'] else '两家统计口径分列；交付沿用逐场 ESPN 扑救'
    historical_clips=csv_read(supplement_file('公开技术补证.csv'))
    by_clip=defaultdict(list)
    for ref in historical_clips:
        by_clip[int(ref['届次']),ref['指标代码']].append(ref)
    for (y,k),entries in by_clip.items():
        assert not metrics[y,k]
        values={r['实体编号']:int(r['统计值']) for r in entries}
        assert len(values)==len(entries) and all((y,pid) in SQUADS for pid in values)
        metrics[y,k].update(values)
        urls=' | '.join(dict.fromkeys(r['来源'] for r in entries))
        supplements[y,k]=('部分核验','', '',len(values),len(values),
            '整届个人统计中的公开样本；完整名单和整届名次未确认',
            '按统计源的届次、当届球队和球员名单定位；原值见公开技术补证',urls)
    third_rows=csv_read(supplement_file(THIRD_OBSERVATIONS))
    third_inventory=csv_read(supplement_file(THIRD_INVENTORY))
    verify_sporting_life(supplement_file(THIRD_SNAPSHOTS),third_rows,matches)
    third_totals,third_entities=third_party_totals(third_rows,matches)
    third_groups=defaultdict(dict)
    for (y,k,ident),value in third_totals.items():
        third_groups[y,k][ident]=value
    third_coverage={(int(r['届次']),r['指标代码']):r for r in third_inventory if r['取得记录数']!='0'}
    assert len(third_coverage)==len(third_inventory) and third_coverage.keys()==third_groups.keys()
    for (y,k),values in third_groups.items():
        assert not metrics[y,k], (y,k)
        evidence=third_coverage[y,k]
        matches_available=int(evidence['取数场次']) if evidence['取数场次'] else ''
        expect=sum(edition==y for edition,_ in QUALIFIED) if k.startswith('t_') else ''
        entries=[r for ident in values for r in third_entities[y,k,ident]]
        assert int(evidence['取得记录数'])==len(entries)
        full=evidence['覆盖等级']=='整届逐场'
        if full:
            assert matches_available==EXPECTED[y] and len({r['比赛编号'] for r in entries})==EXPECTED[y]
            if k.startswith('t_'):
                assert len(values)==expect
                assert Counter((r['比赛编号'],r['球队编号']) for r in entries)==Counter(
                    (m['比赛编号'],m[side]) for m in matches if m['届次']==y for side in ('球队甲编号','球队乙编号'))
            else:
                expect=len(values)
        status='已通过' if full else '部分核验'
        metrics[y,k].update(values)
        supplements[y,k]=(status,matches_available,expect,len(values),0,evidence['收录范围'],
            evidence['统计方法']+'；逐条原值与位置见审核资料',evidence['入口'])
    ids.update(p for (y,k),vals in metrics.items() if k.startswith('p_') for p in vals)
    names=Names(ids,extras)
    coverage,players,teams=coverage_and_tables(metrics,official_known,sb_moves,gks,names,supplements,third_entities)
    for r in coverage:
        if r['届次']==2018 and r['统计指标代码']=='p_target' and shot_check:
            # Preserve the previous positive-positive criterion and report observed zeroes separately.
            comparable=[x for x in shot_check if x.get('StatsBomb射正') and x.get('Wyscout射正')!='']
            r['StatsBomb正值人数']=sum(bool(x.get('StatsBomb射正')) for x in shot_check)
            r['可比来源匹配数']=sum(x['两源数值一致'] for x in comparable)
            r['可比来源核对数']=len(comparable)
            r['两源正值核对数']=sum(x['两源均为正值'] for x in comparable)
            r['Wyscout观测零值数']=sum(x['Wyscout射正']==0 for x in comparable)
            r['Wyscout射门记录未取得数']=sum(bool(x.get('StatsBomb射正') and x.get('Wyscout射正')=='') for x in shot_check)
            r['可比来源异口径说明']='两源覆盖全届；实体事件及逐场计数见证据；一致率限实际可比较记录'
    shooting_by_id={r['球员编号']:r for r in shot_check if r.get('球员编号')}
    adopted_2018=espn_selections.get((2018,'p_target'),{})
    for pid in sorted(shooting_by_id.keys() | adopted_2018.keys()):
        peer=shooting_by_id.get(pid)
        if not peer:
            peer={'届次':2018,'球员编号':pid,'StatsBomb射正':0,'Wyscout射正':'','两源均为正值':0,
                  '核验状态':'旧来源未观察到正射正'}
            shot_check.append(peer)
            shooting_by_id[pid]=peer
        if adopted_2018:
            peer['ESPN射正']=adopted_2018.get(pid,0)
            peer['采用值']=adopted_2018.get(pid,'')
            peer['正式采用来源']=ESPN_SOURCE
    for r in players:
        if r['届次']==2018 and r['统计指标代码']=='p_target':
            peer=shooting_by_id[r['球员编号'].split(':')[-1]]
            r['射正对照值']=peer['Wyscout射正']
            if adopted_2018:
                r['原采用射正值']=peer['StatsBomb射正']
            r['射正来源对照']=('Wyscout未取得可匹配射门事件' if peer['Wyscout射正']=='' else
                '数值一致' if peer['Wyscout射正']==r['统计值'] else '供应商统计差异')
            r['射正对照来源']=WYS
    awards=official_awards(names)
    qualification=[{'届次':y,'状态':'已举办','预期比赛数':EXPECTED[y],
        '实际比赛数':sum(r['届次']==y for r in matches),'预期参赛队数':sum(iy==y for iy,_ in QUALIFIED),
        '冠军':TEAM_CHINESE[CHAMPIONS[y]][0],'赛事目录':FIFA} for y in YEARS]
    qualification += [{'届次':y,'状态':'未举办','赛事目录':FORMAT} for y in (1946,1942)]
    qualification += [{'届次':y,'状态':'已有届次；本地交付副本未取得','赛事目录':FIFA} for y in (2022,2026)]
    proof=[{'届次':y,'阶段':st,'小组':g,'数值复算':len(x),'核对小组名次与晋级行数':len(x),
            '同分队数':sum(1 for r in x if sum(z['积分']==r['积分'] for z in x)>1),
            '依据':FJ+'group_standings.csv | '+FORMAT}
          for (y,st,g),x in group_stages(standing).items()]
    extra=[{'届次':m['届次'],'比赛编号':m['比赛编号'],'说明':'独立于小组胜平负的同分加赛',
            '比分':f"{m['完赛甲']}–{m['完赛乙']}",'球队':m['球队甲中文名']+'、'+m['球队乙中文名'],
            '证据':FORMAT+' | '+FJ+'group_standings.csv'} for m in matches if m['小组加赛']]
    saved=scope('penalty_kicks')
    for r in saved: r.update({'届次':year(r),'数据来源':FJ+'penalty_kicks.csv'})
    by_team=Counter((r['match_id'],r['team_id']) for r in saved if r['converted']=='1')
    for m in matches:
        if m['点球甲']:
            for side in ('甲','乙'):
                assert by_team[m['比赛编号'],m['球队'+side+'编号']]==int(m['点球'+side])
    skipped=[
        {'届次':1938,'球队或对阵':'瑞典—奥地利','状态':'未赛',
         '依据说明':'奥地利退出，瑞典轮空晋级；无场次和进球',
         '资料':'https://rsssf.github.io/tables/38q.html | https://www.fifa.com/pt/articles/numero-selecoes-copa-do-mundo-historia'},
        {'届次':1950,'球队或对阵':'土耳其、葡萄牙、印度、法国','状态':'未参加实际赛程',
         '依据说明':'资格、递补或抽签安排未转化为正式比赛；按决赛圈实际 13 队入账',
         '资料':'https://ipt.fifa.com/tournaments/mens/worldcup/1950brazil/news/brazil-s-first-world-cup-draw'},
        {'届次':1930,'球队或对阵':'美国—南斯拉夫','状态':'未赛',
         '依据说明':'两支半决赛负方未进行季军赛；FIFA 历史回顾列美国为第三',
         '资料':'https://www.fifa.com/en/tournaments/mens/worldcup/articles/world-cup-champions-1930-1978-uruguay-italy-germany-brazil-england-argentina'},
    ]
    source_index=[{'源文件':r['file'],'来源地址':r['url'],'访问日期':'2026-12-07','采集结果':r['status'],
                   'SHA-256':r.get('sha256',''),'字节数':r.get('bytes','')}
                  for r in json_read('采集索引.json',[])]
    verification_gaps=[]
    game_inventory=Counter((r['届次'],r['报道状态']) for r in espn_inventory)
    for item in coverage:
        if item['核验状态']=='已通过':
            continue
        y,k=item['届次'],item['统计指标代码']
        checked=['FIFA 赛果档案和可用技术报告','ESPN 赛后箱分','Sofascore 届次目录','StatsBomb 开放事件']
        issue=item['备注'] or item['收录范围']
        if (y,k) in espn_selections:
            issue={
              (2010,'p_target'):'完整出场统计可复现 50 场；其余 14 场存在阵容字段缺漏或球员记录重复',
              (2014,'p_target'):'少 4 场完整球员数据，三场西班牙比赛缺托雷斯统计，另缺荷兰对阿根廷半决赛',
              (2014,'p_save'):'荷兰对阿根廷半决赛缺同口径门将箱分；逐场门将已核 63 场',
              (2014,'p_key'):'6 场的文字战报可回算；其余比赛的射门事件、传球人或阵容覆盖未能按同一规则对齐',
              (2014,'t_clear'):'哥伦比亚对乌拉圭和德国对阿根廷的球队解围字段双边为占位零，排除两场',
            }.get((y,k),issue)
        elif (y,k) in third_coverage:
            third=third_coverage[y,k]
            checked.append(third['入口'])
            issue=third['收录范围']
        elif (y,k) in by_clip:
            checked.append('Opta 历史报告')
            issue='只取得 Opta 报告公开列出的部分球员，整届名单及名次待补'
        elif y in (2010,2014) and k in ('p_key','t_int'):
            issue=('ESPN 没有球员关键传球字段，公开论文存档无法补齐同口径逐人数据' if k=='p_key'
                   else 'ESPN 未取得可用的普通拦截分项，双边占位零已排除；抢断不能代替拦截')
        elif item['核验状态']=='未取得':
            issue='已查公开入口未见可实证的对应实体字段。比分、名单和全届汇总无法替代该指标。'
            if third_inventory and y in (1978,1994,1998) and k=='t_int':
                checked.append('UNIMEP 巴西历届录像统计论文，正文第 78 页定义及第 98 页拦截图')
                issue+=' UNIMEP 论文的拦截还包含射门封堵，不能直接入表。'
        elif y==2010 and k=='p_save':
            checked+=['Opta《卫报》快照','Zenodo FIFA 报告衍生表']
            issue='保留 Opta 首 62 场；ESPN 可复现 58 场，季军赛和决赛缺同口径门将资料'
        if y in (2010,2014):
            checked.append('Zenodo FIFA 报告衍生表')
        if y in (1966,1970,1974,1978,1982,1986):
            checked.append('Opta 历史报告')
        if third_inventory:
            checked.extend(('Sporting Life／Opta 历史比赛','Transfermarkt 逐球档案',
                            'Planet World Cup 统计','Le Ballon Rond 技术统计','Opta Analyst 公开报道','Cafescore 球员与比赛档案'))
        verification_gaps.append({'届次':y,'指标':item['统计指标'],'指标代码':k,'状态':item['核验状态'],
              '取得实体数':item['取得实体数'],'取数场次':item['取数场次'],'全届场次':item['全届场次'],
              '核查入口':'；'.join(dict.fromkeys(checked)),
              'ESPN已查详细箱分':game_inventory[y,'full'],'ESPN已查基础页':sum(n for (yr,mode),n in game_inventory.items() if yr==y and mode!='full'),
              '仍不能确认':issue,'已取得的凭据':item['数据来源']})
    audit_files={
        '逐场赛果与对照.csv':matches,'逐球入账.csv':[dict(r,届次=year(r)) for rs in goals.values() for r in rs],
        '技术统计覆盖.csv':coverage,'仍缺技术统计.csv':verification_gaps,'集成来源差异.csv':diff,'官网2018技术对照.csv':official_checks,
        'StatsBomb比赛覆盖.csv':inventory,'StatsBomb技术事件.csv':event_lines,'StatsBomb逐实体复算.csv':sb_check,
        'StatsBomb球员编号对照.csv':bridges,
        '2018射正差异逐场事件.csv':shot_proof,
        '2018射正逐球员来源对照.csv':shot_check,'2018射正逐场球队对照.csv':team_shot_check,'控球率逐场对照.csv':poss_evidence+old_poss,
        'Opta2010扑救部分.csv':gks,'球员名称核验明细.csv':list(names.reviews.values()),
        'FIFA球员编号对照.csv':[{'届次':y,'球员编号':p,**names.identity(y,p)} for y,p in sorted(names.fifa) if p in ids],
        '届次与赛程.csv':qualification,'小组阶段覆盖.csv':proof,'小组加赛.csv':extra,
        '退出与未赛记录.csv':skipped,'来源取数记录.csv':source_index,
        '点球大战记录.csv':saved,'FIFA奖项与早期射手资料.csv':awards,'官网小组对照.csv':verified_groups,
        'FIFA参赛名单.csv':[{'届次':y,'Fjelstul球队编号':tid,'参赛队':r['team_name'],
             '中文名':TEAM_CHINESE[r['team_name']][0],'比赛场次':r['count_matches'],'止步阶段':r['performance']}
             for (y,tid),r in QUALIFIED.items()],
    }
    if third_inventory:
        audit_files['完全未取得的技术统计.csv']=[r for r in verification_gaps if r['状态']=='未取得']
        audit_files['第三方补查覆盖.csv']=third_inventory
    if opta_2014:
        audit_files['2014球队Opta公布值.csv']=opta_2014
    if espn_inventory:
        audit_files['ESPN比赛覆盖.csv']=espn_inventory
        audit_files['ESPN逐场统计核对.csv']=espn_lines
    from verify_delivery import report_worldcup, validate_worldcup, worldcup_row_review
    with TemporaryDirectory(prefix='.正在生成世界杯-', dir=ROOT) as tmpdir:
        stage=Path(tmpdir)
        teacher=stage / '当前交付'
        teacher.mkdir()
        audit=stage / '审核资料'
        audit.mkdir()
        shutil.copytree(RAW, audit / RAW.name, copy_function=link)
        if review_input:
            for file in review_input.iterdir():
                if file.is_file():
                    staged_snapshot=audit / RAW.name / file.name
                    staged_snapshot.unlink(missing_ok=True)
                    shutil.copy2(file, staged_snapshot)
        public_file=audit/RAW.name/'重点球员公开数值.csv'
        if public_file.is_file():
            source_rows=defaultdict(list)
            for entry in csv_read(public_file):
                source_rows[entry['来源类别'],entry['来源'],entry['上游']].append(entry)
            for (category,url,upstream),entries in source_rows.items():
                edition_numbers=sorted({int(r['届次']) for r in entries})
                raw=audit/RAW.name/f'rsssf-{edition_numbers[0]}.html' if category=='RSSSF 历届射手' else public_file
                source_index.append({'源文件':raw.name,'来源地址':url,'访问日期':'2026-12-07',
                    '采集结果':f'{len(entries)} 条对应原文数值，查阅范围 '+ '、'.join(map(str,edition_numbers)),
                    'SHA-256':digest(raw),'字节数':raw.stat().st_size,'来源上游':upstream})
            for code,url in (('济托出生日期','https://www.santosfc.com.br/zito-simbolo-da-raca-santista/'),
                ('大罗 FIFA 登记日期','https://www.fifadata.com/document/fwc/2006/PDF/FWC_2006_SquadLists.pdf#page=5'),
                ('1958 巴西中文人名','https://sports.cctv.com/specials/worldcup98/history/1958.html')):
                source_index.append({'来源地址':url,'访问日期':'2026-12-07','采集结果':code+'已对照原文'})
        prior_regression=AUDIT/'2022与2026届公开档案兼容性.csv'
        if prior_regression.is_file():
            shutil.copy2(prior_regression,audit/prior_regression.name)
        if opta_2014:
            archive=audit/RAW.name/'huffpost-2014.html'
            source_index.append({'源文件':archive.name,'来源地址':HUFFPOST_2014,'访问日期':'2026-12-07',
                '采集结果':'32队普通拦截和32队扑救整届总数','SHA-256':digest(archive),'来源上游':'Opta'})
        if espn_inventory:
            archive=audit/RAW.name/'espn-worldcup-matchboxes.zip'
            source_index.append({'源文件':archive.name,'来源地址':ESPN_SOURCE,
                '访问日期':'2026-12-07','采集结果':f'{len(espn_inventory)} 份赛后比赛统计快照；保留原始箱分、球队和阵容字段',
                'SHA-256':digest(archive),'字节数':archive.stat().st_size,'来源上游':'ESPN'})
        if third_inventory:
            raw=audit/RAW.name/THIRD_OBSERVATIONS
            for item in third_inventory:
                source_index.append({'源文件':raw.name,'来源地址':item['入口'],'访问日期':'2026-12-07',
                    '采集结果':f"{item['届次']}／{item['指标代码']}，{item['取得记录数']} 条原始观察",
                    'SHA-256':digest(raw),'字节数':raw.stat().st_size,'来源上游':item['来源上游']})
        for name, rows in audit_files.items():
            write_compact_csv(audit / name, rows)
        for filename, rows, head in zip(FILES, (standing,teams,players), (STAND_HEAD,BOARD_HEAD,BOARD_HEAD)):
            write_compact_csv(teacher / filename, rows, head)
        review=worldcup_row_review(teacher,audit,baseline,csv_read(manifest),csv_read(AUDIT/'2018射正逐球员来源对照.csv'))
        summary=validate_worldcup(teacher, audit, matches, coverage, standing, players, teams, diff)
        summary.update(review)
        summary['espn_matches']=len(espn_inventory)
        summary['historical_clips']=len(historical_clips)
        summary['third_party']={'rows':len(third_totals),'originals':len(third_rows),
            'complete':sum(r['覆盖等级']=='整届逐场' for r in third_inventory),'cells':len(third_groups)}
        summary['espn_selections']=[(y,k,len(data),supplements[y,k][1]) for (y,k),data in sorted(espn_selections.items())]
        report_worldcup(teacher, audit, summary)
        if check_only:
            print(json.dumps({k:v for k,v in summary.items() if k!='coverage'},ensure_ascii=False,default=str))
            return
        checksums={r['数据表']:r['SHA-256'] for r in csv_read(audit/'交付文件SHA256.csv')}

        def validate_publication():
            verify_files(DELIVERY, checksums)
            verify_files(AUDIT, {'交付文件SHA256.csv': manifest_checksum})

        manifest_checksum=digest(audit/'交付文件SHA256.csv')
        with publication_lock():
            manifest=AUDIT / '交付文件SHA256.csv'
            if (digest(manifest) if manifest.is_file() else None) != expected_revision:
                raise ValueError('世界杯当前交付在复算期间已更新')
            replace_delivery_views(ROOT, teacher, audit, validate_publication)
    print(json.dumps({k:v for k,v in summary.items() if k!='coverage'},ensure_ascii=False,default=str))

def group_stages(rows):
    out=defaultdict(list)
    for r in rows:
        if r['表类型']=='小组积分':
            out[r['届次'],r['阶段'],r['小组']].append(r)
    return out

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review-input',type=Path,help='optional new public source and official extraction review snapshots')
    parser.add_argument('--check-only',action='store_true',help='validate staged results without replacing deliveries')
    args=parser.parse_args()
    run(args.review_input,args.check_only)


if __name__=='__main__':
    main()
