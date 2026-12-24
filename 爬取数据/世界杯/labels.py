"""Embed sourced simplified-Chinese names and transparent phonetic fallbacks."""
from collections import defaultdict
from functools import lru_cache
from urllib.parse import quote, unquote, urlsplit
import re
from 世界杯.core import *

from name_transliteration import Transliterator, LANGUAGE, simplify
from sources import Sources, CACHE


HAN = re.compile(r'^[\u3400-\u9fff][\u3400-\u9fff·・‧．\- ]{0,40}$')
REAL = 'https://shop.realmadrid.com/zh-cn/pages/players'
CCTV = 'https://www.cctv.com/download/100309_NEW.pdf#page=33'
CCTV_ORIG = 'https://news.cctv.com/sports/worldcup/20060629/103358.shtml'
NEWS18 = 'https://news.gscn.com.cn/system/2018/07/16/011982516.shtml'
CHILE_1962 = 'https://m.dongqiudi.com/zhanbao/sheshou/270'
CHILE_1962_2 = 'https://2006.sina.com.cn/h/1962/index.shtml'
SQUAD_2002_CN = 'https://zh.wikipedia.org/zh-cn/2002年國際足協世界盃參賽球員名單'
CCTV_1958 = 'https://sports.cctv.com/specials/worldcup98/history/1958.html'
CHINESE_SCORERS = 'https://www.xinhuanet.com/sports/20260623/89486212545c4fa48424bca527f745db/c.html'
FOCUS = {
    'P-38906':'贝利','P-46080':'加林查','P-07056':'吉尔马','P-45310':'瓦瓦','P-76740':'迪迪','P-82525':'济托',
    'P-80404':'马拉多纳','P-62722':'大罗','P-70442':'C罗','P-14758':'梅西','P-56430':'齐达内',
    'P-27787':'克洛泽','P-72441':'盖德·穆勒','P-28154':'托马斯·穆勒','P-58924':'凯恩','P-64077':'姆巴佩',
    'P-09658':'库尔图瓦','P-80826':'奥乔亚','P-87008':'内马尔','P-89392':'哈梅斯·罗德里格斯',
    'P-77939':'方丹','P-86087':'弗兰','P-29491':'莫德里奇','P-90908':'格列兹曼','P-72011':'阿扎尔',
    'P-78756':'罗伯托·巴乔','P-81049':'贝克汉姆','P-61251':'罗马里奥','P-74261':'里瓦尔多',
    'P-50564':'克鲁伊夫','P-03652':'博涅克','P-91373':'克林斯曼',
}
BIRTH_DATE_EVIDENCE = {
    'P-82525': ('1932-08-08','1932-08-08','FIFA 名单、巴西足协和桑托斯档案采用 8 月 8 日',
        'https://www.santosfc.com.br/zito-simbolo-da-raca-santista/'),
    'P-62722': ('1976-09-18','1976-09-22','实际出生于 9 月 18 日，FIFA 参赛名单沿用 9 月 22 日的登记日',
        'https://www.fifadata.com/document/fwc/2006/PDF/FWC_2006_SquadLists.pdf#page=5 | https://www.cnnbrasil.com.br/esportes/futebol/saiba-por-que-ronaldo-fenomeno-comemora-dois-aniversarios/'),
}
STANDARD = {
 'P-07056': ('吉尔马','吉尔马尔','公开中文译名',CCTV_1958),
 'P-76740': ('迪迪','','公开中文译名',CCTV_1958),
 'P-82525': ('济托','齐托；济图','公开中文译名',CCTV_1958),
 'P-14758': ('利昂内尔·梅西','梅西；里奥·梅西','公开中文译名',CHINESE_SCORERS),
 'P-27787': ('米洛斯拉夫·克洛泽','克洛泽','公开中文译名',CHINESE_SCORERS),

 'P-58924': ('哈里·凯恩','凯恩；哈利·凯恩','官方中文译名','https://www.fcbayern.cn/team/first_team'),
 'P-09658': ('库尔图瓦','蒂博·库尔图瓦；蒂博库尔图瓦','官方中文译名',
             'https://shop.realmadrid.com/zh-cn/collections/players-courtois'),
 'P-64077': ('姆巴佩','基利安·姆巴佩；基利安姆巴佩','官方中文译名',REAL),
 'P-77939': ('方丹','朱斯特·方丹；朱斯特方丹','公开中文译名',CCTV_ORIG),
 'P-72441': ('盖德·穆勒','盖德穆勒；格尔德·穆勒；穆勒','公开中文译名',CCTV),
 'P-38906': ('贝利','比利','公开中文译名',CCTV_1958+' | '+CHINESE_SCORERS),
 'P-46080': ('加林查','小鸟','公开中文译名',CCTV_1958+' | '+CHILE_1962_2),
 'P-45310': ('瓦瓦','','公开中文译名',CCTV_1958+' | '+CHILE_1962_2),
 'P-22224': ('莱昂内尔·桑切斯','桑切斯','公开中文译名',CHILE_1962+' | '+CHILE_1962_2),
 'P-11702': ('瓦连京·伊万诺夫','伊万诺夫；瓦伦丁·伊万诺夫','公开中文译名',CHILE_1962+' | '+CHILE_1962_2),
 'P-55024': ('耶尔科维奇','杰尔科维奇；德拉然·耶尔科维奇','公开中文译名',CHILE_1962+' | '+CHILE_1962_2),
 'P-21188': ('阿尔伯特','弗洛里安·阿尔伯特；奥尔伯特·弗洛里安','公开中文译名',CHILE_1962_2),
 'P-99521': ('特博霍·莫科埃纳','莫科埃纳','公开中文译名',SQUAD_2002_CN),
}
FAMOUS_ALIASES={
 'cristianoronaldo':'C罗；克里斯蒂亚诺·罗纳尔多；克里斯蒂亚诺罗纳尔多；罗纳尔多',
 'ronaldo':'大罗；罗纳尔多；罗纳度',
 'lionelmessi':'梅西；利昂内尔·梅西；里奥·梅西',
 'lukamodric':'莫德里奇；卢卡·莫德里奇；魔笛',
 'diegoarmandomaradona':'马拉多纳；迭戈·马拉多纳',
 'diegomaradona':'马拉多纳；迭戈·马拉多纳',
 'thomasmuller':'托马斯·穆勒；托马斯穆勒；穆勒',
 'gerdmuller':'盖德·穆勒；格尔德·穆勒；穆勒',
 'guillermoochoa':'吉列尔莫·奥乔亚；奥乔亚',
 'zinedinezidane':'齐内丁·齐达内；齐达内；席丹',
 'pele':'贝利；比利；埃德松·阿兰特斯·多纳西门托',
 'garrincha':'加林查；小鸟；马诺埃尔·弗朗西斯科·多斯桑托斯',
 'miroslavklose':'克洛泽；米罗斯拉夫·克洛泽',
 'antoinegriezmann':'格列兹曼；格里兹曼',
 'sonheungmin':'孙兴慜；孙兴民',
 'neymar':'内马尔；尼马',
 'eusebio':'尤西比奥；尤西比乌',
 'sandorkocsis':'柯奇士；科奇什；尚多尔·柯奇士',
 'artemdzyuba':'久巴；阿尔乔姆·久巴',
}
LANGUAGE.update({'west germany':'德','east germany':'德','republic of ireland':'爱尔兰',
                 'soviet union':'俄','yugoslavia':'塞尔维亚','serbia and montenegro':'塞尔维亚',
                 'czechoslovakia':'捷;斯洛伐克','zaire':'法','dutch east indies':'印尼',
                 'south korea':'韩','north korea':'韩','japan':'日','china':'汉',
                 'saudi arabia':'阿拉伯','iraq':'阿拉伯','united arab emirates':'阿拉伯',
                 'tunisia':'阿拉伯;法','kuwait':'阿拉伯','haiti':'法','morocco':'阿拉伯;法',
                 'panama':'西','costa rica':'西','cuba':'西','el salvador':'西','honduras':'西',
                 'bolivia':'西','peru':'西','argentina':'西','angola':'葡'})

