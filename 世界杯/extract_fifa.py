"""Extract FIFA tournament tables from the archived technical reports."""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import pymupdf

from sources import write_csv
from 世界杯.core import RAW, SQUADS, PLAYERS, TEAMBK, csv_read, full_name, norm, scope, team_name, year


BASE = 'https://www.ussoccerhistory.org/wp-content/uploads/2025/01/'
FILES = {2002:'bw96axitsmtrojpaeugz-compressed.pdf',2006:'ddjn8odoi3vcgscxqds3-compressed.pdf',
         2010:'va33g8lvjew7h8lcmdwm-compressed.pdf'}
TAGS = {2002:('fifa02-tsg.pdf',(130,131)),2006:('fifa06-tsg.pdf',(62,)),2010:('fifa10-tsg.pdf',(175,176))}
ALIASES = {'KSA':'Saudi Arabia','IRN':'Iran','PRK':'North Korea','KOR':'South Korea','CRO':'Croatia',
           'CZE':'Czech Republic','CIV':'Ivory Coast','RSA':'South Africa','SCG':'Serbia and Montenegro',
           'TRI':'Trinidad and Tobago','ZAF':'South Africa','CRC':'Costa Rica','USA':'United States'}

def extract_historical(output):
    goals=Counter((year(e),e['player_id']) for e in scope('goals') if e['own_goal']=='0')
    rank_out,assist_out,poss_out,group_out=[],[],[],[]
    for yr,(fn,pages) in TAGS.items():
        p=RAW/fn
        if not p.exists():
            continue
        doc=pymupdf.open(p)
        url=BASE+FILES[yr]
        codes={r['abbreviation']:team_name(r['team_name'],yr) for r in csv_read('fifa归档-teams.csv') if r['year']==str(yr)}
        codes.update(ALIASES)
        shirt={(r['team_id'],int(r['shirt_number'])):pid for (y,pid),r in SQUADS.items()
               if y==yr and r['shirt_number'].isdigit()}
        rows=[]
        for page in pages:
            for b in doc[page-1].get_text('blocks'):
                x,y,*_,s,_,_=b
                if yr==2002 and page==131 and x>300 or yr==2006 and x>913:
                    continue
                pattern=r'\(([A-Z]{3}),\s*(\d+)\)\s+(\d+)\s+(\d+)'
                if yr==2002:
                    pattern += r'\s+(\d+)'
                for m in re.finditer(pattern,s):
                    code,num,g,a=m.groups()[:4]
                    if yr==2002 and 3*int(g)+int(a)!=int(m[5]):
                        continue
                    name=codes[code]
                    pid=shirt[TEAMBK[name],int(num)]
                    rows.append(dict(year=yr,id=pid,team=name,number=int(num),goals=int(g),assists=int(a),url=url+f'#page={page}'))
        assert len({r['id'] for r in rows})==len(rows), (yr,len(rows))
        expected=sum(n for (y,pid),n in goals.items() if y==yr)
        actual=sum(r['goals'] for r in rows)
        if actual!=expected:
            official_ids={r['id'] for r in rows}
            from core import PLAYERS, full_name
            print('source_total',yr,actual,expected,[(full_name(PLAYERS[pid]),n) for (y,pid),n in goals.items()
                if y==yr and pid not in official_ids])
        for r in rows:
            if goals[yr,r['id']]!=r['goals']:
                print('goal_difference',yr,r['team'],r['number'],r['goals'],goals[yr,r['id']])
        assist_out.extend(rows)
        ranking=[]
        if yr==2002:
            page=112
            block=next(b[4] for b in doc[page-1].get_text('blocks') if re.search(r'31\.\s+',b[4]) and '1. Brazil' in b[4])
            ranking=[(int(n),team_name(name.strip(),yr),page) for n,name in re.findall(r'(\d+)\.\s+([^\n]+)',block)]
        elif yr==2006:
            page=52
            block=next(b[4] for b in doc[page-1].get_text('blocks') if b[0]>900 and
                       b[4].startswith('Italy\nFrance\nGermany\n'))
            ranking=[(i,team_name(name.strip(),yr),page) for i,name in enumerate(block.splitlines(),1)]
        else:
            for page in range(219,282,2):
                blocks=doc[page-1].get_text('blocks')
                heading=next(b for b in blocks if 'Final ranking:' in b[4])
                pos=int(re.search(r'Final ranking:\s*(\d+)',heading[4])[1])
                names=[b[4].strip() for b in blocks if b[0]<110 and 66<b[1]<heading[1] and
                       team_name(b[4].strip(),yr) in TEAMBK]
                assert len(names)==1,(pos,names)
                ranking.append((pos,team_name(names[0],yr),page))
            for page in (185,186):
                for b in doc[page-1].get_text('blocks'):
                    for m in re.finditer(r'(?m)^(\d+)\s+([^%]+?) v\. ([^%]+?)\s+(\d+)%\s*-\s*(\d+)%\s+(\d+)\s*-\s*(\d+)',b[4]):
                        n,t1,t2,p1,p2,g1,g2=m.groups()
                        poss_out.append(dict(year=yr,num=int(n),home=team_name(t1.strip(),yr),away=team_name(t2.strip(),yr),
                                             home_poss=int(p1),away_poss=int(p2),ref_score=f'{g1}-{g2}',url=url+f'#page={page}'))
            assert {r['num'] for r in poss_out}==set(range(1,65)) and len(poss_out)==64
        assert {n for n,_,_ in ranking}==set(range(1,33)) and len({n for _,n,_ in ranking})==32, (yr,ranking)
        for pos,name,page in ranking:
            rank_out.append(dict(year=yr,id=TEAMBK[name],team=name,rank=pos,url=url+f'#page={page}'))
        for page in {2002:[111],2006:[52],2010:[165]}.get(yr,[]):
            for b in doc[page-1].get_text('blocks'):
                if yr==2006 and b[0]>615:
                    continue
                regex=r'(?m)^\s*([1-4])\.\s+([^\d\n]+?)\s+(3)\s+(\d)\s+(\d)\s+(\d)\s+(\d+)\s*-\s*(\d+)\s+(\d+)'
                for m in re.finditer(regex,b[4]):
                    pos,n,pl,w,d,l,gf,ga,pts=m.groups()
                    name=team_name(n.strip(),yr)
                    if name not in TEAMBK:
                        continue
                    group_out.append(dict(year=yr,id=TEAMBK[name],rank=int(pos),played=int(pl),wins=int(w),
                        draws=int(d),losses=int(l),gf=int(gf),ga=int(ga),diff=int(gf)-int(ga),pts=int(pts),url=url+f'#page={page}'))
        print(yr,len(rows),sum(int(x['assists'])>0 for x in rows),len(ranking))
    for name,data in [('fifa-history-assists.csv',assist_out),('fifa-history-placements.csv',rank_out),('fifa-history-possession.csv',poss_out),
                      ('fifa-history-groups.csv',group_out)]:
        if data: write_csv(output / name, list(data[0]), data)


