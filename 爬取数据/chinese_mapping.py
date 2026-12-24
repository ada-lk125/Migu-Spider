"""Build evidence-based Chinese labels and season-scoped alias records."""

from __future__ import annotations

import argparse
import html
import json
import re
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from backfill import LEAGUE_NAMES
from chinese_sources import wiki_pages, wikidata_values
from final_review import prepare_baseline
from historical_stats import History, attach_openplay, club_lookup, name_key, official_history, openplay_history
from metrics import COUNTRIES, read_wyscout_matches, source_name, wyscout_clubs
from name_transliteration import simplify
from sources import CACHE, ROOT, SourceError, Sources, csv_rows


TEAM_TITLES = {
    "Arsenal":"Arsenal F.C.", "Bournemouth":"AFC Bournemouth", "Wimbledon":"Wimbledon F.C.",
    "Athletic Club":"Athletic Bilbao", "Barcelona":"FC Barcelona", "Celta de Vigo":"RC Celta de Vigo",
    "Eibar":"SD Eibar", "Espanyol":"RCD Espanyol", "Getafe":"Getafe CF", "Girona":"Girona FC",
    "Las Palmas":"UD Las Palmas", "Leganés":"CD Leganés", "Levante":"Levante UD", "Málaga":"Málaga CF",
    "Sevilla":"Sevilla FC", "Valencia":"Valencia CF", "Villarreal":"Villarreal CF",
    "Atalanta":"Atalanta BC", "Benevento":"Benevento Calcio", "Bologna":"Bologna FC 1909",
    "Cagliari":"Cagliari Calcio", "Chievo":"AC ChievoVerona", "Crotone":"FC Crotone", "Fiorentina":"ACF Fiorentina",
    "Genoa":"Genoa CFC", "Hellas Verona":"Hellas Verona FC", "Internazionale":"Inter Milan", "Juventus":"Juventus FC",
    "Lazio":"SS Lazio", "Milan":"AC Milan", "Napoli":"SSC Napoli", "Roma":"AS Roma", "SPAL":"SPAL",
    "Sampdoria":"UC Sampdoria", "Sassuolo":"US Sassuolo Calcio", "Torino":"Torino FC", "Udinese":"Udinese Calcio",
    "Augsburg":"FC Augsburg", "Bayern München":"FC Bayern Munich", "Borussia M'gladbach":"Borussia Mönchengladbach",
    "Freiburg":"SC Freiburg", "Hoffenheim":"TSG 1899 Hoffenheim", "Köln":"1. FC Köln", "Mainz 05":"1. FSV Mainz 05",
    "Schalke 04":"FC Schalke 04", "Stuttgart":"VfB Stuttgart", "Wolfsburg":"VfL Wolfsburg",
    "Angers":"Angers SCO", "Bordeaux":"FC Girondins de Bordeaux", "Caen":"Stade Malherbe Caen",
    "Dijon":"Dijon FCO", "Guingamp":"En Avant Guingamp", "Lille":"Lille OSC", "Metz":"FC Metz", "Monaco":"AS Monaco FC",
    "Montpellier":"Montpellier HSC", "Nantes":"FC Nantes", "Nice":"OGC Nice", "Olympique Lyonnais":"Olympique Lyonnais",
    "Olympique Marseille":"Olympique de Marseille", "PSG":"Paris Saint-Germain FC", "Rennes":"Stade Rennais FC",
    "Saint-Étienne":"AS Saint-Étienne", "Strasbourg":"RC Strasbourg Alsace", "Toulouse":"Toulouse FC", "Troyes":"Troyes AC",
}
TEAM_ALIASES_ZH = {
    "Manchester City": ("曼城",), "Manchester United": ("曼联",), "Tottenham Hotspur": ("热刺",),
    "Sheffield United": ("谢菲联", "谢菲尔德联"), "Sheffield Wednesday": ("谢周三", "谢菲尔德星期三"),
    "Wimbledon": ("温布尔登", "温布顿"), "Wolverhampton Wanderers": ("狼队",),
    "West Bromwich Albion": ("西布朗", "西布罗姆维奇"), "Queens Park Rangers": ("女王公园巡游者", "女王公园流浪者"),
    "Brighton & Hove Albion": ("布莱顿",), "Newcastle United": ("纽卡斯尔联", "纽卡斯尔"),
    "West Ham United": ("西汉姆联",), "Leicester City": ("莱斯特城",), "Aston Villa": ("维拉",),
    "Bournemouth": ("伯恩茅斯",), "Swansea City": ("斯旺西城", "斯旺西"),
    "Barcelona": ("巴塞罗那", "巴萨"), "Real Madrid": ("皇家马德里", "皇马"),
    "Atlético Madrid": ("马德里竞技", "马竞"), "Athletic Club": ("毕尔巴鄂竞技",),
    "Internazionale": ("国际米兰", "国米"), "Milan": ("AC米兰",), "Juventus": ("尤文图斯", "尤文"),
    "Bayern München": ("拜仁慕尼黑", "拜仁"), "Borussia Dortmund": ("多特蒙德", "多特"),
    "Hannover 96": ("汉诺威", "汉诺威96"),
    "PSG": ("巴黎圣日耳曼", "大巴黎"), "Olympique Lyonnais": ("里昂",), "Olympique Marseille": ("马赛",),
}
CANONICAL_PREFER = {
    "Manchester City": "曼彻斯特城", "Manchester United": "曼彻斯特联", "Tottenham Hotspur": "托特纳姆热刺",
    "Sheffield United": "谢菲尔德联", "Sheffield Wednesday": "谢菲尔德星期三", "Wimbledon": "温布尔登",
    "Bayern München": "拜仁慕尼黑", "Internazionale": "国际米兰", "PSG": "巴黎圣日耳曼",
}
VERIFIED_CLUB_LABELS = {
    "Espanyol": ("西班牙人", "https://sports.cctv.com/2020/07/03/ARTIPwXavHXLuFv1Fi4hCa8X200703.shtml"),
    "Genoa": ("热那亚", "https://sports.cctv.com/2018/11/12/ARTIxvG46yH3RqC8GsXTxmKG181112.shtml"),
    "Mainz 05": ("美因茨", "https://sports.cctv.com/2018/02/01/ARTIp8i1wRzNGzbEBzyF069P180201.shtml"),
    "Sassuolo": ("萨索洛", "https://sports.cctv.com/2018/11/12/ARTIxvG46yH3RqC8GsXTxmKG181112.shtml"),
    "SPAL": ("斯帕尔", "https://sports.cctv.com/2017/10/26/ARTIbpUeWHNuTde7r8w1LKsC171026.shtml"),
}
LEAGUE_TITLES = {"EPL":"Premier League", "ESP":"La Liga", "ITA":"Serie A", "GER":"Bundesliga", "FRA":"Ligue 1"}
LEAGUE_LONG = {"EPL":"英格兰足球超级联赛", "ESP":"西班牙足球甲级联赛", "ITA":"意大利足球甲级联赛",
               "GER":"德国足球甲级联赛", "FRA":"法国足球甲级联赛"}