def old_labels():
    identities=defaultdict(set)
    for r in csv_read(CACHE/'扩展/pilot/ethan_players'):
        if r['birth_date']:
            identities[norm(r['player']),r['birth_date'][:10]].add(f"opta:{r['player_id']}")
    labels={}
    for r in csv_read(ROOT.parent/'当前交付/球员统计榜.csv'):
        typ=r.get('名称映射状态','')
        if typ in ('官方中文译名','公开中文译名') and r.get('球员中文名') and r.get('名称映射证据'):
            labels[r['球员编号']]=(r['球员中文名'],r.get('球员别名',''),typ,r['名称映射证据'])
    return {k:labels[next(iter(v))] for k,v in identities.items() if len(v)==1 and next(iter(v)) in labels}

def wiki_title(url):
    return unquote(urlsplit(url).path.split('/wiki/')[-1]).replace('_',' ') if '/wiki/' in url else ''

class Names:
    def __init__(self, ids, additional):
        self.additional=additional
        self.convert=simplify()
        self.wiki=json_read('中文百科语言链接.json',{}).get('resolved',{})
        self.old=old_labels()
        name_forms=[full_name(PLAYERS.get(i,additional.get(i))) for i in ids]
        self.trans=Transliterator(name_forms,Sources(offline=True),self.convert)
        self.resolver={}
        self.fifa=self.build_fifa_map()
        self.reviews={}
        self.comparison=[]

    def build_fifa_map(self):
        by_team_born=defaultdict(list)
        by_team_shirt=defaultdict(list)
        for r in csv_read('fifa归档-players.csv'):
            y=int(r['year'])
            tn=team_name(r['team_name'],y)
            tid=TEAMBK.get(tn)
            if y not in EXPECTED or not tid: continue
            if r['dob']:
                by_team_born[y,tid,r['dob'][:10]].append(r)
            if scalar(r['jersey_number']):
                by_team_shirt[y,tid,r['jersey_number'].removesuffix('.0')].append(r)
        linked={}
        for (y,p),r in SQUADS.items():
            tid=r['team_id']
            bio=PLAYERS[p]
            original=full_name(bio)
            shirt=scalar(r['shirt_number'])
            born=scalar(bio['birth_date'])
            same_birth=by_team_born[y,tid,born] if born else []
            same_shirt=by_team_shirt[y,tid,shirt] if shirt else []
            matching=[s for s in same_birth if norm(original)==norm(s['name']) or
                      norm(bio['family_name']) in norm(s['name']) or s in same_shirt]
            if len(matching)!=1:
                matching=[s for s in same_shirt if norm(original)==norm(s['name']) or
                    (born and born==s['dob'][:10])]
            if len(matching)==1 and matching[0]['player_id']:
                linked[y,p]=(matching[0]['player_id'],matching[0]['name'],
                             '当届同队及出生日期、姓名或球衣号')
        return linked

    def identity(self,y,pid):
        return {'国际足联球员编号':self.fifa.get((y,pid),('','',''))[0],
                '国际足联原文名':self.fifa.get((y,pid),('','',''))[1],
                '国际足联编号核对依据':self.fifa.get((y,pid),('','',''))[2]}

    @lru_cache(maxsize=None)
    def label(self,pid):
        p=PLAYERS.get(pid,self.additional.get(pid))
        raw=full_name(p)
        wiki=self.wiki.get(pid,{})
        qid=wiki.get('pageprops',{}).get('wikibase_item','')
        wp=next((x.get('title') or x.get('*') for x in wiki.get('langlinks',[]) if x.get('lang')=='zh'),None)
        wiki_zh=self.convert(re.sub(r'[（(].*?[）)]','',wp).strip()).replace('‧','·').replace('・','·') if wp else ''
        wp_link=('https://zh.wikipedia.org/zh-cn/'+quote(wp.replace(' ','_'))) if wp else ''
        old=self.old.get((norm(raw),p.get('birth_date','')))
        refs=[]
        name,alias,kind,link=STANDARD.get(pid,('','','',''))
        if not name and old:
            name,alias,kind,link=old
        if pid in STANDARD and old and old[0]!=name:
            refs.append(old[0])
        if not name and HAN.fullmatch(wiki_zh):
            name,kind,link=wiki_zh,'公开中文译名',wp_link
        tm=next((r['team_id'] for (y,pid0),r in SQUADS.items() if pid0==pid),p.get('team_id',''))
        if not name:
            name,reference=self.trans.label(raw,TEAMS[tm]['team_name'] if tm else '')
            name=self.convert(name).replace('‧','·').replace('・','·')
            kind='音译补充' if name else '原文待核'
            link='按原文 '+raw+' 音译'+('；'+reference if reference else '')
            if p.get('player_wikipedia_link'):
                link+='；'+p['player_wikipedia_link']
        if wiki_zh and HAN.fullmatch(wiki_zh) and wiki_zh!=name:
            refs.append(wiki_zh)
        refs.extend(FAMOUS_ALIASES.get(norm(raw),'').split('；'))
        refs.extend(alias.replace(';','；').split('；'))
        aliases='；'.join(dict.fromkeys(r.strip() for r in refs if r.strip() and r.strip()!=name and (HAN.fullmatch(r.strip()) or r.strip()=='C罗')))
        evidence=('两处使用同一简体写法' if wiki_zh and wiki_zh==name and (pid in STANDARD or old) else
                  '不同译法已列别名' if wiki_zh and wiki_zh!=name and (pid in STANDARD or old) else
                  '已核原文与语言链接' if wiki_zh and name==wiki_zh else '已核原文与音译依据')
        self.reviews[pid]={'球员编号':pid,'球员原文名':raw,'球员中文名':name,'名称映射状态':kind,
            '译名证据':link,'公开对照名':wiki_zh,'公开对照链接':wp_link,'维基数据编号':qid,'复核说明':evidence}
        d=BIRTH_DATE_EVIDENCE.get(pid)
        return {'球员编号':pid if ':' in pid else f'fjwc:{pid}','球员原文名':raw,'球员中文名':name,'球员别名':aliases,
                '球员名称状态':kind,'球员译名依据':link,'球员出生日期':d[0] if d else scalar(p.get('birth_date')),
                **({'国际足联档案出生日期':d[1],'出生日期说明':d[2],'出生日期证据':d[3]} if d else {}),
                '球员来源编号':pid if ':' in pid else f'fjelstul:{pid}'}