def extract_2018(output):
    URL='https://digitalhub.fifa.com/m/649e84967b086928/original/evdvpfdkueqrdlbbrrus-pdf.pdf'
    doc=pymupdf.open(RAW/'fifa18-tsg-official.pdf')
    shirt={(r['team_id'],int(r['shirt_number'])):p for (y,p),r in SQUADS.items() if y==2018 and r['shirt_number'].isdigit()}
    assert len(shirt)==736
    check=[]

    def add(code,key,val,page,ref,details=''):
        check.append({'code':code,'id':key,'value':val,'url':URL+f'#page={page}','ref':ref,'original':details})

    for index in range(15,79,2):
        page=doc[index]
        team=next(re.search(r'([^\n]+) / [A-Z]+\s*$',b[4]).group(1) for b in page.get_text('blocks')
                  if 70<b[1]<130 and re.search(r'([^\n]+) / [A-Z]+\s*$',b[4]))
        team=team_name(team,2018)
        tid=TEAMBK[team]
        print(team,index+1)
        names=set()
        for b in page.get_text('blocks'):
            x,y,*_,s,_,_=b
            fields=[v.strip() for v in s.splitlines() if v.strip()]
            if not (x<90 and 458<y<739 and len(fields)>=7 and fields[0].isdigit()): continue
            number=int(fields[0])
            vals=[u for u in fields[-4:]]
            assert all(u.isdigit() for u in vals), (team,fields)
            pid=shirt[tid,number]
            for code,val in zip(('official_minutes','p_goal','p_assist'),vals[:3]):
                add(code,pid,val,index+1,'FIFA 球队档案 2018 FIFA World Cup Squad',
                    f'{team} #{number} {fields[1]}')
            names.add(pid)
        assert len(names)==23,(team,len(names))

    page=doc[80]
    blocks=page.get_text('blocks')
    pos_vals=[b for b in blocks if b[0]>72 and 323<b[1]<370 and re.fullmatch(r'\d+%\s*',b[4])]
    pos_names=[b for b in blocks if b[0]>72 and 383<b[1]<390 and re.search('[A-Za-z]',b[4])]
    assert len(pos_vals)==len(pos_names)==32,(len(pos_vals),len(pos_names))
    for b in pos_names:
        v=min(pos_vals,key=lambda v:abs(v[0]-b[0]))
        assert abs(v[0]-b[0])<2
        name=b[4].strip()
        add('t_poss',TEAMBK[team_name(name,2018)],v[4].strip().rstrip('%'),81,'FIFA 全届每场平均控球率，公布精度为整数',name)

    official_keepers={p for (y,p),r in SQUADS.items() if y==2018 and PLAYERS[p]['goal_keeper']=='1'
            and any(x['code']=='official_minutes' and x['id']==p and int(x['value'])>0 for x in check)}
    abbr={'BEL':'Belgium','MEX':'Mexico','ENG':'England','CRO':'Croatia','DEN':'Denmark','RUS':'Russia',
          'PAN':'Panama','JPN':'Japan','FRA':'France','SUI':'Switzerland','KOR':'South Korea','CRC':'Costa Rica',
          'GER':'Germany','AUS':'Australia','SWE':'Sweden','POR':'Portugal','SRB':'Serbia','COL':'Colombia',
          'URU':'Uruguay','ISL':'Iceland','TUN':'Tunisia','IRN':'Iran','NGA':'Nigeria','MAR':'Morocco',
          'SEN':'Senegal','PER':'Peru','EGY':'Egypt','ARG':'Argentina','BRA':'Brazil','KSA':'Saudi Arabia',
          'ESP':'Spain','POL':'Poland'}
    alternates={
     'hyeonwoojo':'Jo Hyeon-woo','elkajoui':'Munir El Kajoui','mohamedelshenawy':'Mohamed El-Shenawy',
     'abdullahalmuaiouf':'Abdullah Al-Mayouf','mohamedalowais':'Mohammed Al-Owais',
     'yasseralmosailem':'Yasser Al-Mosailem','aymenmathlouthi':'Aymen Mathlouthi',
    }
    page=doc[101]
    numbers=[]
    for block in page.get_text('dict')['blocks']:
        for ln in block.get('lines',[]):
            for a in ln['spans']:
                x,y,*_=a['bbox']; s=a['text'].strip()
                if x>73 and y<350 and s.isdigit() and a['color']==16777215:
                    numbers.append((x,y,int(s)))
    keeper_ids=set()
    for b in page.get_text('blocks'):
        if not (b[0]>73 and 350<b[1]<358): continue
        m=re.fullmatch(r'(.+) \(([A-Z]{3})\)',b[4].strip())
        if not m: continue
        nick,code=m.groups()
        tid=TEAMBK[abbr[code]]
        candidates=[p for p in official_keepers if SQUADS[2018,p]['team_id']==tid]
        raw=alternates.get(norm(nick),nick)
        exact=[p for p in candidates if norm(full_name(PLAYERS[p]))==norm(raw) or
            (norm(PLAYERS[p]['family_name']) and norm(PLAYERS[p]['family_name']) in norm(raw)) or
            set(norm(x) for x in full_name(PLAYERS[p]).split() if len(x)>=4) & {norm(x) for x in raw.split() if len(x)>=4}]
        if len(exact)==1: candidates=exact
        assert len(candidates)==1,(nick,[full_name(PLAYERS[p]) for p in candidates])
        pid=candidates[0]
        cols=sorted([(y,v) for x,y,v in numbers if abs(x-b[0])<2.1],reverse=True)
        assert len(cols) in (1,2) and pid not in keeper_ids,(nick,cols)
        # SOT faced is the first white label. Saves is the white label in the next
        # stacked segment; zero has no segment. Goals conceded labels are dark.
        val=cols[1][1] if len(cols)==2 else 0
        add('p_save',pid,val,102,'FIFA Goalkeeper activities / Saves（点球大战另记）',nick)
        keeper_ids.add(pid)
    assert keeper_ids==official_keepers,(len(keeper_ids),len(official_keepers),[full_name(PLAYERS[p]) for p in official_keepers-keeper_ids])
    for tid in sorted({SQUADS[2018,p]['team_id'] for p in keeper_ids}):
        ids={p for p in keeper_ids if SQUADS[2018,p]['team_id']==tid}
        total=sum(int(row['value']) for row in check if row['code']=='p_save' and row['id'] in ids)
        add('t_save',tid,total,102,'FIFA 该队全部登场门将的扑救相加',f'{len(ids)} 名登场门将')
    write_csv(output / 'fifa-2018-tsg-extract.csv', list(check[0]), check)
    print(Counter(r['code'] for r in check))