SINA = "https://match.sports.sina.com.cn/football/player.php?id="
UEFA_ZH = "https://www.uefa.com/MultimediaFiles/Download/OfficialDocument/uefaorg/Clublicensing/02/64/06/98/2640698_DOWNLOAD.pdf#page=130"
SPECIAL = {"opta:37096", "opta:172780", "opta:118748", "opta:57328", "opta:85971", "opta:132015"}
RONALDO_ALIAS = "https://www.news.cn/sports/20260707/10bc91302eac4b70aff479b7580ef452/c.html"
XANDE_ROSTER = "https://s.jihai8.com/pc/pdf/19-20%E8%B5%9B%E5%AD%A3%E8%8B%B1%E8%B6%85%E5%89%8D%E7%9E%BB.pdf#page=57"


def team_title(league, name):
    return TEAM_TITLES.get(name, name + " F.C." if league == "EPL" else name)


def baseline_data(folder):
    groups = defaultdict(list)
    for row in csv_rows(folder / "球队积分榜.csv"):
        groups[row["league"], row["season"]].append(row)
    history = History(Sources(offline=True))
    archive = openplay_history(history, groups)
    official_history(history, groups, archive)
    for key, result in archive.items():
        if key[0] != "EPL":
            attach_openplay(history, *key, groups[key], result)
    older_players = {row["entity_id"]: row for row in csv_rows(folder / "待复核球员统计榜.csv")}
    raw_footy = {row["id"]: row for row in history.sources.footystats_pages("league-players")}
    raw_wys = {row["wyId"]: row for row in json.loads(history.sources.wyscout_file("players.json").read_bytes())}
    for pid, stat in older_players.items():
        source, sid = pid.split(":", 1)
        birth = ""
        if source == "footystats":
            stamp = raw_footy[int(sid)].get("birthday")
            if type(stamp) is int and stamp != 0:
                birth = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
        if source == "wyscout":
            birth = raw_wys[int(sid)].get("birthDate", "")
        history.record_player(pid, stat["entity"], stat["league"], stat["season"],
                              tuple(filter(None, stat["team_ids"].split(";"))), birth, full=stat["full_name"])
    attach_archive_birth_dates(groups, history, raw_wys)
    return groups, history


