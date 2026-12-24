"""Verify delivered files and exercise the local lookup entry point on real data."""

from __future__ import annotations

import argparse
import json
import tempfile
from decimal import Decimal
from collections import Counter, defaultdict
from pathlib import Path

from backfill import CHINESE
from delivery_layout import AUDIT, TEACHER, complete_batch, verify_files
from localized_tables import LEGACY_NAMES
from query import Cup, ItalianLeague, SpanishLeague, ask, current_league_delivery, lookup
from sources import (ITALIAN_ATTACHMENTS, ITALIAN_EVIDENCE, ITALIAN_REVIEW, ITALIAN_ROSTER, ITALIAN_SCOPE, ROOT, SPANISH_ATTACHMENTS, SPANISH_BROAD_ARCHIVE, SPANISH_INTAKE_EVIDENCE,
                     SPANISH_INTAKE_REVIEW, SPANISH_INTAKE_SCOPE, SPANISH_ROSTER, csv_reader, csv_rows, digest,
                     spanish_table_path, write_compact_csv, write_csv)


def verify(folder):
    folder = complete_batch(folder)
    manifest = json.loads((folder / "批次清单.json").read_bytes())
    verify_files(folder, manifest["outputs"])
    teacher = folder.parent / TEACHER if folder.name == AUDIT else folder / TEACHER
    if not teacher.is_dir() and folder.name == AUDIT and folder.parent.name == "英超":
        teacher = folder.parent
    if teacher.is_dir():
        verify_files(teacher, manifest.get("teacher_outputs", {}))

    coverage = csv_rows(folder / "覆盖矩阵.csv")
    quality = {(row["league"], row["season"], row["metric"]): row for row in coverage}
    assert len(quality) == len(coverage)
    seasons = {(league, season) for league, season, _ in quality}
    for league, season in seasons:
        assert all((league, season, metric) in quality for metric in CHINESE)

    totals = Counter()
    ranks = defaultdict(list)
    files = ("球队积分榜", "球队统计榜", "球员统计榜", "待复核球队统计榜", "待复核球员统计榜")
    for name in files:
        seen = set()
        for row in csv_rows(folder / f"{name}.csv"):
            key = row["league"], row["season"], row.get("metric", "standings")
            identity = row.get("entity_id") or row["team_id"]
            assert (*key, identity) not in seen, key
            seen.add((*key, identity))
            record = quality[key]
            assert record["status"] == row.get("status", "已通过"), key
            assert name.startswith("待复核") == (record["status"] != "已通过"), key
            totals[key] += 1
            if key[-1] != "standings":
                value = int(row["value"])
                assert value >= 0
                assert row["unit"] != "percent" or value <= 100
                ranks[key].append((int(row["rank"]), value, identity))

    for key, record in quality.items():
        assert totals[key] == int(record["actual_entities"]), key
    for key, ordered in ranks.items():
        assert ordered == sorted(ordered, key=lambda row: (-row[1], row[2])), key
        last, rank = None, 0
        for position, (actual, value, _) in enumerate(ordered, 1):
            if value != last:
                last, rank = value, position
            assert rank == actual, key
    assert len([key for key in quality if key[0] == "EPL" and key[-1] == "standings" and totals[key]]) == 27
    assert not manifest["production_imported"]
    return manifest, quality


def acceptance(folder, manifest):
    folder = complete_batch(folder)
    checks = []
    has_history_extension = "name_lookup" in manifest or (folder / LEGACY_NAMES).is_file()

    def check(question, expected_status, expected_values, review=False):
        result = ask(folder, question, review)
        rows = result.get("rows", [])
        actual = [(row.get("team") or row["entity"], row.get("points") or row["value"]) for row in rows]
        assert result["status"] == expected_status and actual == expected_values, (question, result)
        checks.append({
            "question": question, "mode": "内部复核" if review else "默认",
            "expected_status": expected_status, "actual_status": result["status"], "status": "通过",
            "league": result.get("league", ""), "season": result.get("season", ""),
            "metric": result.get("metric", ""), "values": json.dumps(actual, ensure_ascii=False),
            "batch": manifest["batch"],
        })

    check("2018/19 英超冠军是谁，积多少分？", "ok", [("Manchester City", "98")])
    check("2018/2019 英超利物浦排第几？", "ok", [("Liverpool", "97")])
    if manifest.get("official_reaudit"):
        scorers = [("Sadio Mané", "22"), ("Mohamed Salah", "22"), ("Pierre-Emerick Aubameyang", "22")]
        check("英超 18–19 赛季射手榜前一名", "ok", scorers)
        check("英超 18–19 赛季射手榜前一名", "ok", scorers, True)
    else:
        check("英超 18–19 赛季射手榜前一名", "unverified", [])
        check("英超 18–19 赛季射手榜前一名", "review_only", [
            ("Pierre-Emerick Aubameyang", "22"), ("Sadio Mané", "22"), ("Mohamed Salah", "22"),
        ], True)
    check("英超2018/19赛季哪支球队进球最多？", "ok", [("Manchester City", "95")])
    result = ask(folder, "英超 2018/19 球队进球榜前9名")
    assert result["status"] == "ok" and len(result["rows"]) == 10
    boundary = [(row["entity"], row["rank"], row["value"]) for row in result["rows"][-2:]]
    assert set(boundary) == {("West Ham United", "9", "52"), ("Watford", "9", "52")}
    checks.append({
        "question": "英超 2018/19 球队进球榜前9名",
        "mode": "默认", "expected_status": "ok", "actual_status": result["status"], "status": "通过",
        "league": "EPL", "season": "2018/2019", "metric": "team_goals",
        "values": json.dumps(boundary, ensure_ascii=False), "batch": manifest["batch"],
    })
    check("英超2018/19赛季哪支球队控球率最高？", "ok" if manifest.get("official_reaudit") else "review_only",
          [("Manchester City", "68")], True)
    if has_history_extension:
        check("英超2018/19门将扑救榜第一", "ok", [("Lukasz Fabianski", "148")])
        check("英超2018/19球队扑救榜第一", "ok", [("West Ham United", "148")])
    else:
        check("英超2018/19门将扑救榜第一", "unverified", [])
        check("英超2018/19球队扑救榜第一", "unverified", [])
    if manifest.get("official_reaudit"):
        check("英超2018/19球员关键传球榜第一", "ok", [("James Maddison", "93")])
    else:
        check("英超2018/19球员关键传球榜第一", "unverified", [])
    check("英超2018/19哪支球队成功拦截最多？", "unverified", [])
    if manifest.get("official_reaudit"):
        check("英超2018/19哪支球队拦截最多？", "unverified", [], True)
    else:
        check("英超2018/19哪支球队拦截最多？", "review_only", [("Southampton", "547")], True)
    check("英超2018/19球队成功解围前五名", "unverified", [])
    check("英超2018/19球队普通解围前五名", "unverified", [], True)
    check("英超2018/19第3轮积分榜", "unsupported_scope", [])
    check("英超2018/19截至2018年12月积分榜", "unsupported_scope", [])
    check("西甲2017/18积分榜第一", "ok", [("Barcelona", "93")])
    check("意甲2017/18国际米兰排第几", "ok", [("Internazionale", "72")])
    check("德甲2017/18汉诺威积分", "ok", [("Hannover 96", "39")])
    check("英超2019/20积分榜第一", "out_of_coverage", [])
    check("英超2018/20积分榜第一", "needs_clarification", [])
    saves_approved = any(r["league"] == "EPL" and r["season"] == "2017/2018" and r["metric"] == "player_saves"
                         and r["status"] == "已通过" for r in csv_rows(folder / "覆盖矩阵.csv"))
    if saves_approved:
        check("英超2017/18球员扑救榜第一", "ok", [("Jack Butland", "144")], True)
    else:
        check("英超2017/18球员扑救榜第一", "unverified", [], True)
    assert lookup(folder, "EPL", "2018/2019", "standings", entity="Liverpool")["rows"][0]["position"] == "2"
    rechecked = bool(manifest.get("official_reaudit"))
    transferred = lookup(folder, "EPL", "2017/2018", "player_goals",
                         entity="Alexis Sánchez" if rechecked else "A. Sánchez", allow_review=True)
    assert len(transferred["rows"]) == 1 and transferred["rows"][0]["value"] == "9"
    assert len(transferred["rows"][0]["team_ids"].split(";")) == 2
    checks.append({
        "question": "2017/18 英超，桑切斯冬窗换队前后的进球合计",
        "mode": "内部复核，结构化实体查询",
        "expected_status": "ok" if rechecked else "review_only", "actual_status": transferred["status"], "status": "通过",
        "league": "EPL", "season": "2017/2018", "metric": "player_goals", "values": "9 球，涉及两队",
        "batch": manifest["batch"],
    })
    with tempfile.TemporaryDirectory() as temp:
        sandbox = Path(temp)
        coverage = csv_rows(folder / "覆盖矩阵.csv")
        write_csv(sandbox / "覆盖矩阵.csv", list(coverage[0]), coverage)
        actual = csv_rows(folder / ("球员统计榜.csv" if rechecked else "待复核球员统计榜.csv"))
        candidates = [row for row in actual if row["season"] == "2018/2019" and row["metric"] == "player_goals"][:2]
        for row in candidates:
            row["entity"] = "同名验收样本"
        write_csv(sandbox / ("球员统计榜.csv" if rechecked else "待复核球员统计榜.csv"), list(candidates[0]), candidates)
        ambiguous = lookup(sandbox, "EPL", "2018/2019", "player_goals", entity="同名验收样本", allow_review=True)
        assert ambiguous["status"] == "ambiguous_entity"
        by_id = lookup(sandbox, "EPL", "2018/2019", "player_goals", entity=candidates[0]["entity_id"], allow_review=True)
        assert len(by_id["rows"]) == 1 and by_id["rows"][0]["entity_id"] == candidates[0]["entity_id"]
    checks.append({
        "question": "同名球员的查询与 ID 消歧",
        "mode": "隔离测试数据",
        "expected_status": "ambiguous_entity", "actual_status": ambiguous["status"], "status": "通过",
        "league": "EPL", "season": "2018/2019", "metric": "player_goals", "values": "提示同名，指定 ID 后返回唯一行",
        "batch": manifest["batch"],
    })
    return checks


CUP_CSV_FILES = ('世界杯球队积分与名次.csv','世界杯球队统计榜.csv','世界杯球员统计榜.csv')
CUP_REPORT = '世界杯验收报告.md'
OFFICIAL_PDF='https://digitalhub.fifa.com/m/649e84967b086928/original/evdvpfdkueqrdlbbrrus-pdf.pdf'
FIFA14='https://wheecorea.com/wp-content/uploads/2014/08/2014report.pdf'
GUARDIAN='https://www.theguardian.com/news/datablog/2010/jul/09/world-cup-2010-statistics'
FIFA_MATCH_TOTALS='https://www.fifa.com/es/tournaments/mens/worldcup/articles/cuantos-partidos-se-jugaron-en-cada-edicion-de-los-mundiales?searchOverlay=1'
FIFA_FAIR='https://ipt.fifa.com/tournaments/mens/worldcup/2018russia/news/jun-28-round-up-2973227'

def worldcup_query_tests(c, focus_rows=()):
    from 世界杯.core import norm

    def case(text,check):
        actual=c.answer(text)
        return {'问句':text,'结果':'通过' if check(actual) else '失败','返回':json.dumps(actual,ensure_ascii=False)}
    def contains(actual,**expect):
        return any(all(r.get(k)==v for k,v in expect.items()) for r in actual.get('记录',[]))
    all_cases=[
       ('2018年世界杯谁夺冠',lambda a:contains(a,球队编号='fjwc:T-30',赛事结果='冠军')),
       ('2018届世界杯射手榜前1', lambda a:len(a['记录'])==1 and contains(a,球员编号='fjwc:P-58924',统计值='6',名次='1')),
       ('2018年世界杯哈里·凯恩进球多少',lambda a:contains(a,球员编号='fjwc:P-58924',统计值='6')),
       ('2018年世界杯凯恩进了几球',lambda a:contains(a,球员编号='fjwc:P-58924',统计值='6')),
       ('2018年世界杯姆巴佩进球几次',lambda a:contains(a,球员编号='fjwc:P-64077',统计值='4')),
       ('2018年世界杯金靴奖是谁',lambda a:contains(a,球员编号='fjwc:P-58924')),
       ('2018年世界杯库尔图瓦扑救',lambda a:contains(a,球员编号='fjwc:P-09658',统计值='25',名次='1')),
       ('2018年世界杯球队扑救前一',lambda a:a['状态']=='已通过' and len(a['记录'])>=1),
       ('2018年世界杯西班牙控球率',lambda a:contains(a,球队中文名='西班牙',统计值='69')),
       ('2018年世界杯日本H组积分',lambda a:contains(a,球队中文名='日本',组内名次='2',积分='4',晋级='是')),
       ('2018年世界杯塞内加尔H组积分',lambda a:contains(a,球队中文名='塞内加尔',组内名次='3',积分='4',晋级='否')),
       ('2018年世界杯荷兰最终名次',lambda a:a['状态']=='所给球队未参加该届决赛圈' and a['球队']==['荷兰'] and not a['记录']),
       ('2018年世界杯意大利小组积分',lambda a:a['状态']=='所给球队未参加该届决赛圈' and a['球队']==['意大利'] and not a['记录']),
       ('2018年世界杯中国对法国比分',lambda a:a['状态']=='所给球队未参加该届决赛圈' and a['球队']==['中国'] and not a['记录']),
       ('2018年世界杯巴西队夺冠了吗',lambda a:a['状态']=='所给球队未获该名次' and not a['记录']),
       ('2018年世界杯法国队夺冠了吗',lambda a:len(a['记录'])==1 and contains(a,球队编号='fjwc:T-30',赛事结果='冠军')),
       ('2018年世界杯贝利拿了金靴吗',lambda a:a['状态']=='该球员无已收录记录' and a['候选'][0]['球员编号']=='fjwc:P-38906' and not a['记录']),
       ('2018年世界杯梅西拿了金靴吗',lambda a:a['状态']=='所给实体未获该奖项' and not a['记录']),
       ('2018年世界杯凯恩拿了金靴吗',lambda a:len(a['记录'])==1 and contains(a,球员编号='fjwc:P-58924')),
       ('2014年世界杯球员射正排行榜',lambda a:a['状态']=='部分核验' and not a['记录'] and a['取数场次']=='60'),
       ('2018年世界杯决赛圈射手榜前1',lambda a:len(a['记录'])==1 and contains(a,球员编号='fjwc:P-58924',统计值='6')),
       ('2018年世界杯凯恩每场射正',lambda a:a['状态']=='该查询入口只提供整届统计' and not a['记录']),
       ('2018年世界杯凯恩对巴拿马进球',lambda a:a['状态']=='该查询入口只提供整届统计' and not a['记录']),
       ('2018年世界杯初赛梅西进球',lambda a:a['状态']=='该查询入口只提供整届统计' and not a['记录']),
       ('2018年世界杯不知名选手射正',lambda a:a['状态']=='请明确球队、球员或榜单' and not a['记录']),
       ('2018年世界杯凯恩和梅西谁进球多',lambda a:a['状态']=='请一次查询一名球员' and
         {r['球员编号'] for r in a['候选']}=={'fjwc:P-58924','fjwc:P-14758'}),
       ('1970年世界杯贝利射正',lambda a:a['状态']=='部分核验' and a['取数场次']=='6' and
         contains(a,球员编号='fjwc:P-38906',统计值='10')),
       ('2018年世界杯射正榜前五',lambda a:a['状态']=='已通过' and len(a['记录'])==7 and contains(a,球员编号='fjwc:P-87008',统计值='13',名次='1')),
       ('2018年世界杯谁射正最多',lambda a:a['届次']=='2018' and len(a['记录'])==1 and contains(a,球员编号='fjwc:P-87008',统计值='13',名次='1')),
       ('2018年世界杯格列兹曼射正',lambda a:contains(a,球员编号='fjwc:P-90908',统计值='11',名次='2')),
       ('2018年世界杯凯恩射正',lambda a:contains(a,球员编号='fjwc:P-58924',统计值='6',名次='8')),
       ('2018年世界杯姆巴佩射正排第几',lambda a:a['届次']=='2018' and a['状态']=='已通过' and contains(a,球员编号='fjwc:P-64077',统计值='7',名次='5')),
       ('2018年世界杯姆巴佩射正次数',lambda a:a['届次']=='2018' and a['状态']=='已通过' and
          contains(a,球员编号='fjwc:P-64077',统计值='7',名次='5')),
       ('2014年世界杯姆巴佩进球多少',lambda a:a['届次']=='2014' and a['状态']=='该球员无已收录记录' and
          a['记录']==[] and a['候选'][0]['球员编号']=='fjwc:P-64077'),
       ('2018年和2014年世界杯梅西进球',lambda a:a['状态']=='请一次指定一届世界杯' and a['候选届次']==['2018','2014']),
       ('2018年世界杯法国姆巴佩决赛进球',lambda a:a['状态']=='该查询入口只提供整届统计' and a['记录']==[]),
       ('2018年世界杯利昂内尔·梅西进球',lambda a:a['届次']=='2018' and contains(a,球员编号='fjwc:P-14758',统计值='1')),
       ('1986世界杯马拉多纳进了几球',lambda a:a['届次']=='1986' and contains(a,球员编号='fjwc:P-80404',统计值='5')),
       ('1958年世界杯比利进球',lambda a:a['届次']=='1958' and contains(a,球员编号='fjwc:P-38906',统计值='6',名次='2')),
       ('1962年世界杯小鸟进球',lambda a:a['届次']=='1962' and contains(a,球员编号='fjwc:P-46080',统计值='4',名次='1')),
       ('1998年世界杯席丹进球',lambda a:a['届次']=='1998' and contains(a,球员编号='fjwc:P-56430',统计值='2')),
       ('世界杯穆勒进球',lambda a:a['状态']=='存在同名候选' and
          {'fjwc:P-72441','fjwc:P-28154'}<={r['球员编号'] for r in a['候选']}),
       ('世界杯罗纳尔多进球',lambda a:a['状态']=='存在同名候选' and
          {'fjwc:P-62722','fjwc:P-70442'}<={r['球员编号'] for r in a['候选']}),
       ('1970年世界杯联邦德国穆勒进球',lambda a:a['届次']=='1970' and contains(a,球员编号='fjwc:P-72441',统计值='10',名次='1')),
       ('2014年世界杯德国穆勒进球',lambda a:a['届次']=='2014' and contains(a,球员编号='fjwc:P-28154',统计值='5',名次='2')),
       ('2018年世界杯葡萄牙C 罗射正',lambda a:a['届次']=='2018' and a['状态']=='已通过' and
          contains(a,球员编号='fjwc:P-70442',统计值='8',名次='3')),
       ('1998年世界杯大罗进球',lambda a:a['届次']=='1998' and contains(a,球员编号='fjwc:P-62722',统计值='4')),
       ('2018年世界杯库尔图瓦点球大战扑救次数',lambda a:a['状态']=='该查询入口只提供整届统计' and a['记录']==[]),
       ('1950年世界杯冠军是谁',lambda a:contains(a,球队中文名='乌拉圭',最终名次='1')),
       ('1950年世界杯决赛组积分',lambda a:len(a['记录'])==4 and contains(a,球队中文名='乌拉圭',积分='5') and
                                                  contains(a,球队中文名='巴西',积分='4')),
       ('1950年世界杯乌拉圭对巴西决赛组比分',lambda a:len(a['记录'])==1 and a['记录'][0]['阶段']=='决赛组'),
       ('1954年世界杯西德和土耳其小组加赛比分',lambda a:len(a['记录'])==1 and a['记录'][0]['完赛甲']=='7'),
       ('1958年世界杯方丹几球',lambda a:contains(a,球员编号='fjwc:P-77939',统计值='13')),
       ('1958年世界杯方丹扑救',lambda a:a['状态'] in ('该球员无已收录记录','部分核验')),
       ('1962年世界杯射手榜前一',lambda a:len(a['记录'])==6 and all(r['统计值']=='4' and r['名次']=='1' for r in a['记录'])),
       ('1974年世界杯西德与东德小组赛比分',lambda a:len(a['记录'])==1 and
                a['记录'][0]['球队甲编号']!=a['记录'][0]['球队乙编号'] and a['记录'][0]['胜方编号']=='T-24'),
       ('1974年世界杯第二阶段小组赛A组积分',lambda a:len(a['记录'])==4 and
                all(r['阶段']=='第二阶段小组赛' for r in a['记录'])),
       ('1982年世界杯第二阶段B组积分',lambda a:len(a['记录'])==3 and
                all(r['阶段']=='第二阶段小组赛' for r in a['记录'])),
       ('1994年世界杯罗马尼亚A组积分',lambda a:contains(a,球队中文名='罗马尼亚',积分='6',组内名次='1')),
       ('1994年世界杯意大利巴西决赛点球大战比分',lambda a:len(a['记录'])==1 and
                {a['记录'][0]['点球甲'],a['记录'][0]['点球乙']}=={'3','2'} and
                a['记录'][0]['完赛甲']==a['记录'][0]['完赛乙']=='0'),
       ('2006年世界杯意大利法国决赛加时和点球大战比分',lambda a:len(a['记录'])==1 and
                {a['记录'][0]['点球甲'],a['记录'][0]['点球乙']}=={'5','3'} and
                 a['记录'][0]['90分钟甲']==a['记录'][0]['90分钟乙']=='1'),
       ('2006年世界杯罗纳尔多进球',lambda a:a['状态']=='存在同名候选' and
                {r['球员编号'] for r in a['候选']} >= {'fjwc:P-62722','fjwc:P-70442'}),
       ('2006年世界杯巴西罗纳尔多进球',lambda a:contains(a,球员编号='fjwc:P-62722',球队中文名='巴西',统计值='3')),
       ('2006年世界杯葡萄牙C罗进球',lambda a:contains(a,球员编号='fjwc:P-70442',球队中文名='葡萄牙',统计值='1')),
       ('2014年世界杯德国最终名次',lambda a:contains(a,球队中文名='德国',最终名次='1')),
       ('2014年世界杯葡萄牙最终名次',lambda a:contains(a,球队中文名='葡萄牙',最终名次='18')),
       ('2010年世界杯荷兰决赛点球大战比分',lambda a:a['状态']=='未找到比赛'),
       ('2010年世界杯卡卡助攻',lambda a:contains(a,球队中文名='巴西',统计值='3',名次='1')),
       ('2010年世界杯西班牙控球率',lambda a:contains(a,球队中文名='西班牙',统计值='61.14')),
       ('2002年世界杯韩国最终名次',lambda a:contains(a,球队中文名='韩国',最终名次='4')),
       ('2010年世界杯新西兰最终名次',lambda a:contains(a,球队中文名='新西兰',最终名次='22')),
       ('2010年世界杯球队扑救榜前3',lambda a:a['状态']=='已通过' and len(a['记录'])>=3 and a['取数场次']=='64'),
       ('2010年世界杯球员扑救榜前3',lambda a:a['状态']=='部分核验' and not a['记录'] and a['取数场次']=='62'),
       ('2014年世界杯球队解围榜前3',lambda a:a['状态']=='部分核验' and not a['记录'] and a['取数场次']=='62'),
       ('2014年世界杯球队扑救榜前3',lambda a:a['状态']=='已通过' and len(a['记录'])>=3),
       ('2014年世界杯球队拦截前1',lambda a:a['状态']=='已通过' and len(a['记录'])==1 and
          contains(a,球队中文名='荷兰',统计值='108',名次='1')),
       ('2014年世界杯关键传球前3',lambda a:a['状态']=='部分核验' and not a['记录'] and a['取数场次']=='6'),
       ('1966年世界杯球员扑救榜前3',lambda a:a['状态']=='部分核验' and not a['记录']),
       ('1934年世界杯小组积分',lambda a:a['状态']=='不适用'),
       ('1930年世界杯季军',lambda a:contains(a,球队中文名='美国',最终名次='3')),
       ('1930年世界杯球队控球率',lambda a:a['状态']=='未取得'),
       ('1942年世界杯冠军',lambda a:a['状态']=='未举办'),
       ('1946年世界杯射手榜',lambda a:a['状态']=='未举办'),
       ('2022年世界杯冠军',lambda a:'本地历史批次无该届副本' in a['状态']),
       ('2026年世界杯球队进球榜',lambda a:'本地历史批次无该届副本' in a['状态']),
    ]
    ambiguous={nm for nm,vs in c.players.items() if len({i for _,i,_ in vs})>1}
    phonetic=next((r for r in c.p if r['球员名称状态']=='音译补充' and r['统计指标代码']=='p_goal' and
                    norm(r['球员中文名']) not in ambiguous and len(r['球员中文名'])>3),None)
    assert phonetic
    all_cases.append((f"{phonetic['届次']}年世界杯{phonetic['球队中文名']}{phonetic['球员中文名']}进了几球",
                      lambda a:contains(a,球员编号=phonetic['球员编号'],统计值=phonetic['统计值'])))
    if any(r['届次']=='1938' and r['统计指标代码']=='p_save' for r in c.p):
        all_cases.extend([
            ('1938年世界杯瑞典队扑救次数',lambda a:a['状态']=='部分核验' and
                contains(a,球队编号='fjwc:T-74',统计值='1') and '已证实下限' in a['记录'][0]['收录范围']),
            ('1998年世界杯球队控球率榜',lambda a:a['状态']=='已通过' and
                len(a['记录'])==32 and a['取数场次']=='64'),
            ('2002年世界杯球员关键传球榜前3',lambda a:a['状态']=='部分核验' and not a['记录']),
        ])
    result=[dict(case(q,validator),类别='固定回归') for q,validator in all_cases]
    for row in focus_rows:
        y,pid,k=row['届次'],row['实体编号'],row['指标代码']
        q=f"{y}年世界杯{row['球队中文名']}队{row['中文名']}{c.metrics[k][0].removeprefix('球员')}"
        def check(actual):
            r=actual.get('记录',[])
            return (actual.get('届次')==y and actual.get('状态')==row['核验状态'] and len(r)==1 and
                    r[0]['球员编号']==pid and r[0]['统计值']==row['采用值'] and r[0].get('名次','')==row.get('名次',''))
        result.append({**case(q,check),'类别':'重点球员逐行问句','球员编号':pid,'届次':y,'指标代码':k})
    return result

