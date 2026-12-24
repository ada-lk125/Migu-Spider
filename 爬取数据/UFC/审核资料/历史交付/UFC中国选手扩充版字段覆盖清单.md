# 中国组扩充字段覆盖清单

核验于 2026-12-10T12:01:13+08:00。各字段可按证据范围使用。

## 本批数据级验收

- 21 条源记录 → 21 个名单身份。关联 21 人，新增 21、复用 0。身份待核 0 条。
- 本批保留 0 条原始排名行；累计选手 47 人。固定的 UFC 335 仍为 13 场和 13 组历史交手检查。
- 导出后复跑首批题库 37/37 通过。对本批所有新档案核查了 15 个字段状态、身份来源、原始定位和来源引用。第二轮为同一执行者二次自审。

选手档案和名单分别建模。本批有可定位的 UFC 档案标识 21/21。职业和组织战绩有冲突或无法封闭历史范围时保留候选与已核逐场。按正文算法可确认 UFC 全历史总数 6/21。排名使用已核 2026-12-05 Meta 和 2026-12-08 媒体快照，历史清单以 2026-11-21 标记。 [rank_meta](https://www.ufc.com/rankings)、[rank_dates](https://rcmma.com/rankings/history/2026-12-05/)、[rank_media](https://www.ufc.com/rankings)、[raw_rank](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>)

## 逐字段覆盖

| 字段 | 分母 | 已核可答 | 部分可答 | 待核 | 未查到公开资料 | 来源不可访问 | 不适用 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 选手姓名 | 21 | 21 | 0 | 0 | 0 | 0 | 0 |
| 选手年龄 | 21 | 18 | 3 | 0 | 0 | 0 | 0 |
| 选手国籍与出生地 | 21 | 0 | 21 | 0 | 0 | 0 | 0 |
| 选手身高 | 21 | 19 | 1 | 0 | 1 | 0 | 0 |
| 选手臂展 | 21 | 18 | 2 | 0 | 1 | 0 | 0 |
| 常打量级 | 21 | 19 | 2 | 0 | 0 | 0 | 0 |
| 选手所属拳馆 | 21 | 0 | 15 | 1 | 5 | 0 | 0 |
| 职业MMA战绩 | 21 | 18 | 3 | 0 | 0 | 0 | 0 |
| UFC组织内战绩 | 21 | 6 | 13 | 2 | 0 | 0 | 0 |
| 选手当前排名 | 21 | 21 | 0 | 0 | 0 | 0 | 0 |
| 选手个人荣誉 | 21 | 0 | 13 | 0 | 8 | 0 | 0 |
| 选手技术特点 | 21 | 0 | 20 | 0 | 1 | 0 | 0 |
| 公开伤病信息 | 21 | 0 | 2 | 19 | 0 | 0 | 0 |
| 选手绰号与由来 | 21 | 0 | 17 | 1 | 3 | 0 | 0 |
| 选手教练 | 21 | 0 | 1 | 20 | 0 | 0 | 0 |

| 子项 | 有可用值／对象数 |
|---|---:|
| 完整生日 | 18/21 |
| 查询日年龄 | 18/21 |
| 计划比赛年龄 | 0/21 |
| 实际比赛年龄 | 0/21 |
| 已记录历史训练关系 | 1/21 |
| 当前拳馆 | 0/21 |
| Meta 榜名次或冠军状态 | 5/21 |
| 媒体榜名次或冠军状态 | 5/21 |
| 历史榜原值 | 0/21 |
| 有跨场技术观察 | 12/21 |
| 绰号 | 17/21 |
| 有可追溯绰号说明 | 0/21 |
| 有已核历史指导关系 | 1/21 |
| 当前主教练 | 0/21 |
| 本场实际角落 | 0/21 |
| 公开伤病披露 | 2/21 |
| 已有明确康复证据 | 0/21 |

## 中国组选手边界复测

- 石铭的名单身份通过 UFC 档案确认，未强行生成 ESPN 和咪咕 ID。2026-05-29 对 Puja Tomar 的胜利和 2025-08-22 对 Bruna Brasil 的失利都有官方称重中的正赛标签和最终赛果。2024-11-23 对 Feng Xiaocan 的选拔决赛单列。完整组织内生涯数仍待核。 [step5_pilot_s](https://www.ufc.com/athlete/ming-shi)、[step5_raw_cn_6](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>)、[step5_pilot_s_weigh_loss](https://www.ufc.com/news/official-weigh-in-results-road-to-ufc-season-4-semifinals-shi-vs-brasil)、[step5_pilot_s_loss](https://www.ufc.com/news/road-to-ufc-live-results-season-4-semifinals-shi-vs-brasil-recaps-official-scorecards-interviews-shanghai)、[step5_pilot_s_weigh_win](https://www.ufc.com/news/official-weigh-in-results-road-to-ufc-season-5-opening-rounds)、[step5_pilot_s_win](https://www.ufc.com/news/road-to-ufc-season-5-results-scorecards-opening-rounds-day-2)
- 「扎提」通过本人公开姓名和 Treston Vines 对手与官方档案相连，身份为伊力扎提·买买提江。2026-08-28 为同卡正式 UFC 中量级赛事，赛果为平局。完整战绩留证据范围。 [step5_ufc_yili](https://www.ufc.com/athlete/yilizhati-maimaitijiang)、[step5_yili_name](https://www.douyin.com/video/7662207463978116197)、[step5_raw_cn_11](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>)、[step5_yili_full_zh](https://m.thepaper.cn/newsDetail_forward_33961987)、[step5_yili_class](https://www.ufc.com/news/official-weigh-results-road-ufc-season-5-semifinals)、[step5_yili_result](https://www.ufc.com/event/road-to-ufc-season-5-semifinals)

## 逐人核验

| 稳定 ID | 中英文名 | UFC／ESPN | 组内原始定位 | 职业战绩 | UFC 战绩 | 排名 | 六项长尾状态 |
|---|---|---|---|---|---|---|---|
| espn:4350762 | 张伟丽／Zhang Weili | [step5_ufc_4350762](https://www.ufc.com/athlete/zhang-weili)、[step5_raw_cn_0](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[0] | 已核实 | 已核实 | 已核实 | 部分核实／部分核实／部分核实／待核／部分核实／待核 |
| espn:3151289 | 宋亚东／Song Yadong | [step5_ufc_3151289](https://www.ufc.com/athlete/song-yadong)、[step5_raw_cn_1](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[1] | 已核实 | 部分核实 | 已核实 | 部分核实／未查到公开资料／部分核实／待核／部分核实／部分核实 |
| espn:3095328 | 李景亮／Li Jingliang | [step5_ufc_3095328](https://www.ufc.com/athlete/li-jingliang)、[step5_raw_cn_2](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[2] | 已核实 | 已核实 | 已核实 | 部分核实／部分核实／部分核实／部分核实／部分核实／待核 |
| espn:4275487 | 闫晓楠／Yan Xiaonan | [step5_ufc_4275487](https://www.ufc.com/athlete/yan-xiaonan)、[step5_raw_cn_3](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[3] | 已核实 | 已核实 | 已核实 | 部分核实／未查到公开资料／部分核实／待核／未查到公开资料／待核 |
| espn:4845284 | 张名扬／Zhang Mingyang | [step5_ufc_4845284](https://www.ufc.com/athlete/zhang-mingyang)、[step5_raw_cn_4](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[4] | 已核实 | 部分核实 | 已核实 | 部分核实／部分核实／部分核实／待核／部分核实／待核 |
| espn:4215200 | 王聪／Wang Cong | [step5_ufc_4215200](https://www.ufc.com/athlete/wang-cong)、[step5_raw_cn_5](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[5] | 已核实 | 部分核实 | 已核实 | 部分核实／未查到公开资料／部分核实／待核／部分核实／待核 |
| ufc:ming-shi | 石铭／Shi Ming | [step5_pilot_s](https://www.ufc.com/athlete/ming-shi)、[step5_pilot_raw_s_0](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[6] | 部分核实 | 待核 | 已核实 | 待核／部分核实／部分核实／待核／待核／待核 |
| espn:4405109 | 苏木达尔基／Sumudaerji | [step5_ufc_4405109](https://www.ufc.com.br/athlete/su-mudaerji)、[step5_raw_cn_7](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[7] | 已核实 | 待核 | 已核实 | 未查到公开资料／部分核实／未查到公开资料／待核／部分核实／待核 |
| espn:5292011 | 刘策／Liu Ce | [step5_ufc_5292011](https://www.ufc.com/athlete/liu-ce)、[step5_raw_cn_8](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[8] | 已核实 | 已核实 | 已核实 | 未查到公开资料／部分核实／部分核实／待核／部分核实／待核 |
| espn:4773371 | 茸主／Rongzhu | [step5_ufc_4773371](https://www.ufc.com/athlete/rong-zhu)、[step5_raw_cn_9](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[9] | 已核实 | 部分核实 | 已核实 | 未查到公开资料／部分核实／部分核实／待核／部分核实／待核 |
| espn:4894925 | 益扎／Yizha | [step5_ufc_4894925](https://www.ufc.com/athlete/yi-zha)、[step5_raw_cn_10](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[10] | 已核实 | 部分核实 | 已核实 | 未查到公开资料／部分核实／部分核实／待核／未查到公开资料／待核 |
| ufc:yilizhati-maimaitijiang | 伊力扎提·买买提江／Yilizhati Maimaitijiang | [step5_ufc_yili](https://www.ufc.com/athlete/yilizhati-maimaitijiang)、[step5_yili_name](https://www.douyin.com/video/7662207463978116197) | $.UFC中国选手[11] | 部分核实 | 部分核实 | 已核实 | 部分核实／未查到公开资料／部分核实／待核／部分核实／待核 |
| espn:5145405 | 朱康杰／Zhu Kangjie | [step5_ufc_5145405](https://www.ufc.com/athlete/zhu-kangjie)、[step5_raw_cn_12](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[12] | 部分核实 | 部分核实 | 已核实 | 部分核实／未查到公开资料／部分核实／部分核实／部分核实／待核 |
| espn:4894864 | 肖龙／Xiao Long | [step5_ufc_4894864](https://www.ufc.com/athlete/xiao-long)、[step5_raw_cn_13](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[13] | 已核实 | 部分核实 | 已核实 | 部分核实／部分核实／部分核实／待核／未查到公开资料／待核 |
| espn:4813565 | 丁猛／Ding Meng | [step5_ufc_4813565](https://www.ufc.com/athlete/ding-meng)、[step5_raw_cn_14](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[14] | 已核实 | 部分核实 | 已核实 | 部分核实／未查到公开资料／部分核实／待核／部分核实／待核 |
| espn:5138994 | 太依拉克／Nueraji Taiyilake | [step5_ufc_5138994](https://www.ufc.com/athlete/taiyilake-nueraji)、[step5_raw_cn_15](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[15] | 已核实 | 部分核实 | 已核实 | 未查到公开资料／未查到公开资料／部分核实／待核／部分核实／待核 |
| espn:3154389 | 阿拉腾黑力／Alatengheili | [step5_ufc_3154389](https://www.ufc.com/athlete/heili-alateng)、[step5_raw_cn_16](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[16] | 已核实 | 部分核实 | 已核实 | 部分核实／未查到公开资料／部分核实／待核／部分核实／待核 |
| espn:3956295 | 熊竞楠／Xiong Jingnan | [step5_ufc_3956295](https://www.ufc.com/athlete/xiong-jingnan)、[step5_raw_cn_17](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[17] | 已核实 | 已核实 | 已核实 | 部分核实／部分核实／部分核实／待核／部分核实／待核 |
| espn:4284870 | 宋克南／Song Kenan | [step5_ufc_4284870](https://www.ufc.com/athlete/song-kenan)、[step5_raw_cn_18](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[18] | 已核实 | 已核实 | 已核实 | 部分核实／部分核实／部分核实／待核／部分核实／待核 |
| espn:4389085 | 傲日其楞／Aoriqileng | [step5_ufc_4389085](https://www.ufc.com/athlete/aoriqileng)、[step5_raw_cn_19](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[19] | 已核实 | 部分核实 | 已核实 | 部分核实／部分核实／部分核实／待核／部分核实／待核 |
| espn:4781218 | 沙依兰／Shayilan Nuerdanbieke | [step5_ufc_4781218](https://www.ufc.com/athlete/shayilan-nuerdanbieke)、[step5_raw_cn_20](</Users/lk125/Desktop/爬取数据/UFC/审核资料/UFC运动员信息.json>) | $.UFC中国选手[20] | 已核实 | 部分核实 | 已核实 | 部分核实／部分核实／部分核实／待核／部分核实／待核 |

## 缺项和复测

长尾顺序为拳馆、荣誉、技术特点、伤病、绰号与由来、教练。档案列示与实际现任关系按证据时点区分。未取得明确公开事实的子项保留缺值或待核。无结果的正赛不以平局替代。

扩充数据 SHA-256 为 `0c7d862c932f1dd6c13d84ad2685359b856d5d262997e1b7135efe441cc0a2a5`。继承数据文件的 SHA-256 为 `02a6dd31bec1794cf18e5abfddc4ce047d1f6b02e5fb6cd0187074aa17656b4e`。