def attach_archive_birth_dates(groups, history, raw_wys):
    """Use independently joined lineup names and clubs to identify Openplay players."""
    season = "2017/2018"
    for league in COUNTRIES:
        if league == "EPL":
            continue
        find = club_lookup(groups[league, season])
        _, _, tally, roster = read_wyscout_matches(history.sources, league)
        team_ids = {wid: find(name)["team_id"] for wid, name in wyscout_clubs(history.sources, tally).items()}
        by_name = defaultdict(set)
        for wid in roster.keys() & raw_wys.keys():
            bio = raw_wys[wid]
            first = source_name(bio["firstName"]).split()
            last = source_name(bio["lastName"]).split()
            variants = {source_name(bio["shortName"]), " ".join(first + last)}
            if first and last:
                variants.add(f"{first[0]} {last[0]}")
            for name in variants:
                if name:
                    by_name[name_key(name)].add(wid)
        for (l, s, pid), clubs in history.memberships.items():
            if (l, s) != (league, season) or not pid.startswith("openplay:"):
                continue
            person = history.players[pid]
            name = person["name"]
            candidates = [wid for wid in by_name[name_key(name)] if clubs & {team_ids[t] for t in roster[wid]}]
            if len(candidates) != 1:
                continue
            wid = candidates[0]
            birth = raw_wys[wid].get("birthDate", "")
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", birth or ""):
                person["birth"] = birth
                person["lineup_id"] = f"wyscout:{wid}"


@dataclass
class Localized:
    records: list
    checks: list
    aliases: list
    receipts: dict


def sina_sample(history, offline, supplement=()):
    top = {row["entity_id"] for row in history.audit.ranks if row["league"] == "EPL" and row["rank"] <= 5
           and row["metric"].startswith("player_") and row["entity_id"].startswith("opta:")}
    strata = defaultdict(set)
    for league, season, pid in history.memberships:
        if league == "EPL" and pid.startswith("opta:"):
            strata[season].add(pid)
    sample = {pid for ids in strata.values() for pid in sorted(ids, key=lambda x: (int(x.split(":")[1])*2654435761)%2**32)[:3]}

    def get(pid):
        url = SINA + pid.split(":")[1]
        s = Sources(offline=offline)
        try:
            raw = s.fetch(f"扩展/sina/{pid.split(':')[1]}.html", url).read_bytes()
        except SourceError:
            return pid, {"url":url}, {}
        fields = {}
        for encoding in ("utf-8", "gb18030"):
            text = raw.decode(encoding, errors="replace")
            for label, value in re.findall(r"(中文名称|英文全称|生日)\s*[:：]</dt>\s*<dd>([^<]*)</dd>", text):
                fields[label] = html.unescape(value).strip()
            if "中文名称" in fields:
                break
        cohort = "榜单前五" if pid in top else "重点个案" if pid in SPECIAL else "赛季固定种子" if pid in sample else "中文名补查"
        return pid, {"url":url, "stratum":cohort,
                     "name":fields.get("中文名称", "").replace("-", "·"), "raw":fields.get("英文全称", ""),
                     "birth":fields.get("生日", "")}, s.receipts

    evidence, receipts = {}, {}
    candidates = top | sample | SPECIAL | set(supplement)
    if offline:
        candidates.update(f"opta:{path.stem}" for path in (CACHE / "扩展/sina").glob("*.html"))
    with ThreadPoolExecutor(max_workers=5) as pool:
        for pid, item, provenance in pool.map(get, sorted(candidates & history.players.keys())):
            evidence[pid] = item
            receipts.update(provenance)
    return evidence, receipts