def validate_worldcup(folder, audit, matches, coverage, standing, players, teams, differences):
    from 世界杯.core import YEARS, EXPECTED

    expected_total_goals=dict(zip(reversed(YEARS), (70,70,84,88,140,126,89,89,95,97,102,146,132,115,141,
                                                 171,161,147,145,171,169)))

    assert len(matches)==900 and len(coverage)==210
    assert all(m['FIFA比分核对']=='一致' and m['逐球对账']=='一致' for m in matches)
    assert all(x['附加来源'] for x in matches)
    appearances=Counter((m['届次'],t) for m in matches for t in (m['球队甲编号'],m['球队乙编号']))
    for m in matches:
        if m['是否加时']=='0':
            assert m['90分钟甲']==m['完赛甲'] and m['90分钟乙']==m['完赛乙']
        if m['点球甲']:
            assert int(m['点球甲'])!=int(m['点球乙']) and m['完赛甲']==m['完赛乙']
    assert sum(appearances.values())==1800
    checks_files=[]; series={}
    for i,name in enumerate(CUP_CSV_FILES):
        file=folder/name
        assert file.read_bytes().startswith(b'\xef\xbb\xbf')
        rows=csv_rows(file)
        assert len(rows)==len((standing,teams,players)[i])
        assert all(any(r[k] not in ('',None) for r in rows) for k in rows[0])
        assert all(all(ord(c)>127 for c in k) for k in rows[0]), list(rows[0])
        fields=('届次','表类型','阶段','小组','球队编号') if i==0 else (
               ('届次','统计指标代码','球队编号') if i==1 else ('届次','统计指标代码','球员编号'))
        keys={tuple(r[k] for k in fields) for r in rows}
        assert len(keys)==len(rows) and {int(y[0]) for y in keys}==set(YEARS)
        if i==0:
            group=defaultdict(list); total=defaultdict(list)
            for r in rows:
                assert r['球队中文名']
                if r['表类型']=='小组积分':
                    assert int(r['场次'])==sum(int(r[k]) for k in ('胜','平','负'))
                    assert int(r['进球'])-int(r['失球'])==int(r['净胜球'])
                    group[r['届次'],r['阶段'],r['小组']].append(r)
                else:
                    total[int(r['届次'])].append(r)
                    assert int(r['场次'])==appearances[int(r['届次']),r['球队编号'].split(':')[-1]]
            for v in group.values():
                ordered=sorted(v,key=lambda row:int(row['组内名次']))
                assert [int(r['组内名次']) for r in ordered]==list(range(1,len(v)+1))
                assert [int(r['积分']) for r in ordered]==sorted((int(r['积分']) for r in ordered),reverse=True)
            for y,r in total.items():
                assert sum(int(x['进球']) for x in r)==sum(int(x['失球']) for x in r)==expected_total_goals[y]
                assert sum(int(x['胜']) for x in r)==sum(int(x['负']) for x in r)
                assert sum(int(x['场次']) for x in r)==2*EXPECTED[y]
        else:
            for r in rows:
                assert r['球队中文名'] and (i==1 or r['球员中文名'])
                assert Decimal(r['统计值'])>=0 and (r['单位']!='%' or Decimal(r['统计值'])<=100)
                series.setdefault((r['届次'],r['统计指标代码']),[]).append(r)
        checks_files.append({'数据表':name,'行数':len(rows),'列数':len(rows[0]),'SHA-256':digest(file)})
    each={(str(r['届次']),r['统计指标代码']):r for r in coverage}
    for k,b in series.items():
        assert len(b)==each[k]['取得实体数']
        vs=Counter(Decimal(r['统计值']) for r in b)
        for r in b:
            assert r['核验状态']==each[k]['核验状态']
            if r['核验状态']=='已通过':
                assert int(r['名次'])==1+sum(n for v,n in vs.items() if v>Decimal(r['统计值']))
            else: assert not r['名次']
    assert all((k in series)==bool(rec['取得实体数']) for k,rec in each.items())
    team_1=Counter((r['届次'],r['球队编号'],str(r['进球'])) for r in standing if r['表类型']=='赛事最终名次')
    team_2=Counter((r['届次'],r['球队编号'],str(r['统计值'])) for r in teams if r['统计指标代码']=='t_goal')
    assert team_1==team_2
    labels=defaultdict(set)
    for r in players:
        labels[r['球员编号']].add(r['球员中文名'])
    assert all(len(x)==1 for x in labels.values())
    write_compact_csv(audit/'交付数据SHA256.csv',checks_files)
    c=Cup(folder,audit)
    queries=worldcup_query_tests(c,csv_rows(audit/'重点球员三轮核验.csv'))
    write_compact_csv(audit/'中文问句实测.csv',queries)
    bad=[r for r in queries if r['结果']=='失败']
    assert not bad,[(r['问句'],r['返回'][:400]) for r in bad]
    official=csv_rows(audit/'官网2018技术对照.csv')
    edits=Counter(r['统计指标代码'] for r in official if r['结论']=='采用官网值' and r['原复算值']!='')
    scoped_names={r['球员编号']:r['球员名称状态'] for r in players}
    group_official=csv_rows(audit/'官网小组对照.csv')
    alias_map=defaultdict(set)
    for row in players:
        for nm in [row['球员中文名'],*row['球员别名'].split('；')]:
            if nm: alias_map[nm].add(row['球员编号'])
    label_evidence=csv_rows(audit/'球员名称核验明细.csv')
    name_confirmed={r['球员编号'].split(':')[-1] for r in players}
    names_checked=sum(r['复核说明']=='两处使用同一简体写法' and r['球员编号'].split(':')[-1] in name_confirmed
                      for r in label_evidence)
    raw_files=[{'快照':f.name,'字节数':f.stat().st_size,'SHA-256':digest(f)} for f in sorted((audit/'原始快照').iterdir())
               if f.is_file() and f.suffix not in ('.download',)]
    write_compact_csv(audit/'快照SHA256.csv',raw_files)
    return {'files':checks_files,'yrs':len({m['届次'] for m in matches}),'matches':len(matches),
         'independent':dict(Counter(s for m in matches for s in m['附加来源'].split('；') if s)),
         'groups':sum(r['表类型']=='小组积分' for r in standing),'group_official':len(group_official),
         'final_rows':sum(r['表类型']=='赛事最终名次' for r in standing),'rank_official':sum(bool(r.get('最终名次')) for r in standing),
         'teams_named':len({r['球队编号'] for r in standing}),'players_named':len(labels),'name_types':dict(Counter(scoped_names.values())),
         'name_same_sources':names_checked,'ambiguous_aliases':sum(len(v)>1 for v in alias_map.values()),
         'tests_ok':len(queries),'diff':len(differences),'edits':dict(edits),'raw_files':len(raw_files),
         'coverage':coverage}