def extract_2014(output):
    URL='https://wheecorea.com/wp-content/uploads/2014/08/2014report.pdf'
    doc=pymupdf.open(RAW/'fifa14-tsg.pdf')
    year=2014
    shirt={(r['team_id'],int(r['shirt_number'])):p for (y,p),r in SQUADS.items() if y==year and r['shirt_number'].isdigit()}
    codes={r['abbreviation']:team_name(r['team_name'],year) for r in csv_read('fifa归档-teams.csv') if r['year']==str(year)}
    codes.update({'ALG':'Algeria','BIH':'Bosnia and Herzegovina','CIV':'Ivory Coast','KOR':'South Korea','IRN':'Iran','GRE':'Greece','NED':'Netherlands','SUI':'Switzerland','CHI':'Chile'})
    out=[]; teams=[]; possession=[]
    for page in (173,174):
        for b in doc[page-1].get_text('blocks'):
            if not (re.search(r'\([A-Z]{3},',b[4]) and (page==173 and (b[0]>250 or b[1]>395) or page==174)):
                continue
            for m in re.finditer(r'\(([A-Z]{3}),\s*(\d+)(?:;[^)]*)?\)\s+(\d+)\s+(\d+)',b[4]):
                code,num,goal,a=m.groups()
                pid=shirt[TEAMBK[codes[code]],int(num)]
                out.append(dict(id=pid,team=codes[code],number=num,goals=goal,assists=a,url=URL+f'#page={page}'))
    for page in range(212,276,2):
        p=doc[page-1]
        name=[b[4].strip() for b in p.get_text('blocks') if 45<b[0]<102 and 78<b[1]<112 and not b[4].startswith('Statistics')]
        ranking=re.search(r'Final ranking:\s*(\d+)',p.get_text())
        if not name or not ranking: continue
        team=team_name(name[-1],year)
        teams.append(dict(id=TEAMBK[team],team=team,rank=ranking[1],url=URL+f'#page={page}'))
    for page in (181,182):
        for b in doc[page-1].get_text('blocks'):
            if not ('%' in b[4] and ' v. ' in b[4]): continue
            for m in re.finditer(r'(?m)^(\d+)[ \n]+([^\n%]+?) +v\. +([^\n%]+?)\s+(\d+)%\s*-\s*(\d+)%\s+(?:(?:PSO|a\.e\.t\.)\s+)?(\d+-\d+)',b[4]):
                num,a,b_,p1,p2,score=m.groups()
                if not(1<=int(num)<=64 and int(p1)+int(p2)==100): continue
                possession.append({'num':num,'home':team_name(a.strip(),year),'away':team_name(b_.strip(),year),
                                   'home_poss':p1,'away_poss':p2,'ref_score':score,'url':URL+f'#page={page}'})
    print('extract',len({r['id'] for r in out}),len(teams),len({r['num'] for r in possession}),
          sorted(set(range(1,65))-{int(r['num']) for r in possession}))
    print('assist positive',sum(int(r['assists'])>0 for r in out),'goals',sum(int(r['goals']) for r in out))
    assert len({r['id'] for r in out})==len(out)
    assert len(teams)==len({r['id'] for r in teams})==32
    assert len(possession)==len({r['num'] for r in possession})==64
    write_csv(output / 'fifa-2014-tsg-assists.csv', list(out[0]), out)
    write_csv(output / 'fifa-2014-tsg-placements.csv', list(teams[0]), teams)
    write_csv(output / 'fifa-2014-tsg-possession.csv', list(possession[0]), possession)