def collect_name_evidence(groups, history, offline):
    titles = set(LEAGUE_TITLES.values())
    titles.update(team_title(league, row["team"]) for (league, _), rows in groups.items() for row in rows)
    titles.update(person["full"] for person in history.players.values() if person["full"])
    titles.update(person["name"] for person in history.players.values()
                  if person["name"] and not re.match(r"^[A-Za-z]\.", person["name"]))
    pages, receipts = wiki_pages(titles, offline)
    opts = CACHE / "扩展/pilot/optaz.json"
    opt_url = opts.with_suffix(".url").read_text()
    data = json.loads(history.sources.fetch("扩展/pilot/optaz.json", opt_url, validator=json.loads).read_bytes())
    opt_ids = defaultdict(set)
    for row in data["results"]["bindings"]:
        opt_ids["opta:"+row["opt"]["value"].removeprefix("p")].add(row["person"]["value"].rsplit("/", 1)[1])
    qids = {page.get("pageprops", {}).get("wikibase_item") for page in pages.values() if page.get("langlinks")}
    qids |= {q for eid in history.players for q in opt_ids[eid]}
    qids = {q for q in qids if q and re.fullmatch(r"Q[0-9]+", q)}
    values, receipts2 = wikidata_values(qids, offline)
    receipts.update(receipts2)
    return pages, values, opt_ids, receipts


