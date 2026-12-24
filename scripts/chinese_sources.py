"""Collect Chinese labels and cross-check player identities using stable public IDs."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from urllib.parse import urlencode

from historical_sources import source_json
from sources import SourceError, Sources

WIKI = "https://en.wikipedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"


def batches(items, width):
    items = sorted(set(items))
    return [items[i:i+width] for i in range(0, len(items), width)]


def wiki_pages(titles, offline=False, allow_missing=False):
    def get(group):
        query = urlencode({"action": "query", "format": "json", "formatversion": 2, "redirects": 1,
                           "titles": "|".join(group), "prop": "pageprops|langlinks", "lllang": "zh", "lllimit": "max"})
        url = f"{WIKI}?{query}"
        sources = Sources(offline=offline)
        path = f"扩展/wikimedia/pages-{sha256(query.encode()).hexdigest()[:18]}.json"
        try:
            data = source_json(sources, path, url)["query"]
        except SourceError:
            if not allow_missing:
                raise
            return {}, {}
        aliases = {x["from"]: x["to"] for key in ("normalized", "redirects") for x in data.get(key, [])}
        pages = {r["title"]: r for r in data["pages"]}
        matched = {}
        for name in group:
            target = name
            seen = set()
            while target in aliases and target not in seen:
                seen.add(target)
                target = aliases[target]
            if target in pages:
                matched[name] = pages[target]
        return matched, sources.receipts

    pages, receipts = {}, {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for found, provenance in pool.map(get, batches(titles, 40)):
            pages.update(found)
            receipts.update(provenance)
    return pages, receipts


def wikidata_values(ids, offline=False):
    def get(group):
        query = urlencode({"action":"wbgetentities", "format":"json", "ids":"|".join(group), "props":"labels|claims",
                           "languages":"zh|zh-cn|zh-hans|zh-hant|zh-hk|zh-tw|en"})
        url = f"{WIKIDATA}?{query}"
        sources = Sources(offline=offline)
        path = f"扩展/wikimedia/profiles-{sha256(query.encode()).hexdigest()[:18]}.json"
        rows = []
        try:
            data = source_json(sources, path, url)["entities"]
        except SourceError as exc:
            print(f"Wikidata batch {group[0]}..{group[-1]} unavailable: {str(exc).split(' for https:')[0]}", flush=True)
            return rows, {}
        for qid in data:
            entity = {"value":qid}
            profile = data[qid]
            for lang, label in profile.get("labels", {}).items():
                rows.append({"person":entity, "kind":{"value":"label"}, "value":{"value":label["value"],"xml:lang":lang}})
            for prop, kind in (("P569", "birth"), ("P54", "club"), ("P8736", "opta")):
                claims = [claim for claim in profile.get("claims", {}).get(prop, []) if claim.get("rank") != "deprecated"]
                if kind != "club" and any(claim.get("rank") == "preferred" for claim in claims):
                    claims = [claim for claim in claims if claim.get("rank") == "preferred"]
                for claim in claims:
                    value = claim["mainsnak"].get("datavalue", {}).get("value")
                    if not value:
                        continue
                    if kind == "birth":
                        if value.get("precision", 0) < 11:
                            continue
                        value = value["time"].lstrip("+")
                    elif kind == "club":
                        value = value["id"]
                    rows.append({"person":entity, "kind":{"value":kind}, "value":{"value":value}})
        return rows, sources.receipts

    values, receipts = [], {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for found, provenance in pool.map(get, batches(ids, 45)):
            values.extend(found)
            receipts.update(provenance)
    return values, receipts


def collect_worldcup_names(*, offline=False):
    from urllib.parse import unquote, urlsplit
    from 世界杯.core import RAW, fj

    ids = {r['player_id'] for t in ('goals', 'award_winners', 'squads') for r in fj(t)
           if r['tournament_id'].startswith('WC-') and int(r['tournament_id'][3:]) <= 2018
           and (t != 'squads' or int(r['tournament_id'][3:]) in {2018, 1990, 1986, 1974, 1970, 1962, 1958})}
    known = {r['player_id']:unquote(urlsplit(r['player_wikipedia_link']).path.split('/wiki/')[-1]).replace('_',' ')
             for r in fj('players') if r['player_id'] in ids and '/wiki/' in r['player_wikipedia_link']}
    pages, receipts = wiki_pages(list(known.values()), offline=offline, allow_missing=True)
    target = RAW / '中文百科语言链接.json'
    target.write_text(json.dumps({'resolved': {p:pages[t] for p,t in known.items() if t in pages},
        'attempted':len(known),'sources':receipts}, ensure_ascii=False, indent=2, default=str))
    return len(known), len(pages)