def extract_group_tables(output):
    paths={
     2014:('fifa14-tsg.pdf','https://wheecorea.com/wp-content/uploads/2014/08/2014report.pdf'),
     2018:('fifa18-tsg-official.pdf','https://digitalhub.fifa.com/m/649e84967b086928/original/evdvpfdkueqrdlbbrrus-pdf.pdf'),
    }
    rows=[]
    for year,(file,url) in paths.items():
     d=pymupdf.open(RAW/file)
     pages = [164] if year==2014 else range(109,131,3)
     for i in pages:
        p=d[i-1]
        page_rows=[]
        for b in p.get_text('blocks'):
            fields=b[4].splitlines()
            try:
                if year==2018 and b[0]>270 and 730<b[1]<805 and len(fields)==10:
                    rank,team,played,wins,draws,losses,gf,ga,diff,pts=fields
                    group='ABCDEFGH'[(i-109)//3]
                elif year==2014 and len(fields)==8 and re.fullmatch(r'[1-4]\.',fields[0]):
                    rank,team,played,wins,draws,losses,goals,pts=fields
                    gf,ga=goals.split('-')
                    diff=int(gf)-int(ga)
                    group='ABCDEFGH'[2*round((b[1]-140)/166.5)+(b[0]>270)]
                else:
                    continue
                team={'Russland':'Russia','Korea Republik':'South Korea'}.get(team.strip(),team.strip())
                page_rows.append(dict(year=year,group=group,id=TEAMBK[team_name(team,year)],rank=int(rank.rstrip('.')),
                  played=int(played),wins=int(wins),draws=int(draws),losses=int(losses),
                  gf=int(gf),ga=int(ga),diff=int(diff),pts=int(pts),url=url+f'#page={i}'))
            except (KeyError,ValueError) as err:
                raise ValueError((year,i,b)) from err
        rows.extend(page_rows)
    assert len(rows)==64
    write_csv(output / 'fifa-2014-2018-group-tables.csv', list(rows[0]), rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=RAW)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    extract_2018(args.output_dir)
    extract_2014(args.output_dir)
    extract_group_tables(args.output_dir)
    extract_historical(args.output_dir)


if __name__ == '__main__':
    main()