def build_localized(groups, history, evidence, editorial):
    pages, raw_claims, opt_ids, receipts = evidence
    convert = simplify()
    claims = defaultdict(lambda: defaultdict(set))
    for entry in raw_claims:
        qid = entry["person"]["value"].rsplit("/", 1)[-1]
        kind, value = entry["kind"]["value"], entry["value"]
        key = value.get("xml:lang", kind) if kind == "label" else kind
        text = value["value"]
        claims[qid][key].add(text.rsplit("/", 1)[-1] if kind == "club" else text[:10] if kind == "birth" else text)

    def id_for(title):
        page = pages.get(title, {})
        data = page.get("pageprops", {})
        if "disambiguation" in data or page.get("missing"):
            return ""
        return data.get("wikibase_item", "")

    def chinese_labels(qid, page):
        variants = []
        for lang in ("zh-cn", "zh-hans", "zh", "zh-hant", "zh-tw", "zh-hk"):
            variants.extend(sorted(claims[qid][lang]))
        variants.extend(x["title"] for x in page.get("langlinks", []))
        return list(dict.fromkeys(convert(re.sub(r"\s*[（(][^）)]*[）)]$", "", name)).strip()
                                  for name in variants if re.search(r"[\u3400-\u9fff]", name)))

    def evidence_url(qid, page):
        zh = page.get("langlinks", [{}])[0].get("title", "")
        first = f"https://www.wikidata.org/wiki/{qid}" if qid else ""
        return " | ".join(x for x in (first, f"https://zh.wikipedia.org/wiki/{quote(zh.replace(' ', '_'))}" if zh else "") if x)

    records, checks, aliases = [], [], []
    team_qids = {}
    teams = {}
    for (league, season), clubs in groups.items():
        for club in clubs:
            tid, name = club["team_id"], club["team"]
            title = team_title(league, name)
            page = pages.get(title, {})
            qid = id_for(title)
            if qid:
                team_qids[tid] = qid
            teams[league, season, tid] = (name, page, qid)

    def save(subject, ident, league, season, raw, qid, zh, names, club_ids, status, reason, link, source_ids=()):
        project_id = f"wikidata:{qid}" if qid and status == "已确认" else ident
        codes = ";".join(sorted(set(source_ids) | {ident}))
        alternatives = sorted({name for name in names if name and name != zh})
        records.append(dict(subject=subject, entity_id=ident, project_entity_id=project_id, source_ids=codes,
                            original_name=raw, chinese_name=zh, aliases="|".join(alternatives), league=league, season=season,
                            team_ids=";".join(sorted(club_ids)), evidence=link, status=status, internal_id="", internal_status="待匹配"))
        if status == "已确认":
            for name in sorted(set(alternatives) | {zh}):
                aliases.append(dict(subject=subject, entity_id=ident, project_entity_id=project_id, alias=name, league=league, season=season))
        checks.append(dict(subject=subject, entity_id=ident, league=league, season=season, original_name=raw,
                           chinese_name=zh, candidate_id=qid, status=status, resolution=reason, evidence=link))

    for league, season in groups:
        name, title = LEAGUE_NAMES[league], LEAGUE_TITLES[league]
        qid, page = id_for(title), pages.get(title, {})
        save("league", league, league, season, title, qid, name, (title, LEAGUE_LONG[league]), (), "已确认",
             "交付联赛代码及公开联赛条目", evidence_url(qid, page))

    for (league, season, tid), (name, page, qid) in teams.items():
        variants = chinese_labels(qid, page) if qid else []
        short = [re.sub(r"(?:足球俱乐部|足球会|足球队|足协|俱乐部)$", "", x).strip() for x in variants]
        reviewed, review_link = VERIFIED_CLUB_LABELS.get(name, ("", ""))
        zh = reviewed or CANONICAL_PREFER.get(name) or (short[0] if short else "")
        confirmed = bool(qid and re.search(r"[\u3400-\u9fff]", zh) and variants
                         and (name != "Wimbledon" or page.get("title") == "Wimbledon F.C."))
        names = variants + (short if not reviewed else []) + list(TEAM_ALIASES_ZH.get(name, ())) + [name, page.get("title", "")]
        link = evidence_url(qid, page)
        reason = "逐队对照赛季名单、英语俱乐部条目和中文词条" if confirmed else "缺可核验的中文俱乐部条目"
        if review_link:
            link += " | " + review_link
            reason += "，中文显示名经央视体育报道复核"
        if name == "Mainz 05":
            names.append("美因茨05")
        if name in {"Manchester City", "Manchester United", "Tottenham Hotspur", "Bayern München", "Internazionale", "Milan", "PSG", "Real Madrid", "Barcelona"}:
            link += " | " + UEFA_ZH
        if name == "Wimbledon":
            link += " | https://www.uefa.com/under19/news/0257-0de65e7e0770-5e702701c064-1000--olsen-return-lifts-norway-u19s/ | https://www.uefa.com/nationalassociations/teams/2601406--afc-wimbledon/"
        save("team", tid, league, season, name, qid, zh if confirmed else "", names if confirmed else (), (),
             "已确认" if confirmed else "待核", reason,
             link, history.team_ids[league, season, tid])

    player_clubs = defaultdict(set)
    for (_, _, pid), club_ids in history.memberships.items():
        player_clubs[pid].update(team_qids[tid] for tid in club_ids if tid in team_qids)
    person_options = {}
    for pid, info in history.players.items():
        candidates = defaultdict(dict)
        for title in (info["full"], info["name"]):
            qid = id_for(title)
            if qid:
                candidates[qid] = pages[title]
        for qid in opt_ids[pid]:
            candidates.setdefault(qid, {})
        valid = []
        for qid, page in candidates.items():
            birth, clubset = claims[qid]["birth"], claims[qid]["club"]
            options = chinese_labels(qid, page)
            linked_clubs = player_clubs[pid]
            stable = qid in opt_ids[pid]
            exact_date = bool(info["birth"] and birth == {info["birth"]})
            near_year = bool(not pid.startswith("openplay:") and info["year"] and len(birth) == 1 and
                             abs(int(next(iter(birth))[:4])-info["year"]) <= 1)
            if options and (exact_date or (stable and (not birth or not info["birth"])) or (near_year and clubset & linked_clubs)):
                valid.append((qid, page, options, "出生日期一致" if exact_date else "Opta 稳定 ID 一致" if stable else "估计出生年、姓名及效力俱乐部交叉一致"))
        person_options[pid] = valid

    cross_ids = defaultdict(set)
    for pid, valid in person_options.items():
        if len(valid) == 1:
            cross_ids[valid[0][0]].add(pid)
            if lineup := history.players[pid].get("lineup_id"):
                cross_ids[valid[0][0]].add(lineup)
    for (league, season, pid), club_ids in sorted(history.memberships.items()):
        info, valid = history.players[pid], person_options[pid]
        secondary = editorial.get(pid, {})
        source_name_zh = secondary.get("name", "")
        editorial_verified = bool(re.search(r"[\u3400-\u9fff]", source_name_zh) and info["birth"] and
                                  info["birth"] == secondary.get("birth") and name_key(info["name"]) == name_key(secondary.get("raw", "")))
        if len(valid) != 1:
            if not valid and editorial_verified:
                variants = {source_name_zh, source_name_zh.rsplit("·", 1)[-1], info["name"]}
                link = secondary["url"]
                if pid == "opta:209925" and info["birth"] == "1997-03-16":
                    source_name_zh = "桑德·席尔瓦"
                    link += " | " + XANDE_ROSTER
                save("player", pid, league, season, info["name"], "", source_name_zh, variants, club_ids, "已确认",
                     "新浪专业资料与源英文全名及出生日期一致", link)
                continue
            take = "存在多个受支持的身份候选" if len(valid) > 1 else "中文资料、出生日期或俱乐部证据不足"
            save("player", pid, league, season, info["name"], "", "", (), club_ids, "待核", take, "")
            continue
        qid, page, options, reason = valid[0]
        aliases_for_name = set(options) | {info["name"], info["full"], page.get("title", "")}
        for name in options:
            surname = name.rsplit("·", 1)[-1]
            if len(surname) >= 2:
                aliases_for_name.add(surname)
        link = evidence_url(qid, page)
        if info.get("lineup_id"):
            link += " | https://doi.org/10.6084/m9.figshare.c.4415000.v2"
            reason += "，逐季核对 Wyscout 与 WhoScored 球员名、俱乐部和出场名单"
        if editorial_verified:
            aliases_for_name.update((source_name_zh, source_name_zh.rsplit("·", 1)[-1]))
            link += " | " + secondary["url"]
        if qid == "Q11571":
            aliases_for_name.add("C罗")
            link += " | " + RONALDO_ALIAS
        save("player", pid, league, season, info["name"], qid, options[0], aliases_for_name, club_ids,
             "已确认", reason, link, cross_ids[qid])
    return Localized(records, checks, aliases, receipts)


