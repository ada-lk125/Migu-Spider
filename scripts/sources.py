"""Pinned public sources and the documented FootyStats evaluation API."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
# Standalone commands also import the World Cup modules from the repository root.
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
CACHE = ROOT / ".cache"
EVIDENCE = ROOT / "英超" / "审核资料" / "核验证据"
FJELSTUL_REV = "ff3c37698065476e1852243685da6b756a580b9f"
OPENFOOTBALL_REV = "52b7e5f5f37b28db72dba1fdc8dbec1adae4c8d0"
GITHUB = "https://raw.githubusercontent.com"
FJELSTUL = f"{GITHUB}/jfjelstul/englishfootball/{FJELSTUL_REV}/data-csv"
OPENFOOTBALL = f"{GITHUB}/footballcsv/england/{OPENFOOTBALL_REV}"
FOOTYSTATS_DOC = "https://footystats.org/api/documentations/setup-the-api"
HANDBOOK = (
    "https://resources.premierleague.pulselive.com/premierleague/document/"
    "2025/10/22/c03ebde8-8b59-4822-9f3b-bd42ed587f92/PL_Handbook_25-26_07.10.pdf"
)
WYSCOUT_URL = "https://ndownloader.figshare.com/files/14464685"
WYSCOUT_SIZE = 77_323_413
WYSCOUT_FILES = {
    "matches.zip": (14464622, "51d80beb17480919f69a53a0152c2d71"),
    "players.json": (15073721, "f28ddf6326281efeda6488b2169f5609"),
    "teams.json": (15073697, "1381ff9449f21105090729cf0e086b5b"),
    "tags.csv": (21385239, "e7acb14918d00e40c80a898b1da8fc39"),
}
LEADERBOARD_ENTITIES = {"球队积分榜.csv": "球队", "球队统计榜.csv": "球队", "球员统计榜.csv": "球员"}
SPANISH_ATTACHMENTS = {name: f"西甲{name}" for name in (*LEADERBOARD_ENTITIES, "验收报告.md")}
ITALIAN_ATTACHMENTS = {name: f"意甲{name}" for name in (*LEADERBOARD_ENTITIES, "验收报告.md")}
ITALIAN_ROSTER = "意甲重点球员名单.csv"
ITALIAN_REVIEW = "意甲球员入库复核.csv"
ITALIAN_SCOPE = "意甲入库榜单范围.csv"
ITALIAN_EVIDENCE = "意甲入库来源快照.zip"
GERMAN_ATTACHMENTS = {name: f"德甲{name}" for name in (*LEADERBOARD_ENTITIES, "验收报告.md")}
GERMAN_ROSTER = "德甲重点球员名单.csv"
GERMAN_REVIEW = "德甲球员入库复核.csv"
GERMAN_SCOPE = "德甲入库榜单范围.csv"
GERMAN_EVIDENCE = "德甲入库来源快照.zip"
FRENCH_ATTACHMENTS = {name: f"法甲{name}" for name in (*LEADERBOARD_ENTITIES, "验收报告.md")}
FRENCH_ROSTER = "法甲重点球员名单.csv"
FRENCH_REVIEW = "法甲球员入库复核.csv"
FRENCH_SCOPE = "法甲入库榜单范围.csv"
FRENCH_EVIDENCE = "法甲入库来源快照.zip"
SPANISH_ROSTER = "西甲重点球员名单.csv"
SPANISH_INTAKE_REVIEW = "西甲球员入库复核.csv"
SPANISH_INTAKE_EVIDENCE = "西甲入库来源快照.zip"
SPANISH_INTAKE_SCOPE = "西甲入库榜单范围.csv"
SPANISH_BROAD_ARCHIVE = "西甲全量复核底表.zip"
LEADERBOARD_COLUMNS = {
    "league": "联赛代码",
    "season": "赛季",
    "team_id": "球队编号",
    "team": "球队原文名",
    "position": "名次",
    "played": "比赛场次",
    "wins": "胜场",
    "draws": "平场",
    "losses": "负场",
    "goals_for": "进球数",
    "goals_against": "失球数",
    "goal_difference": "净胜球",
    "points": "积分",
    "point_adjustment": "积分调整值",
    "raw_points": "场上积分",
    "source": "数据来源",
    "reference": "对照来源",
    "scope": "实际覆盖范围",
    "birth_date": "球员出生日期",
    "english_name": "英文写法",
    "stage": "赛事阶段",
    "outcome": "赛季结果",
    "match_count": "取数场次",
    "internal_team_id": "内部球队编号",
    "metric": "统计指标代码",
    "metric_name": "统计指标",
    "rank": "名次",
    "value": "统计值",
    "unit": "单位",
    "team_ids": "归属球队编号",
    "source_entity_id": "数据源实体编号",
    "internal_entity_id": "内部实体编号",
    "status": "数据核验状态",
    "method": "统计方法",
    "fixture_average": "场均值",
    "league_name_zh": "联赛中文名",
    "team_name_zh": "球队中文名",
    "team_aliases": "球队别名",
    "player_name_zh": "球员中文名",
    "player_aliases": "球员别名",
    "name_original": "映射原文名",
    "name_project_id": "映射项目实体编号",
    "name_source_ids": "映射来源实体编号",
    "name_team_ids": "映射归属球队编号",
    "name_status": "名称映射状态",
    "name_evidence": "名称映射证据",
    "name_internal_status": "内部编号匹配状态",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_csv(path, fields, rows, *, extrasaction="raise"):
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction=extrasaction)
        writer.writeheader()
        writer.writerows(rows)


def write_compact_csv(path, rows, preferred=()):
    keys=dict.fromkeys(preferred)
    filled=set()
    for row in rows:
        keys.update(dict.fromkeys(row))
        filled.update(k for k,v in row.items() if v is not None and v!='')
    keep=[k for k in keys if k in filled]
    write_csv(path, keep, rows, extrasaction="ignore")


def now():
    return datetime.now(ZoneInfo("Asia/Shanghai"))


def leaderboard_columns(filename):
    if filename == "球队积分榜.csv":
        return {key: value for key, value in LEADERBOARD_COLUMNS.items() if key != "rank"}
    entity = LEADERBOARD_ENTITIES[filename]
    return {**{key: value for key, value in LEADERBOARD_COLUMNS.items() if key not in {"position", "team_id", "team"}},
            "entity_id": f"{entity}编号", "entity": f"{entity}原文名", "full_name": f"{entity}原文全名"}


def spanish_table_path(folder, filename):
    prefixed = folder / SPANISH_ATTACHMENTS[filename]
    return prefixed if prefixed.is_file() else folder / filename


def csv_reader(stream, filename):
    for league, attachments in (("西甲", SPANISH_ATTACHMENTS), ("意甲", ITALIAN_ATTACHMENTS), ("德甲", GERMAN_ATTACHMENTS),
                                ("法甲", FRENCH_ATTACHMENTS)):
        if filename in attachments.values():
            filename = filename.removeprefix(league)
            break
    reader = csv.DictReader(stream)
    fields = reader.fieldnames
    if filename in LEADERBOARD_ENTITIES and fields and fields[0] == LEADERBOARD_COLUMNS["league"]:
        original = {label: field for field, label in leaderboard_columns(filename).items()}
        reader.fieldnames = [original[label] for label in fields]
    return reader


def csv_rows(path, *, canonical=True):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv_reader(file, path.name) if canonical else csv.DictReader(file))


class SourceError(RuntimeError):
    pass


class Sources:
    def __init__(self, cache=CACHE, offline=False):
        self.cache = cache
        self.offline = offline
        self.receipts = {}

    def fetch(self, relative, url, *, expected_md5=None, byte_range=None, validator=None):
        path = self.cache / relative
        if not path.exists():
            if self.offline:
                raise SourceError(f"offline cache missing: {relative}")
            self._download(path, url, expected_md5, byte_range, validator)
        content = path.read_bytes()
        self._verify(content, expected_md5, byte_range, validator)
        self.receipts[str(relative)] = {
            "file": str(relative),
            "source_url": url,
            "http_range": f"{byte_range[0]}-{byte_range[1]}" if byte_range else "",
            "sha256": hashlib.sha256(content).hexdigest(),
            "bytes": len(content),
            "cached_at": datetime.fromtimestamp(path.stat().st_mtime, ZoneInfo("Asia/Shanghai")).isoformat(),
        }
        return path

    @staticmethod
    def _verify(content, expected_md5, byte_range, validator):
        if not content:
            raise SourceError("empty download")
        if expected_md5 and hashlib.md5(content).hexdigest() != expected_md5:
            raise SourceError("archive checksum mismatch")
        if byte_range and len(content) != byte_range[1] - byte_range[0] + 1:
            raise SourceError("downloaded byte range has unexpected length")
        if validator:
            validator(content)

    def _download(self, path, url, expected_md5, byte_range, validator):
        headers = {"User-Agent": "MiguHistoricalSportsData/1.0", "Accept-Encoding": "gzip"}
        if byte_range:
            headers.update({"Range": f"bytes={byte_range[0]}-{byte_range[1]}", "Accept-Encoding": "identity"})
        request = urllib.request.Request(url, headers=headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=35) as response:
                    if byte_range and response.headers.get("Content-Range") != (
                        f"bytes {byte_range[0]}-{byte_range[1]}/{WYSCOUT_SIZE}"
                    ):
                        raise SourceError("server did not return the requested archive range")
                    content = response.read(32 * 1024 * 1024 + 1)
                    if len(content) > 32 * 1024 * 1024:
                        raise SourceError("download exceeds the expected source size")
                    if response.headers.get("Content-Encoding") == "gzip":
                        content = gzip.decompress(content)
                self._verify(content, expected_md5, byte_range, validator)
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
                    temp = Path(file.name)
                    file.write(content)
                try:
                    os.replace(temp, path)
                finally:
                    temp.unlink(missing_ok=True)
                if "football-data-api.com" in url:
                    time.sleep(0.4)
                return
            except urllib.error.HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise SourceError(f"HTTP {error.code} for {url}") from error
                delay = error.headers.get("Retry-After", "")
                time.sleep(min(30, int(delay)) if delay.isdecimal() else 2 ** attempt)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, SourceError) as error:
                if attempt == 2:
                    raise SourceError(f"cannot retrieve {url}: {error}") from error
                time.sleep(2 ** attempt)

    def fjelstul(self, table):
        return csv_rows(self.fetch(f"{table}.csv", f"{FJELSTUL}/{table}.csv"))

    def openfootball(self, year):
        code = f"{year}-{(year + 1) % 100:02d}"
        decade = f"{year // 10 * 10}s"
        return csv_rows(self.fetch(f"openfootball/{code}.csv", f"{OPENFOOTBALL}/{decade}/{code}/eng.1.csv"))

    def footystats(self, endpoint, page=1):
        filename = endpoint if page == 1 else f"{endpoint}-{page}"
        params = {"key": "example", "season_id": 1625, "page": page}
        if endpoint == "league-teams":
            params["include"] = "stats"
        url = "https://api.football-data-api.com/" + endpoint + "?" + urllib.parse.urlencode(params)
        path = self.fetch(f"footystats/{filename}.json", url, validator=json.loads)
        payload = json.loads(path.read_bytes())
        if payload.get("success") is not True or payload.get("pager", {}).get("current_page") != page:
            raise SourceError(f"invalid FootyStats response for {endpoint}, page {page}")
        return payload

    def footystats_pages(self, endpoint):
        first = self.footystats(endpoint)
        pager = first["pager"]
        max_page = pager["max_page"]
        if not 1 <= max_page <= 15:
            raise SourceError(f"unexpected page count for {endpoint}: {max_page}")
        contents = list(first["data"])
        for page in range(2, max_page + 1):
            current = self.footystats(endpoint, page)
            if any(current["pager"][k] != pager[k] for k in ("max_page", "total_results")):
                raise SourceError(f"pagination changed during {endpoint} collection")
            contents.extend(current["data"])
        if len(contents) != pager["total_results"] or len({row["id"] for row in contents}) != len(contents):
            raise SourceError(f"incomplete or duplicated rows in {endpoint}")
        if any(row.get("competition_id") != 1625 or row.get("season") != "2018/2019" for row in contents):
            raise SourceError(f"unexpected competition or season in {endpoint}")
        return contents

    def wyscout_file(self, name):
        file_id, checksum = WYSCOUT_FILES[name]
        return self.fetch(
            f"wyscout/wyscout-{name}",
            f"https://ndownloader.figshare.com/files/{file_id}?download=1",
            expected_md5=checksum,
        )

    def wyscout_events(self, country):
        tail_start = WYSCOUT_SIZE - 8192
        tail = self.fetch(
            "wyscout/wyscout-tail.zip", WYSCOUT_URL,
            byte_range=(tail_start, WYSCOUT_SIZE - 1),
        ).read_bytes()
        with tempfile.TemporaryFile() as sparse:
            sparse.seek(tail_start)
            sparse.write(tail)
            sparse.flush()
            with zipfile.ZipFile(sparse) as archive:
                members = sorted(archive.infolist(), key=lambda entry: entry.header_offset)
                name = f"events_{country}.json"
                index = [entry.filename for entry in members].index(name)
                start = members[index].header_offset
                stop = members[index + 1].header_offset - 1
                segment = self.fetch(
                    f"wyscout/wyscout-{country.lower()}.segment", WYSCOUT_URL + "?part=" + country.lower(),
                    byte_range=(start, stop),
                )
                sparse.seek(start)
                sparse.write(segment.read_bytes())
                sparse.flush()
                with archive.open(name) as stream:
                    yield from read_json_array(stream)


def read_json_array(stream):
    """Stream a JSON array and let ZipFile verify the member CRC at EOF."""
    decoder = json.JSONDecoder()
    buffer = ""
    expecting = "["
    with io.TextIOWrapper(stream, encoding="utf-8") as file:
        while True:
            chunk = file.read(256 * 1024)
            buffer += chunk
            cursor = 0
            while cursor < len(buffer):
                while cursor < len(buffer) and buffer[cursor].isspace():
                    cursor += 1
                if cursor == len(buffer):
                    break
                char = buffer[cursor]
                if expecting == "end":
                    raise ValueError("trailing data after JSON array")
                if expecting == "item" and char == "{":
                    try:
                        row, cursor = decoder.raw_decode(buffer, cursor)
                    except json.JSONDecodeError:
                        break
                    yield row
                    expecting = ",]"
                elif char in expecting and expecting != "item":
                    cursor += 1
                    expecting = {"[": "item", ",": "item", "]": "end"}[char]
                else:
                    raise ValueError(f"unexpected JSON array token {char!r}")
            buffer = buffer[cursor:]
            if not chunk:
                if buffer.strip() or expecting != "end":
                    raise ValueError("incomplete JSON array")
                return