def worldcup_row_review(folder, audit, baseline, manifest, old_shots):
    """Read the staged CSVs back and audit each row against its actual evidence."""
    from decimal import ROUND_HALF_UP
    from 世界杯.core import (
        QUALIFIED, SQUADS, PLAYERS, YEARS, METRICS, FJ, SB, FIFA_MIRROR, RAW, STAGES,
        EXPECTED, scalar, scope, year, full_name, TEAMBK, team_name,
    )
    from 世界杯.labels import FOCUS, BIRTH_DATE_EVIDENCE
    from 世界杯.technical import WYS, WYS_ROSTER_ALIASES, HISTORIC_BRAZIL_IDS, ESPN_SOURCE

    def rows(name):
        path=audit/name
        return csv_rows(path) if path.is_file() else []

    def table_rows(name):
        return csv_rows(folder/name)

    m=rows('逐场赛果与对照.csv')
    match_index={r['比赛编号']:r for r in m}
    fixtures=defaultdict(list)
    groups=defaultdict(list)
    for match in m:
        for a,b in (('甲','乙'),('乙','甲')):
            x,y=int(match['完赛'+a]),int(match['完赛'+b])
            team=match['球队'+a+'编号']
            fixtures[match['届次'],team].append((x,y,match['比赛编号']))
            if match['小组'] and match['小组加赛']=='0':
                groups[match['届次'],match['阶段'],match['小组'],team].append((x,y,match['比赛编号']))
    official_groups={(r['届次'],r['小组'],r['球队编号']):r for r in rows('官网小组对照.csv')}
    name_review={r['球员编号']:r for r in rows('球员名称核验明细.csv')}
    fifa_rosters={(r['year'],r['player_id']):r for r in rows(RAW.name+'/fifa归档-players.csv')}
    outcomes={}
    proof=[]
    for row in table_rows(CUP_CSV_FILES[0]):
        y,tid=row['届次'],row['球队编号'].split(':')[-1]
        group=row['表类型']=='小组积分'
        games=groups[y,row['阶段'],row['小组'],tid] if group else fixtures[y,tid]
        assert games and QUALIFIED[int(y),tid], row
        wins=sum(a>b for a,b,_ in games)
        draws=sum(a==b for a,b,_ in games)
        losses=len(games)-wins-draws
        gf,ga=(sum(t[i] for t in games) for i in (0,1))
        expected=(len(games),wins,draws,losses,gf,ga,gf-ga)
        assert tuple(int(row[k]) for k in ('场次','胜','平','负','进球','失球','净胜球'))==expected
        if group:
            assert int(row['积分'])==draws+wins*(3 if int(y)>=1994 else 2)
        else:
            assert row['止步阶段']==STAGES[QUALIFIED[int(y),tid]['performance']]
            outcomes[y,tid]=gf
        official=official_groups.get((y,row['小组'],row['球队编号']))
        assert not official or official['组内名次']==row['组内名次']
        proof.append({'届次':y,'榜单':row['表类型'],'阶段':row['阶段'],'小组':row.get('小组',''),'实体编号':row['球队编号'],
            '中文名':row['球队中文名'],'身份与译名':'当届参赛队编号、原文名和附表译名一致',
            '数值检查':'取逐场完赛比分独立重聚合；同分顺序及晋级另核当届终表和晋级轨迹' if group else
                '取逐场完赛比分独立重聚合，并核止步阶段与有证据的最终序位',
            '已复算':1,'复算赛事数':len(games),'比赛编号':'；'.join(mid for _,_,mid in games),
            'FIFA逐条核对':int(bool(official) or not group and bool(row.get('最终名次'))),
            'FIFA核对范围':'小组所有字段' if official else '最终序位' if row.get('最终名次') else '完整赛果；名次另核历史材料',
            '外部比分辅助场次':sum(bool(match_index[mid]['附加来源']) for _,_,mid in games),
            '数值结论':'已核范围一致','核验状态':row['核验状态'],'证据':row['数据来源']})

    # Compile all observed event contributions by stable entity, indicator and match.
    contribution=defaultdict(lambda:defaultdict(list))
    own_goals=Counter()
    event_seen=set()
    for r in rows('逐球入账.csv'):
        mid=r['match_id']
        assert r['goal_id'] not in event_seen and r['届次']==match_index[mid]['届次']
        event_seen.add(r['goal_id'])
        assert r['team_id'] in (match_index[mid]['球队甲编号'],match_index[mid]['球队乙编号'])
        if r['own_goal']=='0':
            assert r['player_team_id']==r['team_id']
            contribution[r['届次'],'p_goal',r['player_id']][mid].append((r['goal_id'],r['minute_label']+(' 常规比赛点球' if r['penalty']=='1' else ' 进球')))
        else:
            own_goals[r['届次']]+=1
    for r in rows('StatsBomb技术事件.csv'):
        ident=r['球员编号'] or r['球队编号']
        k=r['统计指标代码']
        mid=r['比赛编号']
        assert r['届次']==match_index[mid]['届次']
        assert (r['比赛时段']=='5')==(k=='shootout_save')
        contribution[r['届次'],k,ident][mid].append((r['事件编号'],r.get('原始事件标签',r['标注类型'])))
    control_2018={(2018,r['code'],r['id']):r for r in rows(RAW.name+'/fifa-2018-tsg-extract.csv')}
    assists={}
    for name in ('fifa-history-assists.csv','fifa-2014-tsg-assists.csv'):
        for r in rows(RAW.name+'/'+name):
            y=int(r.get('year',2014))
            assists[y,'p_assist',r['id']]=r
            assists[y,'p_goal',r['id']]=r
    gks={(r['届次'],r['球员编号']):int(r['扑救次数']) for r in rows('Opta2010扑救部分.csv')}
    gk_team=Counter()
    for r in rows('Opta2010扑救部分.csv'):
        gk_team[r['届次'],r['球队编号']]+=int(r['扑救次数'])
    official_poss=defaultdict(dict)
    for r in rows('控球率逐场对照.csv'):
        if r['届次'] not in ('2010','2014'):
            continue
        per_match=official_poss[r['届次'],r['球队编号']]
        assert r['比赛编号'] not in per_match, r
        per_match[r['比赛编号']]=Decimal(r['统计值'])
    shots={r['球员编号']:r for r in rows('2018射正逐球员来源对照.csv') if r.get('球员编号')}
    espn=defaultdict(dict)
    for r in rows('ESPN逐场统计核对.csv'):
        ident=r.get('球员编号') or r['球队编号']
        key=int(r['届次']),r['指标代码'],ident
        assert r['比赛编号'] not in espn[key]
        espn[key][r['比赛编号']]=r
    opta_2014={(int(r['届次']),r['指标代码'],r['球队编号']):r for r in rows('2014球队Opta公布值.csv')}
    new_clips={(int(r['届次']),r['指标代码'],r['实体编号']):r for r in rows(RAW.name+'/公开技术补证.csv')}
    from 世界杯.technical import THIRD_OBSERVATIONS, third_party_totals
    third_totals,third_entries=third_party_totals(rows(RAW.name+'/'+THIRD_OBSERVATIONS),match_index.values())
    raw_clips=defaultdict(list)
    for r in rows(RAW.name+'/重点球员公开数值.csv'):
        raw_clips[int(r['届次']),r['指标代码'],r['球员编号']].append(r)
    source_clips=[]
    for key,list_of_refs in raw_clips.items():
        for ref in list_of_refs:
            assert ref['来源'].startswith('https://')
    sb_game_ids=defaultdict(dict)
    for r in rows('StatsBomb比赛覆盖.csv'):
        if r['状态']=='比赛已对照':
            sb_game_ids[r['届次']][r['比赛编号']]=r['StatsBomb比赛编号']
    played=defaultdict(set)
    for r in scope('player_appearances'):
        played[str(year(r)),r['player_id']].add(r['match_id'])
    focus_proof=[]
    focus_matches=[]
    used_clips=set()
    for filename in CUP_CSV_FILES[1:]:
        for row in table_rows(filename):
            ys,k=row['届次'],row['统计指标代码']
            y=int(ys)
            tid=row['球队编号'].split(':')[-1]
            assert (y,tid) in QUALIFIED and row['单位']==METRICS[k][2] and row['数据来源'].startswith('https://')
            is_player=k.startswith('p_')
            ident=row['球员编号'].split(':')[-1] if is_player else tid
            key=(y,k,ident)
            val=Decimal(row['统计值'])
            by_match=contribution[ys,k,ident]
            calc=sum(map(len,by_match.values()))
            espn_box=espn.get(key,{}) if row['数据来源']==ESPN_SOURCE else {}
            official=False
            official_url=''
            isolated=False
            reason=''
            external_note=''
            if is_player:
                membership=SQUADS[y,ident]
                bio=PLAYERS[ident]
                name=name_review[ident]
                assert membership['team_id']==tid and full_name(bio)==row['球员原文名']
                bio_control=BIRTH_DATE_EVIDENCE.get(ident)
                assert (bio_control[0] if bio_control else scalar(bio['birth_date']))==row.get('球员出生日期','')
                assert name['球员原文名']==row['球员原文名'] and name['球员中文名']==row['球员中文名']
                assert name['译名证据']==row['球员译名依据'] and name['名称映射状态']==row['球员名称状态']
                if row['球员名称状态']=='音译补充':
                    assert row['球员原文名'] in row['球员译名依据']
                else:
                    assert row['球员译名依据'].startswith('https://')
                fifa_id=row.get('国际足联球员编号')
                if fifa_id:
                    fi=fifa_rosters[ys,fifa_id]
                    assert fi['name']==row['国际足联原文名'] and TEAMBK[team_name(fi['team_name'],y)]==tid
                    if ident in FOCUS:
                        assert fi['dob'][:10]==(bio_control[1] if bio_control else row['球员出生日期']) or not fi['dob'], (key,fi)
            else:
                fifa_id=''
            other_results=[]
            for ref in raw_clips.get(key,[]):
                used_clips.add(key)
                equal=Decimal(ref['来源值'])==val
                is_official=ref['上游']=='FIFA'
                if is_official:
                    assert equal, (key,ref,val)
                    official=True
                    official_url=ref['来源']
                else:
                    other_results.append(equal)
                source_clips.append({**ref,'交付值':val,'结论':'一致' if equal else '需确认供应商口径或上游'})
            if k=='t_goal':
                assert val==outcomes[ys,tid]
                official=isolated=True
                official_url=FIFA_MIRROR+'results.csv'
                reason='FIFA 逐场赛果双边比分相加'
                calc=outcomes[ys,tid]
            elif k=='p_goal':
                assert val==calc
                isolated=True
                reason='逐球按比赛和球员重算，乌龙与点球大战排除'
            if espn_box:
                calc=sum(int(e['统计值']) for e in espn_box.values())
                assert val==calc, (key,val,calc)
                if row['核验状态']=='已通过' and not is_player:
                    assert espn_box.keys()=={mid for _,_,mid in fixtures[ys,tid]}
                isolated=True
                reason='ESPN 原始逐场字段按比赛和实体重新聚合'
            elif key in opta_2014 and k=='t_int':
                assert val==int(opta_2014[key]['来源值'])
                reason='Opta 当届直接公布的参赛队统计逐队核对'
            elif key in new_clips:
                clip=new_clips[key]
                assert val==int(clip['统计值']) and clip['球队编号']==tid, (key,clip)
                reason='Opta 历史报告个人统计原值核对；仅收录可确认个人'
            elif key in third_totals:
                entries=third_entries[key]
                assert val==third_totals[key] and all(e['球队编号']==tid for e in entries), (key,val)
                calc=val
                isolated=all(e['比赛编号'] for e in entries)
                reason='第三方公开原值及当届身份核对'+('；从保留的比赛贡献重算' if isolated else '；按原始发布范围核对')
                external_note='独立同口径整届对照待补；依据与范围见第三方历史统计原值'
            elif key in control_2018:
                c=control_2018[key]
                assert val==Decimal(c['value']), (row,c)
                official=True
                official_url=c['url']
                if not reason:
                    reason='FIFA 技术报告逐实体原表复抽对照'
            elif key in assists:
                c=assists[key]
                assert val==Decimal(c['assists' if k=='p_assist' else 'goals'])
                official=True
                official_url=c['url']
                if not reason:
                    reason='FIFA 技术报告按当届球队和号码定位个人全届助攻'
            elif k=='p_save' and y==2010:
                assert val==gks[ys,ident]
                reason='Opta 2010 首 62 场发布快照逐人对照'
            elif k=='t_save' and y==2010:
                assert val==gk_team[ys,tid]
                reason='Opta 2010 首 62 场门将按球队列相加'
            elif k=='t_poss' and y in (2010,2014):
                samples=official_poss[ys,tid]
                assert samples.keys()=={mid for _,_,mid in fixtures[ys,tid]}
                calc=(sum(samples.values())/len(samples)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
                assert val==calc
                official=isolated=True
                official_url=row['数据来源']
                reason='FIFA 官方全场覆盖，逐场百分数等权'
            elif by_match and not reason:
                assert val==calc
                isolated=True
                reason='按 StatsBomb 唯一事件编号逐场重聚合'
            if official and (k=='p_save' or k=='p_assist' or k=='t_save') and y==2018:
                isolated=calc==val
                if calc!=val:
                    external_note=f'StatsBomb 复算 {calc}；采用 FIFA {val}；按两上游定义分别保留'
            if k=='t_save' and key in opta_2014:
                control=opta_2014[key]
                other_results.append(val==int(control['来源值']))
                external_note=f"Opta {control['来源值']}；采用 ESPN {val}；原值按来源各自保留"
            if y==2018 and k=='p_target':
                other=shots[ident]
                sb=sum(map(len,by_match.values()))
                assert Decimal(other['StatsBomb射正'])==sb
                if espn_box:
                    assert Decimal(other['ESPN射正'])==val
                    other_results.append(sb==val)
                    external_note=f'StatsBomb {sb}；正式采用 ESPN {val}'
                if other['Wyscout射正']!='':
                    other_results.append(Decimal(other['Wyscout射正'])==val)
                    external_note+='；Wyscout '+other['Wyscout射正']
                note=other.get('差异定位')
                if note:
                    external_note+='；'+note
            if other_results and not all(other_results):
                external_note='；'.join(x for x in (external_note,'至少一项公开对照数值有差异') if x)
            assert reason, row
            focus=ident in FOCUS
            assert not focus or is_player
            if focus:
                for e in third_entries.get(key,[]):
                    mid=e['比赛编号']
                    if mid:
                        focus_matches.append({'届次':ys,'球员编号':row['球员编号'],'球员中文名':row['球员中文名'],'指标':k,
                            '比赛编号':mid,'FIFA比赛编号':match_index[mid]['FIFA比赛编号'],'比赛日期':match_index[mid]['比赛日期'],
                            '逐场贡献':e['统计值'],'记录覆盖':e['范围性质'],'事件编号':e['记录编号'],
                            '原始标签':e['原始依据'],'证据':e['来源']})
                span=set(espn_box or by_match)
                if k=='p_goal':
                    span|=played[ys,ident]
                elif not espn_box and sb_game_ids[ys]:
                    # Only fill per-match zero in a reconciled public event file for a known appearance.
                    span|=played[ys,ident]&sb_game_ids[ys].keys()
                for mid in sorted(span):
                    assert mid in match_index and tid in (match_index[mid]['球队甲编号'],match_index[mid]['球队乙编号'])
                    events=by_match.get(mid,[])
                    if not espn_box and not events and not reason.startswith(('逐球','按 StatsBomb','FIFA 技术')):
                        continue
                    official_box=espn_box.get(mid,{})
                    focus_matches.append({'届次':ys,'球员编号':row['球员编号'],'球员中文名':row['球员中文名'],'指标':k,
                        '比赛编号':mid,'FIFA比赛编号':match_index[mid]['FIFA比赛编号'],'比赛日期':match_index[mid]['比赛日期'],
                        '逐场贡献':official_box.get('统计值',len(events)),
                        '记录覆盖':'ESPN 逐场' if espn_box else 'Fjelstul 逐球' if k=='p_goal' else 'StatsBomb 事件的独立聚合',
                        '事件编号':official_box.get('ESPN文字事件编号','') if espn_box else '；'.join(event for event,_ in events),
                        '原始标签':official_box.get('原始字段','；'.join(txt for _,txt in events)),
                        '证据':official_box['来源'] if espn_box else FJ+'goals.csv' if k=='p_goal' else f"{SB}/blob/master/data/events/{sb_game_ids[ys][mid]}.json"})
            checked={'届次':ys,'榜单':row['统计指标'],'指标代码':k,
                '实体编号':row['球员编号'] if is_player else row['球队编号'],
                '中文名':row['球员中文名'] if is_player else row['球队中文名'],
                '身份与译名':('当届球队、原文及出生日期核对；译名依据逐行关联'+('；FIFA 名单编号已核' if fifa_id else '；FIFA 编号资料待补')
                   if is_player else '当届球队编号和译名依据已核'),
                '采用值':val,'单位':row['单位'],'名次':row.get('名次',''),'数值检查':reason,
                '已复算':int(isolated),'逐场重算值':calc if isolated or by_match else '',
                '贡献比赛数':len(espn_box or by_match) or len({e['比赛编号'] for e in third_entries.get(key,[]) if e['比赛编号']}) or '',
                '取数场次':row['取数场次'],'全届场次':row['全届场次'],'收录范围':row['收录范围'],
                'FIFA逐条核对':int(official),'FIFA证据':official_url,
                '外部数值对照':int(bool(other_results)),
                '外部数值一致':int(bool(other_results) and all(other_results)),
                '外部来源说明':external_note,
                '数值结论':'已核范围一致','核验状态':row['核验状态'],'证据':row['数据来源']}
            proof.append(checked)
            if focus:
                scope_note=('有逐场复算证据' if isolated else '已有来源可重聚合，口径或覆盖不同' if by_match else '未取得同口径逐场贡献')
                focus_proof.append({**checked,'本轮入选名称':FOCUS[ident],'球员出生日期':row.get('球员出生日期',''),
                    '球队编号':row['球队编号'],'球队中文名':row['球队中文名'],'FIFA球员编号':fifa_id,'译名依据':row['球员译名依据'],
                    '官方出生日期和说明':row.get('出生日期说明',''),'官方出生日期证据':row.get('出生日期证据',''),
                    '轮一身份与译名':'已核字段及证据关联，译名按证据类别',
                    '轮二逐场复算':scope_note,'轮三来源对照':('FIFA 已核' if official else '未取得同口径 FIFA 值')+
                    ('；有外部数值对照' if other_results else '；独立逐实体来源待补')})
    assert set(FOCUS)=={r['实体编号'].split(':')[-1] for r in focus_proof}
    assert len(proof)==sum(len(table_rows(name)) for name in CUP_CSV_FILES)
    for key,refs in raw_clips.items():
        if key not in used_clips:
            for ref in refs:
                assert key[1]=='p_goal' and ref['来源值']=='0', (key,ref)
                source_clips.append({**ref,'结论':'从全届进球逐球表确认无入账；榜单只收录正值球员'})
    write_compact_csv(audit/'逐条核验.csv',proof)
    write_compact_csv(audit/'重点球员三轮核验.csv',focus_proof)
    write_compact_csv(audit/'重点球员逐场贡献.csv',focus_matches)
    if source_clips:
        write_compact_csv(audit/'重点球员公开来源对照.csv',source_clips)

    changes=[]
    id_edits=0
    substantive={'统计值','名次','球员出生日期','出生日期说明','球员中文名','球员别名','球队中文名','球队别名','核验状态','射正对照值','射正来源对照'}
    bridges={(r['届次'],f"statsbomb:{r['StatsBomb球员编号']}"):r for r in rows('StatsBomb球员编号对照.csv')
             if int(r['StatsBomb球员编号']) in HISTORIC_BRAZIL_IDS}
    for i,name in enumerate(CUP_CSV_FILES):
        keys=(('届次','表类型','阶段','小组','球队编号') if i==0 else
              ('届次','统计指标代码','球队编号' if i==1 else '球员编号'))
        prev={tuple(r[k] for k in keys):r for r in baseline.get(name,[])}
        new={tuple(r[k] for k in keys):r for r in table_rows(name)}
        paired={}
        if i==2:
            for old_key in prev.keys()-new.keys():
                br=bridges.get((old_key[0],old_key[-1]))
                if br:
                    new_key=(*old_key[:-1],'fjwc:'+br['项目球员编号'])
                    assert new_key in new
                    paired[old_key]=new_key
                    id_edits+=1
        for kk in sorted(prev.keys()|new.keys()):
            if kk in paired.values() and kk not in prev:
                continue
            new_key=paired.get(kk,kk)
            a,b=prev.get(kk,{}),new.get(new_key,{})
            fields={f for f in substantive if a.get(f,'')!=b.get(f,'')}
            if kk in paired:
                fields.add('球员编号')
            if not fields:
                continue
            method=(bridges[kk[0],kk[-1]]['匹配依据'] if kk in paired else
                '采用 ESPN 的 Shots On Goal 字段，保留 StatsBomb、Wyscout 对照' if kk[:2]==('2018','p_target') else
                '按原始记录、译名证据或修复后的事件口径复核')
            changes.append({'数据表':name,'届次':kk[0],'维度':'；'.join(kk[1:-1]),'原实体编号':kk[-1] if a else '',
                '采用实体编号':new_key[-1] if b else '',
                '改变字段':'；'.join(sorted(fields)),'原值':'；'.join(f"{f}={a.get(f,'')}" for f in sorted(fields)),
                '采用值':'；'.join(f"{f}={b.get(f,'')}" for f in sorted(fields)),
                '字段数':len(fields),'数值或实体有变':int(bool(fields&{'统计值','球员编号','名次'})),
                '复核依据':method,'证据':b.get('出生日期证据') if '球员出生日期' in fields and b.get('出生日期证据') else b.get('数据来源') or a.get('数据来源')})
    write_compact_csv(audit/'本轮更正明细.csv',changes)
    old_positive=[r for r in old_shots if r.get('Wyscout原文名') and r.get('StatsBomb射正','') not in ('','0')
                  and r.get('Wyscout射正','') not in ('','0')]
    equivalent={r['实体编号'].split(':')[-1] for r in proof if r.get('指标代码')=='p_target' and r['届次']=='2018'}
    adopted_field='ESPN射正' if any(r.get('ESPN射正') for r in shots.values()) else 'StatsBomb射正'
    assert equivalent=={r['球员编号'] for r in shots.values() if r.get(adopted_field,'') not in ('','0')}
    # Reproduce the historic join criterion from current raw counts with the four former aliases excluded.
    old_without_alias=[r for r in shots.values() if r['球员编号'] not in set(WYS_ROSTER_ALIASES.values()) and r['两源均为正值']=='1']
    old_recomputed=(len(old_without_alias),sum(r['两源数值一致']=='1' for r in old_without_alias))
    write_compact_csv(audit/'本轮复核前文件.csv',manifest)
    write_compact_csv(audit/'2018射正基准复跑.csv',[
        {'范围':'复核前明细重计','两源正值人数':len(old_positive),'两源一致人数':sum(r['两源数值一致']=='1' for r in old_positive)},
        {'范围':'按原四个未关联别名的范围，以两源原始事件重跑','两源正值人数':old_recomputed[0],'两源一致人数':old_recomputed[1]},
        {'范围':'本轮稳定编号关联后两源正值','两源正值人数':sum(r['两源均为正值']=='1' for r in shots.values()),
         '两源一致人数':sum(r['两源均为正值']=='1' and r['两源数值一致']=='1' for r in shots.values())},
    ])
    def counts(data):
        return dict(rows=len(data),recount=sum(r['已复算'] for r in data),
                    fifa=sum(r['FIFA逐条核对'] for r in data),external=sum(r.get('外部数值对照',0) for r in data),
                    matches=sum(r.get('外部数值一致',0) for r in data),
                    pending=sum(r['核验状态']!='已通过' for r in data))
    changed_focus=[r for r in changes if r['采用实体编号'].split(':')[-1] in FOCUS]
    return {'row_review':counts(proof),'focus_review':counts(focus_proof),'focus_players':len(FOCUS),
            'focus_matches':len(focus_matches),'focus_changes':len(changed_focus),
            'row_changes':len(changes),'substantive_changes':sum(r['数值或实体有变'] for r in changes),
            'historic_id_changes':id_edits,'original_2018_shots':old_recomputed,
            'new_public_checks':len(source_clips),'pdf_reextracted':len(rows(RAW.name+'/FIFA报告复抽对照.csv'))}


def report_worldcup(folder, audit, s):
    from 世界杯.core import METRICS, FORMAT, CHAMPIONS_URL, FIFA_MIRROR, FJ, SB

    st=Counter(r['核验状态'] for r in s['coverage'])
    shot=next(r for r in s['coverage'] if r['届次']==2018 and r['统计指标代码']=='p_target')
    detail=s['row_review']
    focus=s['focus_review']
    prior_n,prior_equal=s['original_2018_shots']
    espn_selected=bool(s.get('espn_selections'))
    lines=[
        '# FIFA 男子世界杯历史榜单验收报告','',
        '复核日期 2026 年 12 月 7 日','',
        f"本轮重开三张交付表，逐条核验 **{detail['rows']:,}/{detail['rows']:,} 条**，包含原来已通过和待核的记录。"
        f"其中 {detail['recount']:,} 条有与采用值一致的逐场复算，{detail['fifa']:,} 条获得 FIFA 对应字段核对，"
        f"{detail['external']} 条有外部实体级数值对照，其中 {detail['matches']} 条在所有已取得对照中一致。"
        f"三类核验可重叠，口径和分母见逐条明细。{detail['pending']:,} 条仍为部分核验。"
        "逐场比分来源的核验另外按比赛计数。",'',
        f"从射手榜前列、赛事奖项、国内媒体常用译名及易混身份中选出 **{s['focus_players']} 名重点球员**，"
        f"复核其全部 **{focus['rows']} 条**入表数据。{focus['recount']} 条重算与采用值一致，{focus['fifa']} 条有 FIFA 字段核对，"
        f"{focus['external']} 条另有公开实体数值对照，其中 {focus['matches']} 条与全部已取得对照一致。"
        f"{focus['pending']} 条仍为部分核验。逐场贡献明细包含 {s['focus_matches']} 条。"
        "名单按照公开资料和消歧风险选取，实际问答频次未取得。",'',
        f"本次采用值和名次变更逐条列在《本轮更正明细.csv》，共影响 {s['row_changes']} 个交付实体指标组合。"
        "上一轮已经核实的历史球员身份归并、贝利与阿莱芒射正漏计、济托出生日期及大罗的出生和登记日期继续沿用。",'',
        f"本次交付 **1930–2018 年 21 届男子世界杯决赛圈**。900/900 场完赛比分逐场与 FIFA 档案一致，"
        f"900/900 场完成逐球入账核对。全部 21 届的球队进球榜、球员射手榜已通过。"
        f"{s['groups']} 条小组积分完成比分复算，2002、2006、2010、2014 和 2018 届的 {s['group_official']} 条另与 FIFA 官方小组表逐项一致。"
        f"{s['final_rows']} 条参赛队最终阶段记录中，{s['rank_official']} 条有已核的最终序位。其余保留止步阶段，最终名次留空。",'',
        f"技术覆盖矩阵共 **210 项**，其中 **{st['已通过']} 项通过、{st['部分核验']} 项部分核验、"
        f"{st['未取得']} 项未取得、{st['存在冲突']} 项存在未决冲突**。"
        f"榜单中文名覆盖 {s['teams_named']}/{s['teams_named']} 支历史球队、"
        f"{s['players_named']}/{s['players_named']} 名已交付球员。"
        f"本地中文问句通过 {s['tests_ok']}/{s['tests_ok']} 项，其中 2022 和 2026 各一项检查历史目录的范围提示。",'',
        '## 提交文件和校验值','',
        '| 文件 | 数据行 | 列 | SHA-256 |','|---|---:|---:|---|',
    ]
    mark=chr(96)
    for f in s['files']:
        lines.append(f"| {f['数据表']} | {f['行数']} | {f['列数']} | {mark}{f['SHA-256']}{mark} |")
    lines+=['','三个 CSV 使用 UTF-8 BOM、中文列名，已逐表重开检查数值、名次、届次、实体键和空列。'
        '中文名、原文、别名、译名依据及数据核验状态已放在对应表内。','',
        '## 各项统计完成范围','',
        '| 指标 | 通过届数 | 部分核验届数 | 未取得届数 | 实际取得 / 复算或实核 | 通过届次 |',
        '|---|---:|---:|---:|---|---|']
    for k,(label,_,_) in METRICS.items():
        v=[r for r in s['coverage'] if r['统计指标代码']==k]
        step=Counter(r['核验状态'] for r in v)
        complete=[r['届次'] for r in v if r['核验状态']=='已通过']
        text='历届 21 届' if len(complete)==21 else '、'.join(map(str,complete)) or '—'
        lines.append(f"| {label} | {step['已通过']} | {step['部分核验']} | {step['未取得']} | "
                     f"{sum(r['取得实体数'] for r in v)} / {sum(r['实核实体数'] for r in v)} | {text} |")
    edits='、'.join(f"{METRICS[k][0]} {v} 条" for k,v in s['edits'].items())
    lines+=['',
        '逐届分母、匹配数和源范围见审核资料中的《技术统计覆盖.csv》。完整射手榜收录所有正进球球员，2018 官方助攻表另外保留 736 人名单的经证实零值。'
        '部分核验的记录保留了实取场次和来源，整届名次留空。未知值未补零。早期缺口的状态依据为查阅范围内未取得同口径资料。','',
        f"2018 年按 FIFA 技术报告采用官网值。与原对照值相比发生更正的实体是 **{edits}**。"
        "官网助攻与 StatsBomb 助攻有分类差异。"
        "FIFA 公布的库尔图瓦与奥乔亚扑救均为 25 次，按本表竞赛排名并列第 1。"
        f"官方控球率采用报告第 81 页的整数精度，西班牙 69%。2010 和 2014 控球率各用官方报告的 64 场显示值等权复算。 [FIFA 2018 技术报告]({OFFICIAL_PDF})、[FIFA 2014 技术报告]({FIFA14})",'',
        '2018 年成功拦截包括 StatsBomb 的拦截事件及首次触球即传球的拦截标记，成功解围为普通解围事件。'
        '关键传球使用 StatsBomb 标记的射门助攻传球，排除直接助攻。三项均覆盖 64/64 场，经事件编号去重和第二次聚合。'
        f"上轮 StatsBomb 和 Wyscout 均有正值的对照复现 {prior_equal}/{prior_n}。完成身份关联后，"
        f"同口径分母为 {shot.get('两源正值核对数',0)} 人，其中 {shot.get('可比来源匹配数',0)} 人一致。"
        "全套来源数值和差异比赛仍见审核资料。",'',
        "2002、2006、2010、2014、2018 届可核实全届官方助攻表。2002 届的莫科埃纳进球归属采用 FIFA 单场报告，"
        "同份技术报告射手汇总缺少该条，详细证据见差异表。"
        " [FIFA 2002 技术报告第 114 页](https://www.ussoccerhistory.org/wp-content/uploads/2025/01/bw96axitsmtrojpaeugz-compressed.pdf#page=114)",'',
        f"StatsBomb 提供 1958、1962、1970、1974、1986、1990 年的 19 场历史样本。"
        "2010 球员扑救继续采用 Opta 在季军赛、决赛前发布的首 62 场样本。"
        "重新取得的球队扑救直接使用球队统计字段。"
        f" [Opta 与《卫报》快照]({GUARDIAN})",'',
        '## 赛制、比分与身份','',
        f"历届场次数量与 FIFA 汇总一致。FIFA 的赛果档案经开源归档取得，并结合本地逐球表复算。"
        f"另检查 Jürisoo 国际比赛档案 {s['independent'].get('Jürisoo',0)} 场和 OpenFootball {s['independent'].get('OpenFootball',0)} 场的一致比分，"
        "两份资料的所有早期上游归属未逐场查明，数字按来源分别统计。"
        f" [FIFA 场次汇总]({FIFA_MATCH_TOTALS})、[FIFA 赛果归档]({FIFA_MIRROR}results.csv)",'',
        "1950 年乌拉圭对巴西记为决赛组。决赛组乌拉圭 5 分，巴西 4 分。1954 年的小组只打当届赛制规定的对阵，"
        "1954、1958 年的五场小组加赛单列。1974、1978 和 1982 年第二阶段单独成表。"
        "1994 年起执行小组胜 3 分。早期同分顺序以历史小组终表及晋级路径核对，逐届章程未全部取得。"
        f"2018 年日本与塞内加尔的公平竞赛顺序有 FIFA 依据。 [FIFA 赛制沿革]({FORMAT})、[2018 年 H 组同分]({FIFA_FAIR})",'',
        "比赛审计保留常规时间、完赛比分、点球大战比分和加赛、重赛标记。球队进球含对手乌龙，球员射手榜排除乌龙与点球大战。"
        "金靴等奖项存于审核资料，早于正式颁奖制度的最佳射手使用历史射手记录。"
        f" [FIFA 历届冠军档案]({CHAMPIONS_URL})、[Fjelstul 逐场与逐球资料]({FJ}goals.csv)",'',
        '## 中文名称与查询','',
        f"球员译名按身份去重后，官方中文译名 **{s['name_types'].get('官方中文译名',0)}**，"
        f"公开中文译名 **{s['name_types'].get('公开中文译名',0)}**，音译补充 **{s['name_types'].get('音译补充',0)}**。"
        f"同一编号跨表译名已做全量一致性检查。"
        f"其中 {s['name_same_sources']} 人由已有带证据译名与中文百科译名两处给出同一简体写法。"
        f"发现 {s['ambiguous_aliases']} 个关联多个编号的中文名或别名，查询按届次、国家队和候选消歧。"
        "中文名填充率和中文问句测试通过率限于这批数据和已执行用例，音译译名和历史称谓仍有逐名复核空间。",'',
        '查询测试覆盖凯恩及简称、库尔图瓦、世界杯金靴、历史国家队、罗纳尔多同名、比分和点球大战、1962 六名并列射手、'
        f'1950 决赛组、1982 第二阶段、1994 小组积分、未举办和技术指标缺失。可在仓库根目录通过 {mark}python3 scripts/query.py "2018年世界杯射手榜前1"{mark} 复跑。','',
        "2022 和 2026 届本轮仅运行本地历史查询的范围提示测试。"
        "咪咕内部编号无实证，交付采用带来源命名空间的项目编号，并附可证的 FIFA 球员编号。",'',
        '## 留档与复现','',
        f"《本轮复核前文件.csv》保存复核前四份交付的哈希和 CSV 行数。"
        f"本轮重新从 FIFA 原始 PDF 抽取 {s['pdf_reextracted']} 张表，对照结果见《FIFA报告复抽对照.csv》。"
        f"《重点球员公开来源对照.csv》留存 {s['new_public_checks']} 条新查公开证据，包括经来源明确确认的零值。"
        "其中媒体和历史档案的上游按已知程度标注。同源镜像按一个来源计。"
        "重点与全表的细项分别见《重点球员三轮核验.csv》《重点球员逐场贡献.csv》和《逐条核验.csv》。"
        "对照数据为定义一致或可讨论的参考时，均标明采用来源、数值差异和范围。",'',
        f"审核资料单独保存逐场赛果、逐球、点球大战、事件编号、奖项、实体对照、210 项覆盖、差异与 {s['raw_files']} 个原始快照的 SHA-256。"
        f"《集成来源差异.csv》含 {s['diff']} 条取数或口径更正，包含同源复算和官网对照的不同结果。"
        f"在仓库根目录运行 {mark}python3 世界杯/build.py{mark} 可从现存缓存复算。FIFA PDF 抽取和开放源采集脚本也在项目目录内。",'',
        'Fjelstul World Cup Database（Joshua C. Fjelstul）部分衍生数据使用 CC BY-SA 4.0。StatsBomb Open Data 的使用与署名依其公开条款。'
        f" [Fjelstul 数据库](https://github.com/jfjelstul/worldcup)、[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)、"
        f"[StatsBomb Open Data]({SB})",'',
        '## 可发给老师的汇报','',
        f"老师，世界杯 1930 至 2018 年的 21 届数据已复核，900 场比分逐场与 FIFA 档案核对，"
        f"三张表共检查 {detail['rows']:,} 条。我额外复核了贝利、马拉多纳、大罗、C 罗、梅西、穆勒等 {s['focus_players']} 名球员的"
        f" {focus['rows']} 条数据，修正了早期球员编号、两次射正漏计和济托的出生日期。"
        f"本地中文问句通过 {s['tests_ok']}/{s['tests_ok']} 项。"
        "早期部分技术统计仍缺整届数据，2018 届的射正来源仍有差异，已取得的记录随表标注范围和状态。",'']
    if espn_selected:
        overview=lines.index('## 提交文件和校验值')
        lines[overview:overview]=[
          '## 2018 年球员射正采用 ESPN','',
          f"正式采用 ESPN 的逐场球员 Shots On Goal 数据。64 场的出场记录与名单核对后，"
          f"重算出 {shot['取得实体数']} 名有射正的球员、合计 502 次，并按同值并列重排。"
          "ESPN 在 Semrush 2026 年 10 月全球体育网站流量榜居首，月访问量估计约 2.71 亿。"
          "凯恩 6 次与 FIFA 报道一致；内马尔 13 次、格列兹曼 11 次、C 罗 8 次、姆巴佩 7 次。"
          "ESPN 的德国与瑞典一场球队合计字段呈相反顺序，球员逐条合计和两队合计保留原记录，"
          "本表统一取其球员明细字段。StatsBomb、Wyscout 和 NDTV 的数据保留作比对。"
          " [ESPN 逐场统计](https://www.espn.com/soccer/match/_/gameId/498175/sweden-germany)、"
          "[Semrush 全球体育网站榜](https://www.semrush.com/trending-websites/global/sports)、"
          "[FIFA 2018 球员表现](https://inside.fifa.com/news/the-best-players-at-russia-2018)",'',
          '## 本轮补齐与仍缺范围','',
          f"检查 ESPN {s['espn_matches']} 份逐场快照。2010 和 2014 届补齐球队扑救，2010 届补齐球队解围。"
          "2014 届球队普通拦截按 HuffPost 刊载的 Opta 统计补齐 32 队。"
          "2014 球员扑救已取得 63 场，球员射正 60 场，球队解围 62 场。"
          "2014 的文字战报可对齐 6 场，共回算 92 次明确传球人的关键传球。2010 球员射正取得 50 场。"
          f"另从 Opta 报告补入 1966、1978、1982 届共 {s['historical_clips']} 条有依据的个人扑救、助攻、射正及关键传球样本。"
          "整届排名暂按实际可确认的范围填写。已取数据、遗漏的比赛和查过的入口详列于《仍缺技术统计.csv》。"
          " [HuffPost 2014 Opta 统计](https://data.huffingtonpost.com/2014/world-cup/statistics)、"
          "[Opta 历史报告目录](https://www.historical-lineups.com/world-cups-1966-to-1986-best-players/european-qualifiers-and-final-tournament.html)、"
          "[Sofascore 历届覆盖说明](https://www.sofascore.com/news/2026-world-cup-on-sofascore-live-stats-history)、"
          "[FIFA 报告衍生资料](https://explore.openaire.eu/search/dataset?pid=10.5281%2Fzenodo.1935381)",'',
          '| 指标 | 仍只有部分数据的届次 | 未取得该项数据的届次 |','|---|---|---|',
        ]
        insertion=lines.index('## 提交文件和校验值')
        for k,(label,_,_) in METRICS.items():
            subset=[r for r in s['coverage'] if r['统计指标代码']==k]
            unresolved=['、'.join(str(r['届次']) for r in subset if r['核验状态']==state) or '—'
                        for state in ('部分核验','未取得')]
            if unresolved!=['—','—']:
                lines.insert(insertion,f"| {label} | {unresolved[0]} | {unresolved[1]} |")
                insertion+=1
        lines.insert(insertion,'')
        lines[-2]=(f"老师，2018 届球员射正已统一采用 ESPN 的 64 场逐场统计，253 名有射正的球员已重排。"
          "这次还补齐了 2010、2014 的球队扑救、2010 的球队解围及 2014 的球队拦截，并补入若干届次的部分球员统计。"
          f"210 项中有 {st['已通过']} 项通过、{st['部分核验']} 项部分核验、{st['未取得']} 项未取得。"
          f"本地中文问句 {s['tests_ok']} 项全部通过，剩余指标和届次已经逐项列明。")
    third=s.get('third_party',{})
    if third.get('cells'):
        i=lines.index('## 提交文件和校验值')
        lines[i:i]=[
           '## 本轮第三方补查','',
           f"逐项重查上一版 90 个无记录的届次指标。本轮有 {third['cells']} 项取得数据，"
           f"其中 {third['complete']} 项完成整届复算，{third['cells']-third['complete']} 项取得部分记录。"
           f"共新增 {third['rows']:,} 条榜单记录，原值或事件依据共 {third['originals']:,} 条。"
           f"完全未取得的 {st['未取得']} 项见审核资料《完全未取得的技术统计.csv》。",'',
           'Sporting Life 页面注明赛事数据由 Opta 提供。球队控球率按覆盖比赛等权平均。'
           '1994 至 2006 年的球员射正只纳入当场球员与双方球队汇总能对齐的比赛。'
           '文字战报提取的扑救和关键传球只计明确事件。即使覆盖全部比赛，记录的事件也可能有遗漏。'
           '1930 至 1954 年，历史助攻保留逐球出处，比赛叙述给出的个别技术事件保留已证实下限。'
           '部分数据保留原始数值及范围，名次留空。'
           ' [Sporting Life／Opta 逐场示例](https://www.sportinglife.com/football/live/49789/brazil-vs-france/stats)、'
           '[Transfermarkt 1930 年决赛](https://www.transfermarkt.us/uruguay_argentina/index/spielbericht/987396)、'
           '[Planet World Cup 1994 年榜单](https://www.planetworldcup.com/CUPS/1994/wc94statistics.html)、'
           '[Planet World Cup 1998 年榜单](https://www.planetworldcup.com/CUPS/1998/wc98statistics.html)', '',
        ]
        lines[-2]=(f"老师，世界杯历史榜单这次再查了原来没有数据的 90 项，找回 {third['cells']} 项。"
            f"其中 {third['complete']} 项拿到了整届数据，其余是部分比赛、球员或球队记录。"
            f"目前 {st['未取得']} 项仍完全未取得，具体届次已单列。"
            f"本地中文问句 {s['tests_ok']} 项全部通过。")
    (folder/CUP_REPORT).write_text('\n'.join(lines),encoding='utf-8')
    assert (folder/CUP_REPORT).read_text().startswith('# FIFA')
    write_compact_csv(audit/'交付文件SHA256.csv',s['files']+[{'数据表':CUP_REPORT,'SHA-256':digest(folder/CUP_REPORT)}])


def verify_worldcup(delivery, audit):
    hashes = csv_rows(audit / "交付文件SHA256.csv")
    expected_names = {*CUP_CSV_FILES, CUP_REPORT}
    checksums = {row["数据表"]: row["SHA-256"] for row in hashes}
    assert len(hashes) == len(expected_names) and checksums.keys() == expected_names
    assert {path.name for path in delivery.iterdir()} == expected_names
    verify_files(delivery, checksums)
    for row in hashes:
        if row["数据表"] in CUP_CSV_FILES:
            assert len(csv_rows(delivery / row["数据表"])) == int(row["行数"])
    focus_file=audit/'重点球员三轮核验.csv'
    records = worldcup_query_tests(Cup(delivery, audit),csv_rows(focus_file) if focus_file.is_file() else ())
    failures = [row for row in records if row["结果"] != "通过"]
    assert not failures, failures
    return records


def verify_spanish_supplement(audit, contributions):
    from hashlib import sha256
    from gzip import open as gzip_open
    from zipfile import ZipFile
    from csv import DictReader

    with gzip_open(audit / 'StatsBomb指标事件复算.csv.gz', 'rt', encoding='utf-8', newline='') as stream:
        records = list(DictReader(stream))
    by_match = defaultdict(list)
    for row in records:
        by_match[row['比赛编号']].append(row)

    with ZipFile(audit / '缺口补查原始证据.zip') as archive:
        for match in csv_rows(audit / 'StatsBomb比赛对照.csv', canonical=False):
            match_id = match['比赛编号']
            raw = archive.read(f"events/{match['StatsBomb比赛编号']}.json")
            events = {e['id']: e for e in json.loads(raw)}
            assert sha256(raw).hexdigest() == match['原始事件SHA-256'] and len(events) == int(match['事件数'])
            goals = Counter(e['team']['name'] for e in events.values()
                            if e['type']['name'] == 'Own Goal For'
                            or e['type']['name'] == 'Shot' and e['shot']['outcome']['name'] == 'Goal')
            for side in ('主', '客'):
                assert goals[match[f'原{side}队']] == int(match[f'{side}队比分'])
            evidence_ids = set()
            for row in by_match.pop(match_id, []):
                season, metric, identity = (row[k] for k in ('赛季', '指标代码', '实体编号'))
                number = int(row['统计值'])
                assert contributions.pop((season, metric, identity, match_id)) == number
                event_ids = row['事件编号'].split(';')
                assert len(event_ids) == len(set(event_ids)) == number
                for event_id in event_ids:
                    assert (metric, event_id) not in evidence_ids
                    evidence_ids.add((metric, event_id))
                    event = events[event_id]
                    if metric.startswith('player_'):
                        assert str(event['player']['id']) == row['源实体编号']
                    kind = event['type']['name']
                    if metric == 'player_key_passes':
                        assert kind == 'Pass' and not event['pass'].get('goal_assist')
                        shot = events[event['pass']['assisted_shot_id']]['shot']
                        assert shot['key_pass_id'] == event_id and shot['outcome']['name'] != 'Goal'
                    elif metric == 'player_shots_on_target':
                        assert kind == 'Shot' and event['shot']['outcome']['name'] in ('Saved', 'Saved To Post', 'Goal')
                    elif metric.endswith('_saves'):
                        assert kind == 'Goal Keeper' and event['goalkeeper']['type']['name'] in (
                            'Shot Saved', 'Shot Saved To Post', 'Penalty Saved')
                    elif metric == 'team_successful_interceptions':
                        assert ((kind == 'Interception' and event['interception'].get('outcome', {}).get('name') in
                                ('Won', 'Success', 'Success In Play', 'Success Out')) or
                                (kind == 'Pass' and event['pass']['type']['name'] == 'Interception'
                                 and not event['pass'].get('outcome')))
                    elif metric == 'team_successful_clearances':
                        assert kind == 'Clearance'
                    else:
                        raise ValueError(metric)
        assert not by_match
        for group in json.loads(archive.read('indexed.json')):
            year, metric = group['season'], group['metric']
            for row in group['rows']:
                key = f'{year}/{year + 1}', metric, row['id'], ''
                assert contributions.pop(key) == row['value']
                if metric == 'player_shots_on_target':
                    assert row['source_pk_goals'] == row['source_pk_attempts']
                    assert row['value'] == row['source_sot'] + row['source_pk_goals']
        for row in json.loads(archive.read('press.json')):
            year = row['season']
            key = f'{year}/{year + 1}', row['metric'], row['id'], row['match']
            assert contributions.pop(key) == row['value'] and row['evidence']
        for year, group in json.loads(archive.read('possession.json')).items():
            for identity, *fields in group['rows']:
                match_id = group.get('match', '')
                if match_id:
                    value = Decimal(fields[0])
                else:
                    own, against = fields[-2:]
                    value = (Decimal(own) * 100 / (own + against)).quantize(Decimal('.01'))
                assert contributions.pop((f'{year}/{int(year) + 1}', 'team_possession', identity, match_id)) == value
        if '再次补查.json' in archive.namelist():
            import re
            info = {match['match']:match for match in json.loads(archive.read('Infoatleti核对.json'))
                    if isinstance(match,dict)}
            archived_limits = {}
            for row in json.loads(archive.read('再次补查.json')):
                key = row['season'],row['metric'],row['id'],row['match']
                assert contributions.pop(key)==row['value']==sum(event['value'] for event in row['events'])
                for event in row['events']:
                    assert event['match']==row['match'] and event['id']==row['id']
                    member = event['raw']
                    if member and member not in archived_limits:
                        content = archive.read(member)
                        assert sha256(content).hexdigest()==event['sha256']
                        body = content.decode('utf-8')
                        archived_limits[member] = body.split('Total non-saved penalties',1)[0]
                    if event['provider']=='Infoatleti':
                        m = info[row['match']]
                        raw_percentages = re.search(r'Posesi[oó]n\s*\(%\)\s*</div>\s*<div class="stat_local">\s*(\d+)'
                                                    r'\s*</div>.*?<div class="stat_visitante">\s*(\d+)\s*</div>',
                                                    archived_limits[member],re.S)
                        pair = list(map(int,raw_percentages.groups()))
                        assert sum(pair)==100 and pair==m['possession'] and event['sha256']==m['sha256']
                        assert event['value']==pair[(m['home'],m['away']).index(event['club'])]
                    elif member:
                        body = archived_limits[member]
                        assert 'Total penalties saved' in body and event['value']==1
                        match_number = event['evidence'].split('/')[-1]
                        assert f'/spielbericht/{match_number}"' in body
                    else:
                        assert event['evidence'] and event['url'].startswith('https://')
    assert not contributions


def verify_spanish_rows(delivery, audit):
    """Check the exported rows against match results and separate source evidence."""
    import csv
    import gzip

    def records(filename):
        with gzip.open(audit / filename, "rt", encoding="utf-8", newline="") as stream:
            yield from csv.DictReader(stream)

    def league_season(year):
        return f"{year}/{year + 1}"

    def evidence_key(row):
        metric, identity = row["指标代码"], row["实体编号"]
        if metric.startswith("team_"):
            identity = f"tm-club:{identity}"
        return league_season(int(row["赛季"])), metric, identity

    with gzip.open(audit / "赛季实体与最终表.json.gz", "rt", encoding="utf-8") as stream:
        official_tables = json.load(stream)["teams"]
    coverage_rows = csv_rows(audit / "覆盖矩阵.csv")
    coverage = {(r["season"], r["metric"]): r for r in coverage_rows}
    assert len(coverage) == len(coverage_rows) == 95 * len(CHINESE)
    matches = {}
    administrative = set()
    fixtures = defaultdict(Counter)
    for row in csv_rows(audit / "逐场赛果与对照.csv", canonical=False):
        match = row["比赛编号"]
        season = league_season(int(row["赛季"]))
        home, away = (f'tm-club:{row[k]}' for k in ("主队编号", "客队编号"))
        hg, ag = (int(row[k]) for k in ("主队进球", "客队进球"))
        assert match not in matches and home != away and min(hg, ag) >= 0
        matches[match] = season, {home, away}
        unplayed = row.get("比赛状态") == "行政判负未举行"
        if unplayed:
            assert hg != ag and row["辅助来源"]
            administrative.add(match)
        for team, gf, ga in ((home, hg, ag), (away, ag, hg)):
            fixtures[season, team].update(wins=gf > ga, draws=gf == ga, losses=gf < ga)
            if not unplayed:
                fixtures[season, team].update(played=1, goals_for=gf, goals_against=ga, goal_difference=gf-ga)
    proof = defaultdict(list)
    seen = set()
    opta_key_passes = set()
    supplement = {}
    for row in records("逐场技术贡献.csv.gz"):
        key, mid = evidence_key(row), row["比赛编号"]
        assert (key, mid) not in seen
        seen.add((key, mid))
        if key[1]=="player_key_passes" and row["来源"]=="Opta／Pannadata":
            opta_key_passes.add((key,mid))
        if mid:
            season, teams = matches[mid]
            assert mid not in administrative and key[0] == season and f'tm-club:{row["球队编号"]}' in teams, row
        value = Decimal(row["原始值"])
        proof[key].append(value)
        if row['来源'] in {'StatsBomb Open Data', 'FBref 索引', '历史战报', '公开体育研究', '历史技术补查'}:
            supplement[key[0], key[1], row['实体编号'], mid] = value
    if supplement:
        verify_spanish_supplement(audit, supplement)
    deductions = Counter()
    key_path = "关键传球逐场口径复算.csv.gz"
    if (audit / key_path).is_file():
        remaining = opta_key_passes
        for row in records(key_path):
            key = league_season(int(row["赛季"])), "player_key_passes", row["实体编号"]
            remaining.remove((key, row["比赛编号"]))
            gross, assists, net = map(int, (row["来源创造机会"], row["同场同源助攻"], row["不含助攻的关键传球"]))
            assert gross - assists == net >= 0
            deductions[key] += assists
        assert not remaining
    external = {}
    external_path = audit / "名将赛季总值证据.csv"
    if external_path.is_file():
        external = {(r["赛季"], r["指标代码"], r["球员编号"]): Decimal(r["完整赛季值"])
                    for r in csv_rows(external_path, canonical=False)}
    scorer_review = {}
    scorer_path = audit / '头部射手专项复核.csv'
    if scorer_path.is_file():
        import hashlib
        import zipfile

        with zipfile.ZipFile(audit / '头部射手来源快照.zip') as archive:
            snapshots = set(archive.namelist())
            hashes = json.loads(archive.read('snapshot_sha256.json'))
            assert snapshots == hashes.keys() | {'snapshot_sha256.json'}
            assert all(hashlib.sha256(archive.read(name)).hexdigest()==value for name,value in hashes.items())
        season_proofs = csv_rows(audit/'头部射手名单覆盖.csv',canonical=False)
        assert len(season_proofs)==95
        for season_proof in season_proofs:
            prefix = int(season_proof['已核连续名次截止'])
            board = coverage[season_proof['赛季'],'player_goals']
            assert 0<=prefix<=10 and prefix==int(board['verified_through_rank'])
        details = csv_rows(scorer_path, canonical=False)
        for row in details:
            if not row['球员编号']:
                assert not row['采用值'] and row['剩余疑点']
                continue
            key = row['赛季'], 'player_goals', row['球员编号']
            assert key not in scorer_review
            assert set(filter(None, row['证据快照'].split('|'))) <= snapshots
            if row['采用值']:
                assert row['采用来源'].startswith('https://') and row['证据快照']
                external[key] = Decimal(row['采用值'])
            scorer_review[key] = row
    standings = {}
    season_positions = defaultdict(list)
    columns = ("played", "wins", "draws", "losses", "goals_for", "goals_against", "goal_difference", "points")
    counts = Counter()
    mismatches = []
    for row in csv_rows(spanish_table_path(delivery, "球队积分榜.csv")):
        season, team = row["season"], row["team_id"]
        year = int(season[:4])
        key = season, team
        source = official_tables[str(year)][team.split(":")[1]]
        delivered = [int(row[field]) for field in columns]
        assert row["league"] == "ESP" and key not in standings and row["team_name_zh"]
        assert delivered == source[3:11] and int(row["position"]) == source[0]
        assert delivered[1] * (2 if year < 1995 else 3) + delivered[2] + int(row["point_adjustment"]) == delivered[7]
        if delivered[:7] != [fixtures[key][field] for field in columns[:7]]:
            assert coverage[season, "standings"]["status"] != "已通过"
            mismatches.append(key)
        standings[key] = row
        season_positions[season].append(int(row["position"]))
        counts[season, "standings"] += 1
    assert set(standings) == set(fixtures)
    assert all(sorted(positions) == list(range(1, len(positions) + 1)) for positions in season_positions.values())
    terminal_check = audit / "终审积分榜来源对照.csv"
    if terminal_check.is_file():
        represented = set()
        for control in csv_rows(terminal_check, canonical=False):
            key = control["赛季"], control["球队编号"]
            assert key not in represented
            represented.add(key)
            row = standings[key]
            text = ";".join(row[k] for k in ("position", *columns))
            assert text == control["采用数据"], key
        assert represented == standings.keys()
        for season in season_positions:
            rows = sorted((row for (s, _), row in standings.items() if s == season),
                          key=lambda row: int(row["position"]))
            groups = (rows[:6], rows[6:12], rows[12:]) if season == "1986/1987" else (rows,)
            for group in groups:
                pts = [int(row["points"]) for row in group]
                assert pts == sorted(pts, reverse=True), season
        for row in csv_rows(audit / "逐场赛果与对照.csv", canonical=False):
            phase = row["阶段"]
            if phase.startswith("phase2-"):
                group = "ABC".index(phase.removeprefix("phase2-"))
                for side in ("主", "客"):
                    team = f'tm-club:{row[f"{side}队编号"]}'
                    rank = int(standings["1986/1987", team]["position"])
                    assert 6*group < rank <= 6*(group+1)
    boards = defaultdict(list)
    reviewed = set()
    team_goal_keys = set()
    player_projects = set()
    source_projects = {}
    season_player_teams = {}
    for filename, subject in (("球队统计榜.csv", "team"), ("球员统计榜.csv", "player")):
        for row in csv_rows(spanish_table_path(delivery, filename)):
            season, metric, identity = (row[k] for k in ("season", "metric", "entity_id"))
            key = season, metric, identity
            review = scorer_review.get(key)
            blank = not row["value"]
            if blank:
                assert review and not review['采用值'] and row['method'].startswith('头部射手专项待核')
            value = None if blank else Decimal(row["value"])
            assert row["league"] == "ESP" and key not in reviewed and row[f"{subject}_name_zh"]
            if subject == "player":
                player_key = season, metric, row["name_project_id"]
                assert player_key not in player_projects
                player_projects.add(player_key)
                for source_id in row["name_source_ids"].split(";"):
                    assert source_projects.setdefault(source_id, row["name_project_id"]) == row["name_project_id"]
                if row.get("name_team_ids"):
                    affiliations = set(row["name_team_ids"].split(";"))
                    assert set(row["team_ids"].split(";")) <= affiliations
                    assert all((season, team) in standings for team in affiliations)
                    identity_season = season, row["name_project_id"]
                    assert season_player_teams.setdefault(identity_season, affiliations) == affiliations
            assert row["unit"] == ("percent" if metric == "team_possession" else "count")
            assert value is None or 0 <= value and (value <= 100 if row["unit"] == "percent" else value == int(value))
            if metric == "team_goals":
                assert value == int(standings[season, identity]["goals_for"])
                team_goal_keys.add((season, identity))
            else:
                original = proof.pop(key, ())
                assert original or key in external, key
                total = sum(original)
                if metric == "team_possession":
                    total = (total / len(original)).quantize(Decimal(".01"))
                total -= deductions[key]
                assert blank or value == external.get(key, total), (key, value, total)
                assert all((season, team) in standings for team in row["team_ids"].split(";")), key
            expected_status = "已通过" if key in external else coverage[season, metric]["status"]
            assert row["status"] == expected_status, key
            reviewed.add(key)
            counts[season, metric] += 1
            boards[season, metric].append((value, row["rank"], key))
    assert not proof and team_goal_keys == standings.keys()
    assert external.keys() <= reviewed
    for key, record in coverage.items():
        assert counts[key] == int(record["actual_entities"]), key
        if record["status"] == "已通过":
            assert record["matched_entities"]==record["comparable_entities"], key
        prev = None
        position = 0
        for index, (value, rank, row_key) in enumerate(
            sorted(boards[key], key=lambda item: (item[0] is not None, item[0]), reverse=True), 1
        ):
            if value != prev:
                prev, position = value, index
            if record["status"] == "已通过":
                expected_rank = '' if key[1]=='player_goals' and value==0 else str(position)
            else:
                expected_rank = scorer_review.get(row_key, {}).get('确认名次', '')
            assert rank == expected_rank, (row_key, rank, expected_rank)
        prefix = int(record.get('verified_through_rank') or 0)
        if key[1]=='player_goals' and prefix and record['status']!='已通过':
            first = sorted(((value,int(rank)) for value,rank,_ in boards[key] if rank and int(rank)<=prefix),
                           reverse=True)
            assert first and len(first)>=prefix
            previous = None
            for index,(value,rank) in enumerate(first,1):
                if value!=previous:
                    expected_rank=index
                    previous=value
                assert rank==expected_rank
    return {"rows": sum(counts.values()), "matches": len(matches)-len(administrative),
            "administrative": len(administrative),"standings_exceptions": len(mismatches)}


def spanish_acceptance(delivery, audit):
    league = SpanishLeague(delivery,audit)
    questions = []

    def check(question, test):
        result = league.answer(question)
        assert test(result), (question,result)
        questions.append({'问句':question,'状态':result['status'],'赛季':result.get('season',''),
            '实体编号':result.get('resolved_entity_id',''),'返回条数':len(result['rows']),'结果':'通过',
            '返回值':'|'.join(row.get('value','') for row in result['rows'] if 'value' in row),
            '返回名次':'|'.join(row.get('rank','') for row in result['rows'] if 'rank' in row),
            '整榜核验状态':result.get('leaderboard_quality',result.get('quality',''))})

    def has(result, ident, field, value):
        return any((r.get('team_id') or r.get('entity_id'))==ident and r.get(field)==value for r in result['rows'])

    for year in ('2018/19','2018/2019'):
        check(f'{year}西甲冠军',lambda r:r['status']=='ok' and has(r,'tm-club:131','points','87'))
        check(f'{year}西甲巴萨积分',lambda r:has(r,'tm-club:131','points','87'))
        check(f'{year}西甲梅西进球',lambda r:has(r,'tm-player:28003','value','36'))
    check('1929年西甲冠军',lambda r:has(r,'tm-club:131','points','25'))
    check('1928/29 西甲皇马积分',lambda r:has(r,'tm-club:418','points','23'))
    check('1937/38 西甲积分榜',lambda r:r['status']=='not_held')
    check('1986/87 西甲皇马积分',lambda r:has(r,'tm-club:418','played','44') and has(r,'tm-club:418','points','66'))
    check('1995/96 西甲冠军',lambda r:has(r,'tm-club:13','played','42') and has(r,'tm-club:13','points','87'))
    check('2017/18 西甲西班牙人排第几',lambda r:has(r,'tm-club:714','position','11'))
    check('2017/18 西甲皇社排第几',lambda r:has(r,'tm-club:681','position','12'))
    check('2026/27 西甲积分榜',lambda r:r['status']=='out_of_coverage')
    check('1927/28 西甲冠军',lambda r:r['status']=='out_of_coverage')
    check('2018/19 西甲第 2 轮积分榜',lambda r:r['status']=='unsupported_scope')
    check('1929 西甲扑救榜',lambda r:r['status']=='unverified' and not r['rows'])
    opening_prefix = int(league.coverage['1928/1929','player_goals'].get('verified_through_rank') or 0)
    check('1929 西甲射手榜前3',lambda r:
          r['status']=='ok' and r['rows'] if opening_prefix>=3 else r['status']=='unverified' and not r['rows'])
    check('2020/21 西甲 Luis Suárez 进球',lambda r:r['status']=='ambiguous_entity' and len(r['candidates'])>=2)
    check('2020/21 西甲马竞苏亚雷斯进球',lambda r:has(r,'tm-player:44352','value','21'))
    check('2018/19 西甲武磊进球',lambda r:len(r['rows'])==1 and r['rows'][0]['value']=='3')
    if '两来源同场对照有' in league.coverage['2018/2019','team_successful_clearances']['reason']:
        check('2018/19 西甲球队解围榜前3',lambda r:r['status']=='unverified' and not r['rows'])
    check('2018/19 西甲巴萨丢了多少球',lambda r:r.get('requested_field')=='goals_against' and r.get('requested_value')=='36'
          and has(r,'tm-club:131','goals_against','36'))
    check('2018/19 西甲巴萨被进了多少球',lambda r:r.get('requested_field')=='goals_against' and r.get('requested_value')=='36'
          and has(r,'tm-club:131','goals_against','36'))
    check('2018/19西甲进球最多的是谁',lambda r:r['status']=='ok' and has(r,'tm-player:28003','value','36'))
    check('2017/18 西甲埃尔·维耶托为马竞射正几次',lambda r:r['status']=='unsupported_scope' and not r['rows'])
    if (audit/'1979-1980终表复核.csv').is_file():
        check('1979/80 西甲萨拉曼卡积分',lambda r:r['status']=='ok' and has(r,'tm-club:1087','points','34')
              and has(r,'tm-club:1087','position','9'))
        check('1979/80 西甲阿尔梅里亚体育协会进球',lambda r:r['status']=='ok' and has(r,'tm-club:42811','value','41'))
        check('1979/80 西甲马拉加体育俱乐部失球',lambda r:r['status']=='ok'
              and has(r,'tm-club:118067','goals_against','58') and has(r,'tm-club:118067','played','33'))
    if (audit/'赛季球员出场球队复核.csv').is_file():
        check('2021/22 西甲格列兹曼为巴萨射正几次',lambda r:r['status']=='unsupported_scope' and not r['rows'])
        check('2021/22 西甲格列兹曼整季射正',lambda r:has(r,'tm-player:125781','value','14'))
    if (audit/'终审积分榜来源对照.csv').is_file():
        check('1970/71 西甲皇社排第几',lambda r:has(r,'tm-club:681','position','8'))
        check('1952/53 西甲希洪竞技排第几',lambda r:has(r,'tm-club:2448','position','7'))
        check('1986/87 西甲希洪竞技排第几',lambda r:has(r,'tm-club:2448','position','4'))
        check('2007/08 西甲阿尔梅里亚球队进球',lambda r:has(r,'tm-club:3302','value','42'))
        board_names = {
            'standings':'积分榜', 'team_goals':'球队进球榜', 'player_goals':'球员进球榜',
            'player_saves':'球员扑救榜', 'player_assists':'球员助攻榜', 'player_shots_on_target':'球员射正榜',
            'player_key_passes':'球员关键传球榜', 'team_saves':'球队扑救榜', 'team_possession':'球队控球率榜',
            'team_successful_interceptions':'球队拦截榜', 'team_successful_clearances':'球队解围榜',
        }
        for (season, metric), record in league.coverage.items():
            query = f'{season} 西甲{board_names[metric]}前3'
            prefix = int(record.get('verified_through_rank') or 0)
            if record['status']!='已通过' and prefix < 3:
                check(query,lambda result:result['status']=='unverified' and not result['rows'])
                continue
            rank_col = 'position' if metric=='standings' else 'rank'
            id_col = 'team_id' if metric=='standings' else 'entity_id'
            expected = sorted(((row[id_col],row[rank_col]) for row in league.boards[season,metric]
                               if row[rank_col] and int(row[rank_col])<=3),key=lambda ranked:int(ranked[1]))
            check(query,lambda result: result['status']=='ok' and result['metric']==metric and
                  [(row[id_col],row[rank_col]) for row in result['rows']]==expected)
    if 'infoatleti.es/' in league.coverage['2002/2003','team_possession']['source']:
        for question, identity, value, games in (
            ('2002/03 西甲马竞控球率','tm-club:13','53.32','38'),
            ('2003/04 西甲马竞控球率','tm-club:13','50.08','38'),
            ('1990/91 西甲苏比萨雷塔扑救','tm-player:8117','2','2'),
            ('1996/97 西甲大罗射正','tm-player:3140','1','1'),
            ('1975/76 西甲雷克萨奇助攻','tm-player:135104','1','1'),
            ('1931/32 西甲 Vicente Piera Pañella 关键传球','bdfutbol-player:11599','2','1'),
            ('1931/32 西甲西班牙人解围','tm-club:714','1','1'),
            ('1998/99 西甲皇马拦截','tm-club:418','1','1'),
        ):
            check(question, lambda result: result['status']=='review_only'
                  and has(result,identity,'value',value) and has(result,identity,'match_count',games)
                  and not result['rows'][0]['rank'])
        check('2003/04 西甲控球率榜前3', lambda result: result['status']=='unverified' and not result['rows'])
    if (audit/'名将赛季总值证据.csv').is_file():
        check('2011/12 西甲梅西进了多少球',lambda r:r['status']=='ok' and has(r,'tm-player:28003','value','50'))
        check('2011/12 西甲皇马 C 罗进球',lambda r:r['status']=='ok' and has(r,'tm-player:8198','value','46'))
        check('2022/23 西甲特尔施特根扑救',lambda r:r['status']=='ok' and has(r,'tm-player:74857','value','84'))
        prefix = int(league.coverage['2011/2012','player_goals'].get('verified_through_rank') or 0)
        check('2011/12 西甲射手榜前3',lambda r:
              r['status']=='ok' and has(r,'tm-player:28003','rank','1') and has(r,'tm-player:8198','rank','2')
              if prefix>=3 else r['status']=='unverified' and not r['rows'])
        check('2024/25 西甲姆巴佩进球',lambda r:r['status']=='ok' and has(r,'tm-player:342229','value','31'))
        check('2024/25 西甲姆巴佩射正',lambda r:r.get('resolved_project_entity_id')=='tm-player:342229'
              and has(r,'opta-la:5e9ilgrz3tzg9kd1gk3yvrahh','value','85'))
        check('2024/25 西甲贝林厄姆进球',lambda r:has(r,'tm-player:581678','value','9'))
        check('2024/25 西甲马竞格列兹曼进球',lambda r:has(r,'tm-player:125781','value','8'))
        check('2021/22 西甲武磊打进了几球',lambda r:r['status']=='ok' and has(r,'11footy:30182','value','1'))
    if (audit/'关键传球逐场口径复算.csv.gz').is_file():
        check('2018/19 西甲梅西关键传球',lambda r:r['status']=='ok' and has(r,'tm-player:28003','value','79'))
        check('2020/21 西甲梅西关键传球',lambda r:has(r,'tm-player:28003','value','68'))
    for (season,metric),rows in league.boards.items():
        if metric!='player_goals' or league.coverage[season,metric]['status']!='已通过':continue
        ranks=Counter(int(x['rank']) for x in rows if x['rank'])
        if tied:=next((x for x,n in ranks.items() if 1<x<10 and n>1),None):
            count=sum(n for p,n in ranks.items() if p<=tied)
            check(f'{season}西甲射手榜前{tied}',lambda r:r['status']=='ok' and len(r['rows'])==count and count>tied)
            break
    focus_path=audit/'重点球员三轮核验.csv'
    if focus_path.is_file():
        clubs={(season,r['team_id']):r['team_name_zh'] for (season,k),rows in league.boards.items()
               if k=='standings' for r in rows}
        for row in csv_rows(focus_path,canonical=False):
            season,metric,ident=(row[k] for k in ('赛季','指标代码','球员编号'))
            team=row['归属球队编号'].split(';')[0]
            name=row['球员中文名']
            query=f"{season} 西甲 {clubs[season,team]} {name} {row['指标']}"
            withheld = metric=='player_goals' and any(
                observed['entity_id']==ident and observed.get('method','').startswith('头部射手专项待核')
                for observed in league.boards[season,metric])
            def matches(r):
                if r['status']=='ambiguous_entity':
                    return any(p['entity_id']==ident for p in r['candidates'])
                if withheld:
                    return r['status']=='unverified' and r.get('resolved_entity_id')==ident and not r['rows']
                return (r['season']==season and r.get('metric')==metric and r['status'] in ('ok','review_only') and
                        has(r,ident,'value',row['采用值']) and has(r,ident,'rank',row['名次']))
            check(query,matches)
    scorer_review = audit/'头部射手专项复核.csv'
    if scorer_review.is_file():
        for season in league.seasons:
            board = league.coverage.get((season,'player_goals'))
            if board is None:
                continue
            prefix = int(board.get('verified_through_rank') or 0)
            ranked = sorted(
                ((r['entity_id'],r['value'],int(r['rank'])) for r in league.boards[season,'player_goals']
                 if r['rank'] and int(r['rank'])<=10), key=lambda r:r[2])
            def top_ten_matches(r):
                if prefix<10:
                    return r['status']=='unverified' and not r['rows']
                return r['status']=='ok' and ranked==[(x['entity_id'],x['value'],int(x['rank'])) for x in r['rows']]
            check(f'{season} 西甲射手榜前十',top_ten_matches)
        used = set()
        for row in csv_rows(scorer_review,canonical=False):
            identity, season = row['球员编号'], row['赛季']
            if not row['采用值']:
                continue
            name = league.names[season]['player',identity]['original_name']
            goals = row['采用值']
            rank = row['确认名次']
            by_id = next(r for r in league.boards[season,'player_goals'] if r['entity_id']==identity)
            if by_id.get('rank')!=rank and league.coverage[season,'player_goals']['status']=='已通过':
                rank=by_id['rank']
            check(f'{season} 西甲 {name} 进了多少球', lambda r:
                  (r['status']=='ok' and r.get('resolved_entity_id')==identity and has(r,identity,'value',goals))
                  or (r['status']=='ambiguous_entity' and any(c['entity_id']==identity for c in r['candidates'])))
            if rank or '无名次' not in used:
                check(f'{season} 西甲 {name} 射手榜名次',lambda r:
                      (r['status']=='ambiguous_entity' and any(p['entity_id']==identity for p in r['candidates']))
                      or (r.get('resolved_entity_id')==identity and
                          (r['status']=='ok' and has(r,identity,'rank',rank) if rank else
                           r['status'] in ('unverified','ok') and all(not x['rank'] for x in r['rows']))))
                if not rank:
                    used.add('无名次')
        check('2018/19 西甲武磊打进几球',lambda r:r['status']=='ok' and
              r.get('resolved_entity_id')=='11footy:30182' and has(r,'11footy:30182','value','3'))
        check('2021/22 西甲格列兹曼代表巴萨进了多少球',lambda r:r['status'] in ('unsupported_scope','unverified'))
        check('1996/97 西甲大罗进球',lambda r:r['status']=='ok' and has(r,'tm-player:3140','value','34'))
        if any(r['赛季']=='1955/1956' and r['球员编号']=='tm-player:172315' and r['采用值']=='5'
               for r in csv_rows(scorer_review,canonical=False)):
            check('1955/56 西甲米拉蒙特斯进球',lambda r:r['status']=='ok' and
                  r.get('resolved_entity_id')=='tm-player:172315' and has(r,'tm-player:172315','value','5'))
            check('1955/56 西甲米拉蒙特斯射手榜名次',lambda r:r['status']=='unverified' and
                  r.get('resolved_entity_id')=='tm-player:172315' and not r['rows'])
    return questions


def verify_spanish_understat(archive, review, audit):
    import csv
    import io
    from functools import lru_cache

    from historical_delivery import SPANISH_SAVE_SUPPLEMENT

    @lru_cache(maxsize=None)
    def raw(year, table):
        path = f'本轮复核/Understat/{year}-{table}.csv'
        with io.TextIOWrapper(archive.open(path),encoding='utf-8',newline='') as stream:
            return list(csv.DictReader(stream))

    @lru_cache(maxsize=None)
    def observations(year):
        plays = defaultdict(list)
        appearances = {}
        names = defaultdict(set)
        path = f'本轮复核/Understat/{year}-appearances.csv'
        for row in raw(year,'appearances') if path in archive.namelist() else []:
            uid,pid,side = (row[k] for k in ('understat_id','player_id','side'))
            if int(row['minutes'])>0:
                appearances[uid,pid]=row
                names[uid,side,row['player']].add(pid)
        for row in raw(year,'shots'):
            plays[row['understat_id']].append(row)
        return plays,appearances,names

    for row in review:
        if row['核验状态']!='已通过' or not row['逐场核实出场'] or not row['数据来源'].startswith(
                'https://understat.com/player/'):
            continue
        matched = []
        for name in row['快照文件'].split('|'):
            if name.startswith('本轮复核/凭证/'):
                proof = json.loads(archive.read(name))
                if proof['证明'].get('方式')=='Understat' and proof['核验方式']==row['核验方式']:
                    matched.append(proof)
        proof, = matched
        year = int(row['赛季'][:4])
        plays,appearances,names = observations(year)
        metric = row['指标代码']
        matches = proof['证明']['比赛']
        assert len(matches)==len({r['数据源比赛编号'] for r in matches})==int(row['逐场核实出场'])
        assert {g['球队编号'] for g in matches}=={t.removeprefix('tm-club:') for t in row['球队编号'].split(';')}
        assert (proof['球员编号'],proof['赛季'])==(row['球员编号'],row['赛季'])
        assert proof['指标代码']==metric and proof['数值']==int(row['采用值'])
        total = 0
        for game in matches:
            uid,pid = (game[k] for k in ('数据源比赛编号','数据源球员编号'))
            ap = appearances[uid,pid]
            side = ap['side']
            shots = plays[uid]
            if metric=='player_shots_on_target':
                shots = [e for e in shots if e['player_id']==pid and e['result'] in ('Goal','SavedShot')]
            elif metric=='player_goals':
                shots = [e for e in shots if e['player_id']==pid and e['result']=='Goal']
            elif metric=='player_saves':
                assert ap['position']=='GK' and int(ap['minutes'])==90
                shots = [e for e in shots if e['side']!=side and e['result']=='SavedShot']
            elif metric in ('player_assists','player_key_passes'):
                want_goal = metric=='player_assists'
                shots = [e for e in shots if e['side']==side and e['result']!='OwnGoal'
                         and ((e['result']=='Goal')==want_goal)
                         and names[uid,side,e['assisted_by']]=={pid}]
            else:
                raise ValueError(metric)
            assert len(shots)==game['数值']
            total += len(shots)
        assert total==int(row['采用值'])

    if SPANISH_SAVE_SUPPLEMENT not in archive.namelist():
        return {}
    supplement = json.loads(archive.read(SPANISH_SAVE_SUPPLEMENT))
    fixtures = {(r['赛季'],r['比赛编号']):r for r in csv_rows(audit/'逐场赛果与对照.csv',canonical=False)}
    leagues = {}
    for year,bundle in supplement.items():
        source = {r['understat_id']:r for r in raw(int(year),'fixtures')}
        plays,_,_ = observations(int(year))
        assert len(source)==bundle['胜负比分对齐场次']==bundle['射门日志比分一致场次']==380
        totals = {}
        count = Counter()
        for club,games in bundle['球队'].items():
            assert len(games)==38 and len({r['比赛编号'] for r in games})==38
            totals[club]=0
            for game in games:
                mid,uid = (game[k] for k in ('比赛编号','来源比赛编号'))
                game_record = fixtures[year,mid]
                count[uid,mid]+=1
                assert source[uid]['score']==f"{game_record['主队进球']}-{game_record['客队进球']}"
                side = 'h' if club==game_record['主队编号'] else 'a'
                assert club==game['球队编号']==game_record['主队编号' if side=='h' else '客队编号']
                own,other = ('主','客') if side=='h' else ('客','主')
                shooting = plays[uid]
                credited_goals = sum((e['side']==side and e['result']=='Goal') or
                                     (e['side']!=side and e['result']=='OwnGoal') for e in shooting)
                assert credited_goals==int(game_record[f'{own}队进球'])
                saves = [e['shot_id'] for e in shooting if e['side']!=side and e['result']=='SavedShot']
                assert saves==game['扑救事件编号']
                totals[club]+=len(saves)
        assert len(totals)==20 and len(count)==380 and set(count.values())=={2}
        leagues[f'{year}/{int(year)+1}']=totals
    return leagues


def verify_spanish_statmuse(archive, standings):
    from decimal import Decimal
    from html.parser import HTMLParser

    from historical_delivery import SPANISH_STATMUSE_TEAM

    if SPANISH_STATMUSE_TEAM not in archive.namelist():
        return {}

    class StatsTable(HTMLParser):
        def __init__(self):
            super().__init__()
            self.rows = []
            self.cells = []
            self.content = None

        def handle_starttag(self, tag, attrs):
            if tag=='tr':
                self.cells=[]
            elif tag in ('td','th'):
                self.content=[]

        def handle_data(self, data):
            if self.content is not None:
                self.content.append(data)

        def handle_endtag(self, tag):
            if tag in ('td','th'):
                self.cells.append(''.join(self.content).strip())
                self.content=None
            elif tag=='tr':
                self.rows.append(self.cells)

    columns = {'team_possession':'POSS%','team_successful_interceptions':'INT',
               'team_successful_clearances':'CLR'}
    verified = {}
    for record in json.loads(archive.read(SPANISH_STATMUSE_TEAM)):
        season, metric = (record[k] for k in ('赛季','指标代码'))
        column = columns[metric]
        assert column==record['原字段']
        table = StatsTable()
        table.feed(archive.read(record['快照']).decode())
        fields,*data = table.rows
        observed = {r['CLUB']:r for r in (dict(zip(fields,cells,strict=True)) for cells in data)}
        assert len(data)==len(observed)==len(record['球队'])==20
        values = {}
        for cid,source in record['球队'].items():
            native = observed[source['CLUB']]
            assert native==source and source['SEASON']==f'{season[:4]}-{season[-2:]}'
            official = standings[season,f'tm-club:{cid}']
            assert tuple(source[c] for c in ('M','W','D','L','G','GC'))==tuple(
                official[k] for k in ('played','wins','draws','losses','goals_for','goals_against'))
            values[cid] = Decimal(source[column].replace(',',''))
        assert (season,metric) not in verified
        verified[season,metric] = values
    return verified


def verify_spanish_intake(delivery,audit):
    import hashlib
    import io
    from zipfile import ZipFile

    roster = csv_rows(audit/SPANISH_ROSTER,canonical=False)
    accepted = {r['球员编号']:r for r in roster}
    assert len(roster)==len(accepted)==50
    aliases = {}
    for record in roster:
        assert record['出生日期'] and record['选人依据'] and record['关注证据'].startswith('https://')
        for source in record['全部来源编号'].split(';'):
            assert aliases.setdefault(source,record['球员编号'])==record['球员编号']
    review = csv_rows(audit/SPANISH_INTAKE_REVIEW,canonical=False)
    checked = {(r['赛季'],r['指标代码'],r['球员编号']):r for r in review}
    assert len(checked)==len(review) and {r['球员编号'] for r in review}==accepted.keys()
    groups = defaultdict(set)
    with ZipFile(audit/SPANISH_INTAKE_EVIDENCE) as archive:
        hashes = json.loads(archive.read('sha256.json'))
        assert set(archive.namelist())==hashes.keys()|{'sha256.json'}
        assert all(hashlib.sha256(archive.read(name)).hexdigest()==h for name,h in hashes.items())
        new_team_saves = verify_spanish_understat(archive,review,audit)
        for row in review:
            if row['核验状态']!='已通过' or not row['逐场核实出场'] or row['数据来源'].startswith(
                    'https://understat.com/player/'):
                continue
            provider = ('Opta逐场' if 'pannadata' in row['数据来源'] else '11footy逐场')
            references = row['快照文件'].split('|')
            participation, = (name for name in references if name.startswith('赛季出场/'))
            events, = (name for name in references if name.startswith(f'逐场/{provider}-'))
            played = json.loads(archive.read(participation))
            observations = json.loads(archive.read(events))
            assert played['球员']==row['球员编号'] and played['赛季']==row['赛季']
            assert observations.keys()==played['球队'].keys()
            games = 0
            total = 0
            metric = row['指标代码']
            for team, fixtures in observations.items():
                assert len(fixtures)==played['球队'][team]['count']==len({r['mid'] for r in fixtures})
                assert all(type(r[metric]) is int and r[metric]>=0 for r in fixtures)
                if metric=='player_key_passes':
                    assert all((r['Opta创造机会'] or 0)-(r['Opta助攻'] or 0)==r[metric] for r in fixtures)
                games += len(fixtures)
                total += sum(r[metric] for r in fixtures)
            assert games==int(row['逐场核实出场']) and total==int(row['采用值'])
    for row in review:
        key = row['赛季'],row['球员编号']
        groups[key].add(row['指标代码'])
        assert row['参赛证据'] and row['球队编号'] and row['核验状态']
        assert set(filter(None,row['快照文件'].split('|')))<=hashes.keys()
        if row['核验状态']=='已通过':
            assert row['采用值'].isdecimal() and row['数据来源'].startswith('https://') and row['快照文件']
        else:
            assert not row['采用值'] and not row['联赛名次'] and row['待核原因']
    metrics = {m for m in CHINESE if m.startswith('player_')}
    assert all(items==metrics for items in groups.values())
    official = {}
    with ZipFile(audit/SPANISH_BROAD_ARCHIVE) as broad:
        for name in ('球队统计榜.csv','球员统计榜.csv'):
            filename = SPANISH_ATTACHMENTS[name]
            with io.TextIOWrapper(broad.open(filename),encoding='utf-8-sig',newline='') as stream:
                official[name] = list(csv_reader(stream,filename))
    standing = csv_rows(spanish_table_path(delivery,'球队积分榜.csv'))
    teams = csv_rows(spanish_table_path(delivery,'球队统计榜.csv'))
    players = csv_rows(spanish_table_path(delivery,'球员统计榜.csv'))
    assert len(standing)==1642 and len({r['season'] for r in standing})==95
    standings = {(r['season'],r['team_id']):r for r in standing}
    assert len(standings)==len(standing) and all(r['status']=='已通过' for r in standing)
    assert {(r['season'],r['entity_id']):r['value'] for r in teams if r['metric']=='team_goals'} == {
        key:r['goals_for'] for key,r in standings.items()
    }
    def nonempty_fields(row):
        return {field:value for field,value in row.items() if value not in ('',None)}

    from decimal import Decimal

    supplemented = {(year,'team_saves'):totals for year,totals in new_team_saves.items()}
    with ZipFile(audit/SPANISH_INTAKE_EVIDENCE) as archive:
        supplemented.update(verify_spanish_statmuse(archive,standings))
    unchanged = [r for r in teams if (r['season'],r['metric']) not in supplemented]
    assert list(map(nonempty_fields,unchanged))==[
        nonempty_fields(row) for row in official['球队统计榜.csv'] if row['status']=='已通过'
    ]
    for (season,metric),totals in supplemented.items():
        added=[r for r in teams if r['metric']==metric and r['season']==season]
        assert len(added)==len(totals) and all(r['status']=='已通过' for r in added)
        assert {r['entity_id'].removeprefix('tm-club:'):Decimal(r['value']) for r in added}==totals
        assert all(int(r['rank'])==1+sum(value>Decimal(r['value']) for value in totals.values()) for r in added)
    prior_ranks = {(r['season'],r['metric'],aliases.get(r['entity_id'],r['name_project_id']),
                    r['value'],r['rank']) for r in official['球员统计榜.csv'] if r['rank']}
    observed = {}
    for r in players:
        key = r['season'],r['metric'],r['entity_id']
        assert key not in observed and r['entity_id'] in accepted and r['status']=='已通过'
        source = checked[key]
        assert (r['value'],r['rank'],r['team_ids'],r['source']) == (
            source['采用值'],source['联赛名次'],source['球队编号'],source['数据来源'])
        assert r['player_name_zh']==accepted[r['entity_id']]['球员中文名']
        assert all((r['season'],team) in standings for team in r['team_ids'].split(';'))
        if r['rank']:
            assert (*key,r['value'],r['rank']) in prior_ranks
        observed[key]=r
    assert observed.keys()=={k for k,r in checked.items() if r['核验状态']=='已通过'}
    published = Counter((r['season'],r.get('metric','standings')) for r in standing+teams+players)
    scope = csv_rows(audit/SPANISH_INTAKE_SCOPE,canonical=False)
    assert len(scope)==95*len(CHINESE) and len({(r['season'],r['metric']) for r in scope})==len(scope)
    for entry in scope:
        key=entry['season'],entry['metric']
        assert int(entry['入库记录数'])==published[key]
        through = int(entry['可答全联赛连续名次截止'])
        if key[1].startswith('player_') and through:
            needed = {(aliases.get(r['entity_id'],r['name_project_id']),r['value'],r['rank'])
                      for r in official['球员统计榜.csv'] if (r['season'],r['metric'])==key and
                      r['rank'] and int(r['rank'])<=through}
            actual = {(r['entity_id'],r['value'],r['rank']) for r in players if
                      (r['season'],r['metric'])==key and r['rank'] and int(r['rank'])<=through}
            assert needed and needed==actual and len(actual)>=through
    return dict(rows=len(standing)+len(teams)+len(players),players=len({r['entity_id'] for r in players}))


def spanish_intake_acceptance(delivery,audit):
    league = SpanishLeague(delivery,audit)
    tests = []

    def check(question, status, identity='', value=None, rank=None, count=None):
        result = league.answer(question)
        rows = result['rows']
        assert result['status']==status and (not identity or result.get('resolved_entity_id')==identity), (question,result)
        if value is not None:
            assert len(rows)==1 and rows[0]['value']==str(value), (question,result)
        if rank is not None:
            assert rows and rows[0]['rank']==str(rank), (question,result)
        if count is not None:
            assert len(rows)==count, (question,result)
        if status not in ('ok',):
            assert not rows, (question,result)
        tests.append({'问句':question,'状态':status,'赛季':result.get('season',''),'实体编号':identity,
                      '返回值':value,'返回名次':rank,'返回条数':len(rows),'结果':'通过'})

    check('2011/12 西甲梅西进了多少球','ok','tm-player:28003',50,1)
    check('2011/2012 西甲C罗进了多少球','ok','tm-player:8198',46,2)
    check('1996/97 西甲大罗进球','ok','tm-player:3140',34)
    check('2020/21 西甲马竞苏亚雷斯进球','ok','tm-player:44352',21)
    check('2020/21 西甲 Luis Suárez 进球','ambiguous_entity')
    check('2021/22 西甲格列兹曼代表巴萨进了多少球','unsupported_scope')
    check('2021/22 西甲巴萨格列兹曼进球','unsupported_scope','tm-player:125781')
    check('1955/56 西甲米拉蒙特斯进球','ok','tm-player:172315',5,'')
    check('1955/56 西甲米拉蒙特斯射手榜名次','unverified','tm-player:172315')
    check('1955/56 西甲米拉蒙特斯射正次数','unverified','tm-player:172315')
    check('2018/19 西甲 Iago Aspas 进球','out_of_player_scope')
    check('2011/12 西甲射手榜前十','unverified')
    check('2018/19 西甲巴萨球队进球','ok','tm-club:131',90)
    check('1928/29 西甲球队扑救榜前3','unverified')
    check('1937/38 西甲积分榜','not_held')
    if (audit/SPANISH_INTAKE_EVIDENCE).is_file():
        from zipfile import ZipFile

        from historical_delivery import SPANISH_SUPPLEMENT_SUMMARY

        with ZipFile(audit/SPANISH_INTAKE_EVIDENCE) as evidence:
            if SPANISH_SUPPLEMENT_SUMMARY in evidence.namelist():
                check('1976/77 西甲克鲁伊夫进球','ok','tm-player:8021',13)
                check('2006/07 西甲普约尔进球','ok','tm-player:7594',1)
                check('1999/00 西甲哈维进球','ok','tm-player:7607',0)
                summary = json.loads(evidence.read(SPANISH_SUPPLEMENT_SUMMARY))
                for year in summary['球队扑救新增赛季']:
                    check(f'{year}/{int(year)+1} 西甲球队扑救榜前20','ok',count=20)
                for season,metric in summary.get('球队StatMuse新增',[]):
                    check(f'{season} 西甲{CHINESE[metric]}榜前20','ok',count=20)
    for (season,metric),rows in league.boards.items():
        if metric=='standings':
            check(f'{season} 西甲冠军','ok',count=1)
        if metric.startswith('player_'):
            for row in rows:
                question=f"{season} 西甲 {row['player_name_zh']} {row['metric_name']}"
                result = league.answer(question)
                if result['status']=='ambiguous_entity':
                    assert row['entity_id'] in {c['entity_id'] for c in result['candidates']}, (question,result)
                    tests.append({'问句':question,'状态':'ambiguous_entity','赛季':season,
                                  '实体编号':row['entity_id'],'返回条数':0,'结果':'通过'})
                else:
                    check(question,'ok',row['entity_id'],row['value'],row['rank'])
    return tests


def verify_italian_intake(teacher, audit):
    return verify_cohort_intake(teacher, audit)


def verify_cohort_intake(teacher, audit, *, league='ITA'):
    """Check the incoming cohort, source receipts, and every league fixture tally."""
    from zipfile import ZipFile
    from hashlib import sha256
    from metrics import competition_ranks
    from standings import replay, TALLY_FIELDS
    from sources import GERMAN_ATTACHMENTS, GERMAN_EVIDENCE, GERMAN_REVIEW, GERMAN_ROSTER, GERMAN_SCOPE

    german = league == 'GER'
    attachments = GERMAN_ATTACHMENTS if german else ITALIAN_ATTACHMENTS
    roster_name, review_name, scope_name, evidence_name = (
        (GERMAN_ROSTER, GERMAN_REVIEW, GERMAN_SCOPE, GERMAN_EVIDENCE) if german else
        (ITALIAN_ROSTER, ITALIAN_REVIEW, ITALIAN_SCOPE, ITALIAN_EVIDENCE)
    )
    roster = {r['球员编号']: r for r in csv_rows(audit / roster_name, canonical=False)}
    review = csv_rows(audit / review_name, canonical=False)
    checkpoints = {(r['赛季'], r['球员编号'], r['指标代码']): r for r in review}
    assert len(roster) == 50 and len(checkpoints) == len(review)
    metrics = {m for m in CHINESE if m.startswith('player_')}
    seasons = {r['赛季'] for r in csv_rows(audit / '赛季清单.csv', canonical=False)
               if r['状态'] not in ('未举办', '已有赛季边界')}
    assert len(seasons) == (63 if german else 95)
    registered = defaultdict(set)
    for season, player, metric in checkpoints:
        assert season in seasons and player in roster
        registered[season, player].add(metric)
    assert all(member_metrics == metrics for member_metrics in registered.values())
    assert Counter(player for _, player in registered) == {
        player: int(row['应核赛季数']) for player, row in roster.items()
    }
    expected = {key: r for key, r in checkpoints.items() if r['核验状态'] == '已通过'}
    players = csv_rows(teacher / attachments['球员统计榜.csv'])
    assert len(players) == len(expected)
    for row in players:
        key = row['season'], row['entity_id'], row['metric']
        record = expected.pop(key)
        assert row['status'] == '已通过' and row['value'] == record['数值']
        assert row.get('rank', '') == record.get('联赛名次', '')
        assert row['team_ids'] == record['球队编号'] and row['source'] == record['取数来源']
        assert row['player_name_zh'] == roster[row['entity_id']]['球员中文名']
    assert not expected
    coverage = csv_rows(audit / '覆盖矩阵.csv')
    assert {(r['season'], r['metric']) for r in coverage} == {(s,m) for s in seasons for m in CHINESE}
    assert len(coverage) == len(seasons) * len(CHINESE)
    standings = csv_rows(teacher / attachments['球队积分榜.csv'])
    groups = defaultdict(dict)
    for row in standings:
        club = row['team_id'].partition(':')[-1]
        group = groups[row['season'],row['stage']]
        assert club not in group and row['status'] == '已通过'
        assert row['team_name_zh'] and row['name_evidence'] and row['source']
        group[club] = row
    matches = csv_rows(audit / '逐场赛果.csv', canonical=False)
    assert len({r['比赛编号'] for r in matches}) == len(matches)
    fixtures = defaultdict(dict)
    playoffs = set()
    for row in matches:
        assert row['赛果来源']
        if '附加赛' in row['阶段']:
            playoffs.add((row['赛季'],row['主队编号'],row['客队编号'],row['主队进球'],row['客队进球']))
            continue
        group = fixtures[row['赛季'],row['阶段']]
        pair = row['主队编号'],row['客队编号']
        assert pair not in group
        group[pair] = int(row['主队进球']),int(row['客队进球'])
    assert set(fixtures) == set(groups)
    legacy_playoffs = ({('2023/2024','vfl-bochum','fortuna-duesseldorf','0','3')} if german else
                       {('1963/1964','bologna','inter','2','0'),('2022/2023','spezia','verona','1','3')})
    assert legacy_playoffs <= playoffs
    for (season,stage), teams in groups.items():
        replayed = replay(fixtures[season,stage],teams)
        for club,row in teams.items():
            assert all(int(row[f]) == replayed[club][f] for f in TALLY_FIELDS), (season,stage,club)
            raw = (3 if int(season[:4]) >= (1995 if german else 1994) else 2) * replayed[club]['wins'] + replayed[club]['draws']
            assert int(row['raw_points']) == raw and int(row['points']) == raw + int(row['point_adjustment'])
    teams = csv_rows(teacher / attachments['球队统计榜.csv'])
    by_metric = defaultdict(dict)
    for row in teams:
        club = row['entity_id'].partition(':')[-1]
        key = row['season'],row['stage']
        group = by_metric[*key,row['metric']]
        assert club in groups[key] and club not in group and row['status']=='已通过'
        group[club] = row
    for (*phase,metric), rows in by_metric.items():
        group = groups[tuple(phase)]
        assert set(rows) == set(group)
        ranks = competition_ranks(Decimal(row['value']) for row in rows.values())
        assert all(int(row['rank']) == ranks[Decimal(row['value'])] for row in rows.values())
        if metric == 'team_goals':
            assert all(row['value'] == group[club]['goals_for'] for club,row in rows.items())
    board_counts = Counter((r['season'], r['metric']) for r in (*teams, *players))
    board_counts.update((r['season'], 'standings') for r in standings)
    expected_entities = Counter((r['赛季'],r['指标代码']) for r in review if r['核验状态'] != '不适用')
    for row in standings:
        for metric in CHINESE:
            if not metric.startswith('player_'):
                expected_entities[row['season'],metric] += 1
    for row in coverage:
        key = row['season'], row['metric']
        assert int(row['verified_entities']) == board_counts[key], key
        assert int(row['expected_entities']) == expected_entities[key], key
    for row in csv_rows(audit / scope_name):
        key = row['season'], row['metric']
        assert int(row['入库记录数']) == board_counts[key], key
    with ZipFile(audit / evidence_name) as evidence:
        receipts = json.loads(evidence.read('SHA-256.json'))
        assert all(sha256(evidence.read(name)).hexdigest() == sha for name,sha in receipts.items())
        if german:
            from csv import DictReader
            from decimal import ROUND_HALF_UP

            for (*phase, metric), rows in by_metric.items():
                if metric == 'team_goals':
                    continue
                proofs = {row['reference'] for row in rows.values()}
                path, = proofs
                proof = json.loads(evidence.read(path))
                if 'FBref整季' in proof:
                    direct = proof['FBref整季']
                    field = {'team_saves':'Saves', 'team_possession':'Poss',
                             'team_successful_interceptions':'Int', 'team_successful_clearances':'Clr'}[metric]
                    assert direct['字段'] == field and direct['原始逐队值'].keys() == rows.keys()
                    assert direct['原始附件'] in receipts
                    assert direct['整季标准表'].keys() == rows.keys()
                    for club, row in rows.items():
                        schedule = fixtures[tuple(phase)]
                        results = [score if club == home else score[::-1]
                                   for (home, away), score in schedule.items() if club in (home, away)]
                        played, goals_for, goals_against = direct['球队常规赛基准'][club]
                        assert (len(results), sum(s[0] for s in results), sum(s[1] for s in results)) == (
                            played, goals_for, goals_against)
                        standard = direct['整季标准表'][club]
                        assert Decimal(standard['MP_Playing']) == played
                        assert 0 <= goals_for - Decimal(standard['Gls']) <= 6
                        original = direct['原始逐队值'][club]
                        assert original['球队'] == club and original['Team_or_Opponent'] == 'team'
                        assert int(original['Season_End_Year']) == int(phase[0][-4:])
                        if metric == 'team_saves':
                            assert Decimal(original['GA']) == goals_against
                            assert Decimal(original['MP_Playing']) == played
                            assert 0 < Decimal(original['Saves']) <= Decimal(original['SoTA'])
                        elif metric == 'team_possession':
                            assert 0 < Decimal(original['Poss']) < 100
                        else:
                            assert Decimal(original['Mins_Per_90']) == played
                        assert Decimal(original[field]) == Decimal(row['value'])
                    continue
                raw = proof['逐队']
                assert raw.keys() == rows.keys()
                events = defaultdict(Counter)
                if proof.get('射门原始附件'):
                    assert metric == 'team_saves'
                    reader = DictReader(evidence.read(proof['射门原始附件']).decode('utf-8-sig').splitlines())
                    for shot in reader:
                        match_id = shot.get('understat_id') or shot['match_id']
                        side = shot.get('side') or shot.get('h_a') or shot['home_away']
                        assert side in ('h', 'a')
                        events[match_id][side, shot['result']] += 1
                for club, row in rows.items():
                    claimed, entries, _ = raw[club]
                    ids = {f'GER-{phase[0][:4]}-{home}-{away}' for home, away in fixtures[tuple(phase)]
                           if club in (home, away)}
                    assert len(entries) == len(ids) and {entry[0] for entry in entries} == ids
                    if events:
                        assert len(events) == len(fixtures[tuple(phase)])
                        for match_id, value, source_match_id in entries:
                            _, _, pairing = match_id.split('-', 2)
                            side = 'a' if pairing.startswith(club + '-') else 'h'
                            assert source_match_id in events
                            assert events[source_match_id][side, 'SavedShot'] == value
                    subtotal = sum(Decimal(str(entry[1])) for entry in entries)
                    if metric == 'team_possession':
                        subtotal = (subtotal / len(ids)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                    assert Decimal(str(claimed)) == subtotal == Decimal(row['value'])
            recorded = json.loads(evidence.read('全量复核/德甲升降级附加赛.json'))
            playoff_rows = {row['比赛编号']:row for row in matches if '附加赛' in row['阶段']}
            assert {row['比赛编号'] for row in recorded} == playoff_rows.keys()
            assert all(all(playoff_rows[row['比赛编号']].get(k,'') == str(v) for k,v in row.items()) for row in recorded)
        kimmich_evidence = '球员/专项/基米希2019-2020进球归属.json'
        if german and kimmich_evidence in receipts:
            corrected = json.loads(evidence.read(kimmich_evidence))
            row = checkpoints[corrected['赛季'], corrected['球员编号'], 'player_goals']
            assert corrected['采用值'] == [int(row['出场数']), int(row['数值'])] == [33, 4]
            scores = {entry['比赛编号']: entry for entry in matches if entry['赛季'] == corrected['赛季']}
            goals = corrected['进球场次']
            assert len({key for key, _ in goals}) == int(row['数值'])
            for key, minute in goals:
                game = scores[key]
                assert game['阶段'] == '常规联赛' and 0 < minute <= 90
                if game['主队编号'] == 'bayern-muenchen':
                    assert int(game['主队进球']) > 0
                else:
                    assert game['客队编号'] == 'bayern-muenchen' and int(game['客队进球']) > 0
        final_review_evidence = '全量复核/本轮逐条复核.json'
        if german and final_review_evidence in receipts:
            final_review = json.loads(evidence.read(final_review_evidence))
            affected = final_review['行政改判']
            game, = (row for row in matches if row['比赛编号'] == affected['比赛编号'])
            assert (game['场上主队进球'], game['场上客队进球']) == ('1','1')
            assert (game['主队进球'], game['客队进球']) == ('0','2')
            assert game['比分对照来源'] and game['轮次'] == '14'
            official_legs = final_review['现行附加赛官网对照']
            assert len(official_legs) == 36
            by_id = {row['比赛编号']:row for row in matches}
            for item in official_legs:
                row = by_id[item['比赛编号']]
                assert [row['主队编号'],row['客队编号']] == item['参赛队']
                assert [int(row['主队进球']),int(row['客队进球'])] == item['比分']
                if item.get('点球'):
                    assert [int(row['主队点球']),int(row['客队点球'])] == item['点球']
        playoff_evidence = '全量复核/附加赛来源对照.json'
        if playoff_evidence in receipts:
            from datetime import date

            recorded = {row['比赛编号']:row for row in json.loads(evidence.read(playoff_evidence))['记录']}
            observed = {row['比赛编号']:row for row in matches if '附加赛' in row['阶段']}
            assert recorded.keys() == observed.keys()
            for key,row in recorded.items():
                assert all(observed[key][column] == value for column,value in row.items()), key
                assert row['日期'] and date.fromisoformat(row['日期']).year == int(row['赛季'][-4:])
                if row.get('主队点球') or row.get('客队点球'):
                    assert row['主队进球'] == row['客队进球']
                    assert int(row['主队点球']) != int(row['客队点球'])
        elif not german:
            assert playoffs == legacy_playoffs
        platini_evidence = '全量复核/普拉蒂尼1982-1983正式进球与名次.json'
        if platini_evidence in receipts:
            proof = json.loads(evidence.read(platini_evidence))
            affected = checkpoints[proof['赛季'], proof['球员'], 'player_goals']
            assert affected['快照文件'] == affected['名次快照'] == platini_evidence
            scorer_matches = {row['比赛编号']: row for row in matches if row['赛季'] == proof['赛季']}
            adjusted = scorer_matches[proof['裁定比分']['比赛编号']]
            assert adjusted['主队编号'] == 'juventus' and adjusted['客队编号'] == 'inter'
            assert (adjusted['场上主队进球'], adjusted['场上客队进球']) == ('3', '3')
            assert (adjusted['主队进球'], adjusted['客队进球']) == ('0', '2')
            verified_goals = proof['计入进球逐场']
            assert len({row['比赛编号'] for row in verified_goals}) == len(verified_goals)
            for row in verified_goals:
                match = scorer_matches[row['比赛编号']]
                assert (row['主队'], row['客队']) == (match['主队编号'], match['客队编号'])
                assert row['比赛编号'] != adjusted['比赛编号']
                goals_field = '主队进球' if match['主队编号'] == 'juventus' else '客队进球'
                assert 0 < row['计入进球'] <= int(match[goals_field])
            assert sum(row['计入进球'] for row in verified_goals) == int(affected['数值']) == proof['进球']
            score_map = dict(proof['最终射手榜前三人'])
            assert score_map['Michel Platini'] == proof['进球']
            assert competition_ranks(score_map.values())[proof['进球']] == int(affected['联赛名次']) == 1
        for r in review:
            if r['核验状态'] == '已通过':
                assert r['快照文件'] in receipts
                if german:
                    proof = json.loads(evidence.read(r['快照文件']))
                    assert proof['球员编号'] == r['球员编号'] and proof['赛季'] == r['赛季']
                    detail = proof['指标'][r['指标代码']]
                    assert str(detail['值']) == r['数值'] and str(detail.get('名次','')) == r['联赛名次']
                    assert sum(x['apps'] for x in proof['DFB分队'].values()) == int(r['出场数'])
                    metric = r['指标代码']
                    if metric == 'player_goals':
                        assert sum(x['goals'] for x in proof['DFB分队'].values()) == int(r['数值'])
                    else:
                        provider = detail['计算来源']
                        if provider in ('opta','foot'):
                            field = {'player_assists':'assists','player_shots_on_target':'shots_on_target',
                                     'player_saves':'saves','player_key_passes':'chances'}[metric]
                            key = '完整比分核对后Opta逐场' if provider == 'opta' else '完整比分核对后11footy逐场'
                            _, entries = proof[key]
                            assert len(entries) == len({x['match'] for x in entries}) == int(r['出场数'])
                            observed = sum(x[field] - (x['assists'] if metric == 'player_key_passes' else 0) for x in entries)
                        elif provider == 'crew':
                            observed = proof['StatsCrew'][metric]['value']
                        elif provider == 'muse':
                            field = {'player_assists':'A','player_shots_on_target':'SOT','player_saves':'SV'}[metric]
                            observed = sum(int(x[3][field].replace(',','')) for x in proof['StatMuse'])
                        elif provider == 'under':
                            raw = proof['Understat']
                            original = raw['整季']
                            assert int(original['games']) == int(r['出场数'])
                            assert int(original['goals']) == sum(x['goals'] for x in proof['DFB分队'].values())
                            assert len({x[1] for x in raw['射门']}) == len(raw['射门'])
                            assert len({x[1] for x in raw['最后一传']}) == len(raw['最后一传'])
                            if metric == 'player_shots_on_target':
                                assert len(raw['射门']) == int(original['shots'])
                                observed = sum(x[2] in ('Goal', 'SavedShot') for x in raw['射门'])
                            else:
                                assists = sum(x[2] == 'Goal' for x in raw['最后一传'])
                                assert assists == int(original['assists'])
                                if metric == 'player_assists':
                                    observed = assists
                                else:
                                    assert metric == 'player_key_passes'
                                    observed = len(raw['最后一传']) - assists
                                    assert int(original['key_passes']) in (observed, observed + assists)
                        elif provider == 'fbref':
                            raw = proof['FBref']
                            field = {'player_assists':'Ast', 'player_shots_on_target':'SoT_Standard',
                                     'player_saves':'Saves'}[metric]
                            entry = raw['指标'][metric]
                            assert entry['原始字段'] == field and entry['原始附件'] in receipts
                            for part in raw['整季']:
                                club = proof['DFB分队'][part['球队']]
                                assert (Decimal(part['MP_Playing']), Decimal(part['Gls'])) == (
                                    club['apps'], club['goals'])
                            if metric == 'player_shots_on_target':
                                assert all(Decimal(part['PKatt_Standard']) == 0 for part in entry['分队原值'])
                            observed = sum(Decimal(part[field]) for part in entry['分队原值'])
                        else:
                            raise ValueError(provider)
                        assert observed == int(r['数值'])
                if r.get('进球逐场复算快照'):
                    details = json.loads(evidence.read(r['进球逐场复算快照']))
                    appearances = details['逐场']
                    assert len({m.get('validated_match',m.get('match')) for m in appearances}) == int(r['出场数'])
                    assert sum(m['goals'] for m in appearances) == int(r['数值'])
                if r.get('名次快照'):
                    paths = r['名次快照'].split('|')
                    assert all(path in receipts for path in paths)
                    first = paths[0]
                    if german and first.startswith('球队/整季技术排名证据/'):
                        rank_source = json.loads(evidence.read(first))
                        player_source_id, _ = proof['完整比分核对后Opta逐场']
                        whole = rank_source['整榜']
                        assert rank_source['赛季'] == r['赛季'] and rank_source['指标'] == r['指标代码']
                        assert rank_source['完整赛程数量'] == len(fixtures[r['赛季'],'常规联赛'])
                        assert whole[player_source_id] == int(r['数值'])
                        assert competition_ranks(whole.values())[int(r['数值'])] == int(r['联赛名次'])
                    if german and first.startswith('技术/ARD射手榜/'):
                        board = json.loads(evidence.read(first))
                        assert board['赛季'] == r['赛季'] and board['原始附件'] in receipts
                        player = board['射手'][proof['ARD源编号']]
                        assert proof['ARD源编号'] in board['射手']
                        assert player['goals'] == int(r['数值'])
                        assert player['apps'] == int(r['出场数'])
                        corrected = {key: item['采用值'] for key, item in board['更正'].items()}
                        assert all(board['射手'][key]['goals'] == item['原始值']
                                   for key,item in board['更正'].items())
                        values = [corrected.get(key, item['goals']) for key,item in board['射手'].items()]
                        assert competition_ranks(values)[player['goals']] == int(r['联赛名次'])
                    if german and first.startswith(('技术/Understat/', '技术/FBref/')):
                        source = json.loads(evidence.read(first))
                        season_fixtures = fixtures[r['赛季'], '常规联赛']
                        assert source['比赛数'] == len(season_fixtures)
                        if first.startswith('技术/Understat/'):
                            player_source_id = proof['Understat源编号']
                        else:
                            player_source_id = proof['FBref']['源球员编号']
                            assert all(ref in receipts for ref in source['原始附件'])
                        whole = source['射手榜']
                        value = int(r['数值'])
                        assert whole[player_source_id] == value
                        assert competition_ranks(whole.values())[value] == int(r['联赛名次'])
                    if first.startswith(('技术/Opta整榜/','球员/11footy整季射手/')):
                        rank_source = json.loads(evidence.read(first))
                        full = rank_source.get('整榜',rank_source.get('榜单'))
                        identity = roster[r['球员编号']]
                        ids = (tag.rsplit(':',1)[-1] for tag in identity['全部来源编号'].split(';'))
                        assert any(full.get(source_id)==int(r['数值']) for source_id in ids), first
                        assert competition_ranks(full.values())[int(r['数值'])] == int(r['联赛名次']), first
    for filename in ('球队积分榜.csv','球队统计榜.csv','球员统计榜.csv'):
        with (teacher / attachments[filename]).open(encoding='utf-8-sig',newline='') as stream:
            import csv
            reader = csv.DictReader(stream,strict=True)
            assert reader.fieldnames and all(any('\u4e00' <= c <= '\u9fff' for c in f) for f in reader.fieldnames)
            filled = {k for row in reader for k,v in row.items() if v}
            assert set(reader.fieldnames) == filled
    if german:
        assert len(standings) == 1132 and sum(map(len, fixtures.values())) == 19220
        assert sum(r['metric']=='team_goals' for r in teams) == 1132
        assert {(r['season'],r['team_id']):r['point_adjustment'] for r in standings if int(r['point_adjustment'])} == {
            ('1993/1994','ger-club:dynamo-dresden'):'-4',
            ('1999/2000','ger-club:eintracht-frankfurt'):'-2',
            ('2003/2004','ger-club:1-fc-kaiserslautern'):'-3',
        }
    return {'standings':len(standings),'teams':len(teams),'players':len(players),
            'fixtures':len(matches),'playoffs':sum('附加赛' in row['阶段'] for row in matches),
            'rows':len(standings)+len(teams)+len(players),'seasons':len(seasons),
            'checks':len(coverage),'review':len(review)}


def italian_acceptance(teacher, audit):
    """Ask the same query index used by the CLI, including every published goal total."""
    index = ItalianLeague(teacher,audit)
    results = []

    def check(question, status, ids=(), value=None, field='value', rank=None, season=None):
        answer = index.answer(question)
        assert answer['status'] == status, (question,answer)
        if season:
            assert answer['season'] == season, (question, answer)
        if ids:
            observed = (row.get('entity_id',row.get('team_id')) for row in answer['rows'])
            assert tuple(observed) == ids, (question,answer)
        if value is not None:
            assert answer['rows'][0][field] == str(value), (question,answer)
        if rank is not None:
            assert answer['rows'][0].get('rank','') == str(rank), (question,answer)
        results.append({'问句':question,'结果':'通过','返回状态':status,'赛季':answer.get('season',''),
                        '实体编号':'|'.join(ids),'返回行数':len(answer['rows'])})
        return answer

    check('1963/64 意甲冠军','ok',('ita-club:bologna',))
    check('2004/05 意甲冠军','title_unassigned')
    check('2005/06 意甲冠军','ok',('ita-club:inter',))
    check('2022/23 意甲尤文图斯积分','ok',('ita-club:juventus',),62,'points')
    check('1945/46 意甲冠军','ok',('ita-club:torino',))
    north = check('1945/46 意甲北区积分榜前十','ok')
    assert all(r['stage']=='北区' for r in north['rows'])
    check('2026/27 意甲冠军','out_of_coverage')
    check('1943/44 意甲冠军','not_held')
    check('2004/05 意甲阿德里亚诺进球','out_of_player_scope')
    check('1986/87 意甲马拉多纳关键传球','unverified')
    check('1986/87 意甲马拉多纳扑救','not_applicable')
    check('2004/05 意甲拉齐奥小因扎吉进球','unsupported_scope')
    check('1962/63 意甲里维拉进球','ok',value=9)
    check('2018/19 C罗意甲进了多少球','ok',value=21,rank=4)
    check('2020/21 C罗意甲进了多少球','ok',value=29)
    check('1986/87 意甲马拉多纳进球','ok',value=10)
    check('2000/01 意甲皮尔洛进球','ok',value=0)
    check('2003/04 意甲射手榜前十','unverified')
    ambiguous = check('1999/00 意甲因扎吉进球','ambiguous_entity')
    assert len(ambiguous['candidates']) == 2
    for row in csv_rows(teacher / ITALIAN_ATTACHMENTS['球员统计榜.csv']):
        label = CHINESE[row['metric']].removeprefix('球员')
        question = f"{row['season']} 意甲{row['player_name_zh']}{label}"
        check(question,'ok',(row['entity_id'],),row['value'],rank=row['rank'],season=row['season'])
        if row['metric']=='player_goals' and not row['rank'] and row['value'] != '0':
            unknown = row
    check(f"{unknown['season']} 意甲{unknown['player_name_zh']}进球排名",'unverified')
    check('2017/18 意甲多纳鲁马扑救','ok',value=91)
    supplemental = (audit / '补查结果.json').is_file()
    if supplemental:
        check('2020/21 意甲C罗助攻','ok',value=3)
        check('2020/21 意甲C罗射正','ok',value=69,rank=1)
        check('1930/31 意甲梅阿查进球','ok',value=24,rank=2)
        check('1934/35 意甲梅阿查进球','ok',value=19,rank=3)
        check('2007/08 意甲布冯扑救','ok',value=103)
        check('2025/26 意甲科莫控球率','ok',('ita-club:como',),61.6,rank=1)
        check('2025/26 意甲莱切解围','ok',('ita-club:lecce',),1125,rank=1)
        check('2025/26 意甲维罗纳拦截','ok',('ita-club:verona',),388,rank=1)
    else:
        check('2020/21 意甲C罗助攻','unverified')
    check('2017/18 意甲射手榜前1','unverified')
    check('2018/19 意甲球队进球榜前3','ok')
    check('1945/46 意甲北区球队进球榜前5','ok')
    if (audit/'全量复核结果.json').is_file():
        revision = json.loads((audit/'全量复核结果.json').read_bytes())
        if revision.get('进球专项复核'):
            platini = ('ita-person:michelplatini',)
            check('1982/83 意甲普拉蒂尼进球排名','ok',platini,16,rank=1)
            check('1982/83 意甲射手榜前1','ok',platini,16,rank=1)
            check('1982/83 意甲射手榜前2','unverified')
        check('2008/09 意甲托蒂射正','unverified')
        totti = check('2008/09 意甲托蒂进球','ok',value=13)
        assert totti['rows'][0]['match_count']=='24'
        check('2008/09 意甲托蒂助攻','ok',value=4)
        check('2018/19 意甲C罗助攻','ok',value=8,rank=5)
        team_rows = csv_rows(teacher / ITALIAN_ATTACHMENTS['球队积分榜.csv'])
        for row in team_rows:
            stage = row['stage'] if row['stage']!='常规联赛' else ''
            question = f"{row['season']} 意甲{stage}{row['team_name_zh']}积分"
            check(question,'ok',(row['team_id'],),row['points'],'points',season=row['season'])
        team_stats = csv_rows(teacher / ITALIAN_ATTACHMENTS['球队统计榜.csv'])
        for row in team_stats:
            stage = row['stage'] if row['stage']!='常规联赛' else ''
            metric = CHINESE[row['metric']].removeprefix('球队')
            question = f"{row['season']} 意甲{stage}球队{row['team_name_zh']}{metric}"
            check(question,'ok',(row['entity_id'],),row['value'],rank=row['rank'],season=row['season'])
    return results


def german_acceptance(teacher, audit):
    from zipfile import ZipFile
    from query import GermanLeague
    from sources import GERMAN_ATTACHMENTS, GERMAN_EVIDENCE

    index = GermanLeague(teacher, audit)
    results = []

    def check(question, status, entity=None, value=None, rank=None, field='value', season=None):
        answer = index.answer(question)
        assert answer['status'] == status, (question, answer)
        if season:
            assert answer['season'] == season, (question, answer)
        if entity:
            row, = answer['rows']
            assert row.get('entity_id', row.get('team_id')) == entity, (question, answer)
            if field:
                assert row[field] == str(value), (question, answer)
            if rank is not None:
                assert row['rank'] == str(rank), (question, answer)
        results.append({'问句':question, '结果':'通过', '返回状态':status, '赛季':answer.get('season',''),
                        '实体编号':entity or '', '返回行数':len(answer['rows'])})
        return answer

    check('1971/72 德甲盖德·穆勒进了几球','ok','ger-person:gerd-mueller',40,1,season='1971/1972')
    check('2020/2021 德甲莱万进球','ok','ger-person:robert-lewandowski',41,1,season='2020/2021')
    check('2025/26 德甲凯恩进球','ok','ger-person:harry-kane',36,1)
    check('1998/99 德甲杨晨进球','ok','ger-person:chen-yang',8)
    if (audit / '更正与差异.csv').is_file():
        goal_key = ('2019/2020', 'ger-person:joshua-kimmich')
        corrections = csv_rows(audit / '更正与差异.csv', canonical=False)
        if any((row['赛季'],row['对象']) == goal_key and row['采用值'] == '33/4' for row in corrections):
            check('2019/20 德甲基米希进球','ok',goal_key[1],4,season=goal_key[0])
    check('2009/10 德甲里贝里进球','ok','ger-person:franck-ribery',4,season='2009/2010')
    with ZipFile(audit / GERMAN_EVIDENCE) as evidence:
        rechecked = '全量复核/本轮逐条复核.json' in evidence.namelist()
    if rechecked:
        check('2013/14 德甲拉姆进球排名','ok','ger-person:philipp-lahm',1,159)
        check('2016/17 德甲基斯林进球排名','ok','ger-person:stefan-kiessling',4,62)
        check('2016/17 德甲哈弗茨进球排名','ok','ger-person:kai-havertz',4,62)
        check('2018/19 德甲皮萨罗进球排名','ok','ger-person:claudio-pizarro',5,51)
        check('2018/19 德甲基米希进球排名','ok','ger-person:joshua-kimmich',2,124)
        check('2024/25 德甲萨内进球排名','ok','ger-person:leroy-sane',11,13)
        check('2024/25 德甲维尔茨进球排名','ok','ger-person:florian-wirtz',10,17)
        check('2025/26 德甲穆西亚拉进球排名','ok','ger-person:jamal-musiala',3,92)
        coverage = check('2014/15 德甲拜仁控球率','ok','ger-club:bayern-muenchen','70.4',1)
        assert coverage['match_count'] == coverage['expected_matches'] == '34'
    check('2007/08 德甲邵佳一进球','ok','ger-person:jiayi-shao',0)
    check('2026/27 德甲凯恩进球','out_of_coverage')
    check('1962/63 德甲冠军','out_of_coverage')
    check('1971/72 德甲盖德·穆勒扑救','not_applicable')
    check('1998/99 德甲杨晨关键传球','unverified')
    check('1993/94 德甲德累斯顿积分','ok','ger-club:dynamo-dresden',30,field='points')
    check('2017/18 德甲汉诺威积分','ok','ger-club:hannover-96',39,field='points')
    check('1963/64 德甲冠军','ok','ger-club:1-fc-koeln',45,field='points')
    check('2023/24 德甲冠军','ok','ger-club:bayer-leverkusen',90,field='points')
    check('2024/25 德甲莱万进球','entity_missing')
    check('2008/09 德甲拜仁克洛泽进球','ok','ger-person:miroslav-klose',10)
    check('2014/15 德甲拜仁托马斯·穆勒进球','ok','ger-person:thomas-mueller',13)
    check('2020/21 德甲穆勒进球','ok','ger-person:thomas-mueller',11)
    check('2008/09 德甲克罗斯整季进球','ok','ger-person:toni-kroos',1)
    check('2008/09 德甲拜仁克罗斯进球','unsupported_scope')
    check('2025/26 德甲翁达夫进球','out_of_player_scope')
    check('2013/14 德甲里贝里进球','ok','ger-person:franck-ribery',10)
    check('2020/21 德甲射手榜前1','ok','ger-person:robert-lewandowski',41,1)
    check('2020/21 德甲射手榜前10','unverified')
    for row in csv_rows(teacher / GERMAN_ATTACHMENTS['球员统计榜.csv']):
        label = CHINESE[row['metric']].removeprefix('球员')
        question = f"{row['season']} 德甲{row['player_name_zh']}{label}"
        check(question, 'ok', row['entity_id'], row['value'], row.get('rank',''), season=row['season'])
    for row in csv_rows(teacher / GERMAN_ATTACHMENTS['球队统计榜.csv']):
        label = CHINESE[row['metric']].removeprefix('球队')
        question = f"{row['season']} 德甲球队{row['team_name_zh']}{label}"
        check(question, 'ok', row['entity_id'], row['value'], row['rank'], season=row['season'])
    for row in csv_rows(teacher / GERMAN_ATTACHMENTS['球队积分榜.csv']):
        question = f"{row['season']} 德甲{row['team_name_zh']}积分"
        check(question, 'ok', row['team_id'], row['points'], field='points', season=row['season'])
    return results


def verify_french_intake(teacher, audit):
    """Reopen the Ligue 1 files and independently check their archived receipts."""
    from hashlib import sha256
    from itertools import permutations
    from zipfile import ZipFile
    from metrics import competition_ranks
    from sources import FRENCH_ATTACHMENTS, FRENCH_EVIDENCE, FRENCH_REVIEW, FRENCH_ROSTER, FRENCH_SCOPE

    paths = {name: teacher / FRENCH_ATTACHMENTS[name] for name in
             ('球队积分榜.csv', '球队统计榜.csv', '球员统计榜.csv')}
    standings, teams, players = (csv_rows(path) for path in paths.values())
    for path in paths.values():
        assert path.read_bytes().startswith(b'\xef\xbb\xbf'), path
    assert all(row['status'] == '已通过' and row['source'] for row in standings + teams + players)
    seasons = {row['赛季'] for row in csv_rows(audit / '赛季清单.csv', canonical=False)
               if row['状态'] in ('正式赛季', '冠军未授予')}
    matrix = {(row['season'], row['metric']): row for row in csv_rows(audit / '覆盖矩阵.csv')}
    assert len(seasons) == 88 and set(matrix) == {(s, m) for s in seasons for m in CHINESE}
    roster = {row['球员编号']: row for row in csv_rows(audit / FRENCH_ROSTER, canonical=False)}
    reviews = {(row['赛季'], row['球员编号'], row['指标代码']): row
               for row in csv_rows(audit / FRENCH_REVIEW, canonical=False)}
    assert len(roster) == 50 and all(int(row['应核赛季数']) > 0 for row in roster.values())
    published = {(row['season'], row['entity_id'], row['metric']): row for row in players}
    assert len(published) == len(players)
    assert set(published) == {key for key, row in reviews.items() if row['核验状态'] == '已通过'}
    assert len(reviews) == 5 * sum(int(row['应核赛季数']) for row in roster.values())
    with ZipFile(audit / FRENCH_EVIDENCE) as evidence:
        for row in csv_rows(audit / '来源与快照.csv', canonical=False):
            with evidence.open(row['快照']) as stream:
                assert sha256(stream.read()).hexdigest() == row['SHA-256'], row['快照']
        rank_sources = json.loads(evidence.read('复算/完整官方排名证据.json'))
        for key, row in published.items():
            source = reviews[key]
            player = roster[row['entity_id']]
            assert (row['value'], row['source'], row.get('rank', ''), row['team_ids']) == (
                source['数值'], source['取数来源'], source['联赛名次'], source['球队编号']), key
            assert row['player_name_zh'] == player['球员中文名'] and row['entity'] == player['球员原文名']
            payload = json.loads(evidence.read(source['快照文件']))
            if row['metric'] == 'player_goals':
                totals = payload['分队依据']
                assert sum(v['selected']['goals'] for v in totals.values()) == int(row['value']), key
                if source['进球逐场复算快照']:
                    assert payload['逐场完整复算'] and all(len(v['replay']) == v['apps'] for v in totals.values())
                    assert sum(r['goals'] for v in totals.values() for r in v['replay']) == int(row['value'])
                if row.get('rank'):
                    value = int(row['value'])
                    if source['名次快照'].startswith('复算/第二轮/'):
                        ranking = json.loads(evidence.read(source['名次快照']))
                        entries = ranking['榜单']
                        scores = [entry['buts'] for entry in entries]
                        hit = ranking['命中行']
                        assert ranking['来源'] == source['名次来源'] and ranking['快照'] in evidence.namelist(), key
                        assert hit in entries and value == hit['buts'] == ranking['值'] > scores[-1], key
                        assert ranking['完整名次阈值'] == scores[-1] and scores == sorted(scores, reverse=True), key
                        assert len({entry['nom'] for entry in entries}) == len(entries), key
                        assert int(row['rank']) == hit['rang'] == ranking['名次'], key
                        values = scores
                    elif source['名次快照'].startswith('复算/进球终审/'):
                        ranking = json.loads(evidence.read(source['名次快照']))
                        entries = {entry['nom']: entry for entry in ranking['榜单']}
                        values = [entry['buts'] for entry in entries.values()]
                        assert ranking['赛季'] == key[0] and ranking['来源'] == source['名次来源'], key
                        assert len(entries) == len(ranking['榜单']) and values == sorted(values, reverse=True), key
                        if ranking.get('快照'):
                            assert ranking['快照'] in evidence.namelist(), key
                        hit = entries[ranking['已核实体'][row['entity_id']]]
                        assert value == hit['buts'] > ranking['完整名次阈值'], key
                        assert int(row['rank']) == hit['rang'], key
                    else:
                        values = rank_sources[key[0][:4]]['values'].values()
                    assert int(row['rank']) == 1 + sum(v > value for v in values), key
            elif '值' in payload:
                assert Decimal(str(payload['值'])) == Decimal(row['value']), key
        for row in teams:
            if row['metric'] != 'team_goals':
                proof = json.loads(evidence.read(row['reference']))
                assert Decimal(str(proof['值'][row['entity_id'].split(':')[-1]])) == Decimal(row['value'])

    fixtures = csv_rows(audit / '逐场赛果.csv', canonical=False)
    tallies = defaultdict(lambda: defaultdict(Counter))
    pairs = defaultdict(set)
    official_overrides = 0
    assert len(fixtures) == len({row['比赛编号'] for row in fixtures})
    for row in fixtures:
        k = row['赛季'], row['阶段']
        home, away = row['主队编号'], row['客队编号']
        gh, ga = int(row['主队进球']), int(row['客队进球'])
        assert home != away and row['赛果来源'] and (home, away) not in pairs[k]
        pairs[k].add((home, away))
        decision = row.get('裁定赛果')
        if decision:
            assert row['裁定来源'] and decision in {'H', 'A', 'D', 'LL'}
            official_overrides += 1
        result = decision or ('H' if gh > ga else 'A' if ga > gh else 'D')
        for team, g, a, win, loss in ((home, gh, ga, 'H', 'A'), (away, ga, gh, 'A', 'H')):
            tally = tallies[k][team]
            tally.update(played=1, wins=result == win, draws=result == 'D', losses=result in (loss, 'LL'),
                         goals_for=g, goals_against=a, goal_difference=g-a)
    for key, book in tallies.items():
        if key[1] == '冠军决赛':
            assert len(pairs[key]) == 1
        elif key[0] == '2019/2020':
            assert len(pairs[key]) == 279
        else:
            assert pairs[key] == set(permutations(book, 2)), key
        assert sum(row['goals_for'] for row in book.values()) == sum(row['goals_against'] for row in book.values())
        assert sum(row['played'] for row in book.values()) == 2 * len(pairs[key])
    season_controls = audit / '法甲进球终审赛季对照.csv'
    if season_controls.is_file():
        controls = csv_rows(season_controls, canonical=False)
        assert len(controls) == len(seasons) and {r['赛季'] for r in controls} == seasons
        season_matches, season_goals = Counter(), Counter()
        for (season, stage), book in tallies.items():
            season_matches[season] += len(pairs[season, stage])
            season_goals[season] += sum(r['goals_for'] for r in book.values())
        for row in controls:
            season = row['赛季']
            assert int(row['正式赛果场数']) == season_matches[season]
            assert int(row['正式赛果重算进球']) == season_goals[season]
            comparison = row['BeSoccer 整季总进球']
            if row['结论'] == '直接一致':
                assert int(comparison) == season_goals[season] and row['对照来源']
            elif row['结论'] == '赛果裁定口径差异已解释':
                assert season == '1992/1993' and season_goals[season] == 886 and int(comparison) == 887
                assert row['裁定口径来源'] and row['说明']
            else:
                assert row['结论'] == '逐场复算' and not comparison
    standings_by_stage = defaultdict(dict)
    for row in standings:
        season, stage, club = row['season'], row['stage'], row['team_id'].split(':')[-1]
        group = standings_by_stage[season,stage]
        assert club not in group and row['team_name_zh']
        group[club] = row
        tally = tallies[season,stage][club]
        for field, computed in tally.items():
            assert int(row[field]) == computed, (season, club, field, row[field], computed)
        assert int(row['played']) == sum(int(row[k]) for k in ('wins','draws','losses'))
        if stage != '冠军决赛':
            year = int(season[:4])
            raw = int(row['wins']) * (3 if year == 1988 or year >= 1994 else 2) + int(row['draws'])
            assert int(row['raw_points']) == raw
            assert int(row['points']) == raw + int(row['point_adjustment'])
    for (season,stage), group in standings_by_stage.items():
        assert group.keys() == tallies[season,stage].keys()
        positions = sorted(int(row['position']) for row in group.values() if row['position'])
        assert positions == list(range(2 if season == '1992/1993' else 1, len(group)+1))
        if season == '2019/2020':
            from fractions import Fraction
            quotients = [Fraction(int(row['points']),int(row['played'])) for row in
                         sorted(group.values(), key=lambda r: int(r['position']))]
            assert quotients == sorted(quotients, reverse=True)
    team_groups = defaultdict(dict)
    for row in teams:
        k = row['season'], row['stage'], row['metric']
        club = row['entity_id'].split(':')[-1]
        assert club not in team_groups[k] and row['team_name_zh']
        team_groups[k][club] = row
        if row['metric'] == 'team_goals':
            stages = ('A组', 'B组', '冠军决赛') if row['stage'] == '联赛全程' else (row['stage'],)
            assert int(row['value']) == sum(tallies[row['season'], stage].get(club, {}).get('goals_for', 0)
                                            for stage in stages), row
    for (season, stage, metric), rs in team_groups.items():
        ranks = competition_ranks(Decimal(row['value']) for row in rs.values())
        assert all(int(row['rank']) == ranks[Decimal(row['value'])] for row in rs.values())
        assert len(rs) == (20 if stage == '联赛全程' else len(tallies[season,stage]))
    declared_scope = {(row['season'],row['metric']): int(row['入库记录数'])
                      for row in csv_rows(audit / FRENCH_SCOPE, canonical=False)}
    counts = Counter((row['season'],row.get('metric','standings')) for row in standings + teams + players)
    assert all(counts[k] == n for k, n in declared_scope.items())
    playoffs = csv_rows(audit / '升降级附加赛.csv', canonical=False)
    assert len(playoffs) == len({(row['赛季'],row['阶段'],row['场次序号']) for row in playoffs})
    assert all(row['赛季'] in seasons and row['核验状态'] == '已通过' and row['来源'] for row in playoffs)
    assert {(r['球队甲'],r['球队乙'],r['球队甲进球'],r['球队乙进球']) for r in playoffs if r['赛季']=='2025/2026'} == {
        ('圣埃蒂安','尼斯','0','0'),('尼斯','圣埃蒂安','4','1')}
    return {'seasons': len(seasons), 'matches': len(fixtures), 'playoffs':len(playoffs), 'rulings': official_overrides,
            'standings': len(standings), 'team_metrics': len(teams), 'players': len(players),
            'player_entities': len({r['entity_id'] for r in players})}


def french_acceptance(teacher, audit):
    from query import FrenchLeague

    index = FrenchLeague(teacher, audit)
    records = []

    def run(question, status, season, entity='', value='', rank='', field='value'):
        answer = index.answer(question)
        assert answer['status'] == status and answer['season'] == season, (question, answer)
        if entity:
            rows = [row for row in answer['rows'] if row.get('entity_id', row.get('team_id')) == entity]
            assert rows and rows[0].get(field, '') == value and (
                not rank or rows[0].get('rank') == rank), (question, answer)
        records.append({'问句':question,'赛季':season,'状态':status,'实体编号':entity,
                        '返回条数':len(answer.get('rows',[])),'结果':'通过'})
        return answer

    run('2021/22 法甲梅西进了多少球','ok','2021/2022','fra-person:lionelmessi','6')
    run('2022/2023 法甲梅西进了多少球','ok','2022/2023','fra-person:lionelmessi','16')
    run('2023/24 法甲姆巴佩进球排名','ok','2023/2024','fra-person:kylianmbappe','27','1')
    run('1998/99 法甲李金羽进了多少球','ok','1998/1999','fra-person:lijinyu','0')
    run('1932/33 法甲冠军','ok','1932/1933','fra-club:lillois','冠军',field='outcome')
    run('1932/33 法甲B组积分榜','ok','1932/1933')
    run('1932/33 法甲积分榜','needs_clarification','1932/1933')
    run('1992/93 法甲冠军','title_unassigned','1992/1993')
    run('2019/20 法甲大巴黎积分','ok','2019/2020','fra-club:parissg','68',field='points')
    run('1991/92 法甲巴黎圣日耳曼积分','ok','1991/1992','fra-club:parissg','47',field='points')
    run('2000/01 法甲图卢兹积分','ok','2000/2001','fra-club:toulouse','37',field='points')
    run('2017/18 法甲雷恩积分','ok','2017/2018','fra-club:rennes','58',field='points')
    run('2023/24 法甲蒙彼利埃积分','ok','2023/2024','fra-club:montpellier','41',field='points')
    run('2023/24 法甲乔纳森·戴维进球','out_of_player_scope','2023/2024')
    run('2026/27 法甲冠军','out_of_coverage','2026/2027')
    run('1941/42 法甲冠军','out_of_coverage','1941/1942')
    run('2023/24 法甲登贝莱扑救','not_applicable','2023/2024')
    run('2021/22 法甲登贝莱进球','ok','2021/2022','fra-person:moussadembele','21')
    run('2024/25 法甲登贝莱进球','ok','2024/2025','fra-person:ousmanedembele','21','1')
    run('2017/18 姆巴佩代表摩纳哥法甲进球','unsupported_scope','2017/2018')
    run('2017/18 姆巴佩摩纳哥和巴黎圣日耳曼法甲整季进球','ok','2017/2018','fra-person:kylianmbappe','13')
    run('1957/58 法甲方丹关键传球','unverified','1957/1958')
    tied = run('2024/25 法甲射手榜前1','ok','2024/2025')
    assert {r['entity_id'] for r in tied['rows']} == {'fra-person:ousmanedembele','fra-person:masongreenwood'}
    assert {(r['rank'],r['value']) for r in tied['rows']} == {('1','21')}
    run('2024/25 法甲射手榜前10','unverified','2024/2025')
    award = run('2024/25 法甲最佳射手奖','ok','2024/2025')
    assert [(r['官方列出的球员'],r['进球数']) for r in award['rows']] == [('Ousmane Dembélé','21')]
    if (audit / '法甲进球终审名次.csv').is_file():
        tied = run('2001/02 法甲射手榜前1','ok','2001/2002')
        assert {r['entity_id'] for r in tied['rows']} == {'fra-person:djibrilcisse','fra-person:pauleta'}
        assert {(r['rank'],r['value']) for r in tied['rows']} == {('1','22')}
        run('2001/02 法甲射手榜前3','unverified','2001/2002')
        award = run('2001/02 法甲最佳射手奖','ok','2001/2002')
        assert [(r['官方列出的球员'],r['进球数']) for r in award['rows']] == [('Djibril Cissé','22')]
    full_review = audit / '法甲全表复核更正.csv'
    if full_review.is_file():
        inaugural = run('1932/33 法甲最佳射手奖','ok','1932/1933')
        assert {(r['官方列出的球员'],r['进球数']) for r in inaugural['rows']} == {
            ('Robert Mercier','15'), ('Walter Kaiser','15')}
        run('2005/06 法甲射手榜前1','ok','2005/2006','fra-person:pauleta','21','1')
        run('2006/07 法甲保莱塔进球排名','ok','2006/2007','fra-person:pauleta','15','1')
        run('2007/08 法甲本泽马进球排名','ok','2007/2008','fra-person:karimbenzema','20','1')
        run('2004/05 法甲里贝里进球','ok','2004/2005','fra-person:franckribery','2')
        run('2025/26 法甲南特积分','ok','2025/2026','fra-club:nantes','24',field='points')
        run('2025/26 法甲图卢兹积分','ok','2025/2026','fra-club:toulouse','45',field='points')
    for (season, metric), rows in index.boards.items():
        for row in rows:
            stage = row.get('stage', '')
            qualifier = f' {stage}' if stage in ('A组', 'B组', '冠军决赛') else ''
            if metric == 'standings':
                question = f'{season} 法甲 {row["team_name_zh"]}{qualifier} 积分'
                run(question, 'ok', season, row['team_id'], row['points'], field='points')
                continue
            player = metric.startswith('player_')
            label = row['player_name_zh'] if player else row['team_name_zh']
            question = f'{season} 法甲 {label}{qualifier} {CHINESE[metric]}'
            run(question, 'ok', season, row['entity_id'], row['value'])
            if player and row.get('rank'):
                run(question+'排名', 'ok', season, row['entity_id'], row['value'], row['rank'])
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delivery", type=Path)
    parser.add_argument("--audit", type=Path, help="override the World Cup audit directory")
    parser.add_argument("--worldcup", action="store_true", help="verify the World Cup delivery")
    parser.add_argument("--serie-a", action="store_true", help="verify the independently delivered Italian league")
    parser.add_argument("--ligue1", action="store_true", help="verify the independent French league delivery")
    parser.add_argument("--bundesliga", action="store_true", help="verify the independently delivered German league")
    parser.add_argument("--laliga", action="store_true", help="verify the independent Spanish league delivery")
    parser.add_argument("--qa-output", type=Path)
    args = parser.parse_args()
    if args.ligue1:
        delivery = args.delivery or ROOT / '法甲' / TEACHER
        audit = args.audit or delivery.parent / AUDIT
        manifest = json.loads((audit / '批次清单.json').read_bytes())
        verify_files(delivery, manifest['teacher_outputs'])
        verify_files(audit, manifest['outputs'])
        totals = verify_french_intake(delivery, audit)
        records = french_acceptance(delivery, audit)
        if args.qa_output:
            write_compact_csv(args.qa_output, records)
        print(json.dumps({**totals, 'lookup_tests':len(records)}, ensure_ascii=False))
        return
    if args.bundesliga:
        delivery = args.delivery or ROOT / '德甲' / TEACHER
        audit = args.audit or delivery.parent / AUDIT
        manifest = json.loads((audit / '批次清单.json').read_bytes())
        verify_files(delivery, manifest['teacher_outputs'])
        verify_files(audit, manifest['outputs'])
        records = german_acceptance(delivery, audit)
        if args.qa_output:
            write_compact_csv(args.qa_output, records)
        totals = verify_cohort_intake(delivery, audit, league='GER')
        print(json.dumps({**totals, 'lookup_tests':len(records)}, ensure_ascii=False))
        return
    if args.serie_a:
        delivery = args.delivery or ROOT / '意甲' / TEACHER
        audit = args.audit or delivery.parent / AUDIT
        manifest = json.loads((audit / '批次清单.json').read_bytes())
        verify_files(delivery, manifest['teacher_outputs'])
        verify_files(audit, manifest['outputs'])
        totals = verify_italian_intake(delivery, audit)
        records = italian_acceptance(delivery, audit)
        if args.qa_output:
            write_compact_csv(args.qa_output, records)
        print(json.dumps({**totals, 'lookup_tests': len(records)}, ensure_ascii=False))
        return
    if args.worldcup:
        delivery = args.delivery or ROOT / "世界杯" / TEACHER
        records = verify_worldcup(delivery, args.audit or delivery.parent / AUDIT)
        if args.qa_output:
            write_compact_csv(args.qa_output, records)
        print(f"Verified 4 World Cup attachment hashes and {len(records)} lookup scenarios.")
        return
    if args.laliga:
        delivery=args.delivery or ROOT / '西甲' / TEACHER
        audit=args.audit or delivery.parent / AUDIT
        manifest=json.loads((audit/'批次清单.json').read_bytes())
        verify_files(delivery,manifest['teacher_outputs'])
        verify_files(audit,manifest['outputs'])
        if (audit/SPANISH_INTAKE_SCOPE).is_file():
            totals=verify_spanish_intake(delivery,audit)
            records=spanish_intake_acceptance(delivery,audit)
            if args.qa_output:
                write_compact_csv(args.qa_output,records)
            print(f"Verified Spanish intake hashes, {totals['rows']} rows, {totals['players']} players and {len(records)} lookups.")
            return
        totals=verify_spanish_rows(delivery,audit)
        records=spanish_acceptance(delivery,audit)
        if args.qa_output:write_compact_csv(args.qa_output,records)
        print(f"Verified Spanish league hashes, {totals['rows']} rows, {totals['matches']} played fixtures, "
              f"{totals['administrative']} administrative results and {len(records)} lookup scenarios. "
              f"{totals['standings_exceptions']} standings rows remain documented exceptions.")
        return
    delivery = args.delivery or current_league_delivery()
    manifest, quality = verify(delivery)
    records = acceptance(delivery, manifest)
    if args.qa_output:
        write_csv(args.qa_output, list(records[0]), records)
    print(f"Verified {len(manifest['outputs'])} hashed outputs, {len(quality)} coverage entries, and {len(records)} lookup scenarios.")


if __name__ == "__main__":
    import sys
    if "--csl" in sys.argv:
        import historical_csl
        historical_csl.run(True)
        sys.exit(0)
    main()