def run_collection(base, args):
    groups, history = baseline_data(base)
    if args.collect:
        pages, values, _, receipts = collect_name_evidence(groups, history, offline=False)
        print(f"{len(pages)} researched titles, {len(values)} Wikidata statements, {len(receipts)} snapshots")
    if args.collect_sina:
        names, receipts = sina_sample(history, offline=False)
        print(f"{len(names)} players requested, {len(receipts)} snapshots")
    if args.collect_sina_supplement:
        evidence = collect_name_evidence(groups, history, offline=True)
        old, _ = sina_sample(history, offline=True)
        mapping = build_localized(groups, history, evidence, old)
        candidates = {r["entity_id"] for r in mapping.records if r["subject"] == "player" and r["status"] == "待核"
                      and r["entity_id"].startswith("opta:") and r["season"] in {"2018/2019", "2017/2018"}}
        print(f"Supplement requests for {len(candidates)} unmapped Opta profiles in the two most recent seasons", flush=True)
        names, receipts = sina_sample(history, offline=False, supplement=candidates)
        print(f"{len(names)} players requested, {len(receipts)} snapshots")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--collect-sina", action="store_true")
    parser.add_argument("--collect-sina-supplement", action="store_true")
    parser.add_argument("--base", type=Path)
    args = parser.parse_args()
    if args.base is not None:
        run_collection(args.base, args)
    else:
        with tempfile.TemporaryDirectory(prefix=".foundation-", dir=CACHE) as work:
            run_collection(prepare_baseline(Path(work)), args)
