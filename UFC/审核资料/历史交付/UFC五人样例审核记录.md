# UFC 五人样例审核记录

核验日期 2026-12-10（北京时间）。第一轮验证导出结构和关联，第二轮由同一执行者二次自审。

## 审核结论

导出重读通过。数据包含 5 个身份、75 个个人字段、1 组交手、51 条来源登记和 275 个可逐项追溯的值或空值节点。个人字段状态为 已核实 30 项、部分核实 27 项、待核 18 项。原 JSON 与第一步工作簿的 SHA-256 已复核。 归档时更新了本地引用路径。工作簿归档前的审核哈希和归档后的文件哈希均记录于增强 JSON。

- **可进入批量试跑的规则**。稳定 ID 去重、单位换算、计划赛日年龄、职业战绩 NC 独立展示、同人多榜、多量级排序和双方交手无序查找。佩雷拉的 UFC 逐场核验是完整样例。
- **需要补证据的字段**。其余四人的 UFC 组织内总战绩、部分榜别和 P4P、个人荣誉完整性、本场角落成员、技术弱项和恢复状态。格林当前拳馆另有两条互相冲突的官方档案记录。
- **阻止相关字段定稿的问题**。石铭缺官方级完整职业与组织内历史覆盖，出生城市和生日仍待核。对手历史或榜单覆盖不足时，保留限定范围，汇总或缺失名次继续为空。样例可进入批量规则试跑，缺证据子项继续暂缓发布。

## 必测案例

| 选手或对阵 | 字段 | 原值或预期 | 实际样例值 | 原始出处 | 二次自审 | 对下一步的影响 |
|---|---|---|---|---|---|---|
| 奥利维拉 | 职业MMA战绩 | 37-11-0，另有 NC=1 | 37 胜 11 负 0 平，1 场无结果 | [raw_o_0](#raw_o_0)、[o](#o)、[o_nc](#o_nc) | 两源前三项一致。Lentz 一场改判为 NC。 | 允许批量验证 W/L/D/NC 四列。 |
| 奥利维拉 | 年龄及出生地 | 生日应实际计算，UFC 档案出生地写 São Paulo | 2026-10-16 为 36、生日当天为 37。UFC 335 计划赛日 37。出生城市为 Guarujá。 | [raw_o_0](#raw_o_0)、[o_dob](#o_dob)、[card](#card)、[o](#o)、[o_birth](#o_birth) | 同州的精细地名来自 UFC 专题。年龄明确为当地计划日。 | 允许批量试算，保持日期与地名精度。 |
| 佩雷拉 | 排名 | 历史轻重量级第 1、重量级第 3 | 2026-11-21 两条历史行原样保留，榜型待核。2026-12-05 Meta 分别为第 1、第 3，2026-12-08 媒体轻重量级第 4。 | [raw_a_1](#raw_a_1)、[raw_a_2](#raw_a_2)、[rank_meta](#rank_meta)、[rank_date_cross](#rank_date_cross)、[rank_media](#rank_media)、[media_date_cross](#media_date_cross) | 保留同人多量级。旧榜独立存储，名次恰好相同仍保留不同来源及版次。 | 默认 Meta 只使用带榜别及日期的新证据。 |
| 佩雷拉 | 身高 | ESPN 193 cm，咪咕 194 cm | UFC 76 in × 2.54 = 193.04 cm，常规展示 193 cm。 | [raw_a_0](#raw_a_0)、[a](#a) | 核对显示精度，保留 194 cm 候选差异。 | 允许批量换算，差异保留。 |
| 佩雷拉 | UFC组织内战绩 | 只统计已完成的 UFC 正式比赛 | 从 UFC 268 首秀到 Freedom 250 的 13 场为 10 胜、3 负、0 平、0 NC。Gane 一场记负。 | [a](#a)、[a_highlight](#a_highlight)、[a_title](#a_title)、[a_gane](#a_gane)、[card](#card) | UFC 档案比赛卡片区域显示 Win，官方赛果及档案详述均明确该场告负。逐场去重后重新求和。 | 可作为完整覆盖用例。 |
| 金·格林与戈登 | 姓名和历史交手 | King Green 与 Bobby Green 为同人。前次可验交手为 NC。 | 2023-04-22 第一回合 4:35，双方均 NC，获胜者为空。反向传入两个 ID 返回同一条。UFC 335 仍单列为计划对阵。 | [kg_official](#kg_official)、[kg_event](#kg_event)、[preview](#preview)、[card](#card) | 官方称 2023 年为首战并描述本场为再战。只采信核实范围。 | 可试跑交手归并，职业全历史次数留空。 |
| 金·格林 | 拳馆 | 官方版本冲突需要候选 | 英文 Icon MMA，另一语言版本 Pinnacle MMA，当前采用值为空。 | [k](#k)、[k_gym_alt](#k_gym_alt) | 两页均无拳馆字段的生效时间。语言版本不足以裁决有效性。 | 暂停该选手当前拳馆发布。 |
| 石铭 | 身份、生日与出生城市 | 原条目仅有名单姓名 | 与 UFC Shi Ming 对齐。ESPN 和咪咕 ID、完整生日、出生城市留空。出生地记录中国黑龙江。 | [raw_s_0](#raw_s_0)、[s](#s)、[s_win](#s_win) | 核实名称和赛事，并检查档案地名精度。 | 可补有证据的身份与档案子项。 |
| 石铭 | UFC组织内战绩 | 第一步托马尔一场可计，布鲁娜一场的归属待核 | 第五季托马尔一胜，第四季布鲁娜一负，两场称重单均明确标注 UFC 正式对阵。冯萧灿为锦标赛决赛，单列。已核范围 1 胜 1 负，总数为空。 | [s_weigh_win](#s_weigh_win)、[s_win](#s_win)、[s_weigh_loss](#s_weigh_loss)、[s_loss](#s_loss)、[s_weigh_final](#s_weigh_final)、[s_final](#s_final)、[s](#s) | 新读到第四季称重公告，解决第一步的归属待核。Bruna Brasil 一致判定胜，以官方赛果及计分卡覆盖档案卡片 Win。 | 允许逐场分类试跑。全量历史覆盖完成后才填组织内总数。 |

## 逐字段核验

来源栏链接至文末登记。无完整证据的字段保留候选或原因。跨人比较采用同样的显示精度和口径。

### 查尔斯·奥利维拉（espn:2504169）

| 字段 | 原值或预期 | 实际样例值 | 原始出处 | 二次自审结论 | 对下一步的影响 |
|---|---|---|---|---|---|
| 选手姓名 | Charles Oliveira | 查尔斯·奥利维拉 / Charles Oliveira。别名 查尔斯-奥利维拉、C. Oliveira | [raw_o_0](#raw_o_0)、[o](#o)、[raw_o_1](#raw_o_1) | 已核实 | 规则可试跑，保留证据检查 |
| 选手年龄 | 1989/10/17、1989-10-17 | 生日 1989-10-17，查询日 37，UFC 335 计划赛日 37 | [raw_o_0](#raw_o_0)、[o](#o)、[o_dob](#o_dob)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手国籍与出生地 | 巴西，出生地点缺 | 出生地 Guarujá, São Paulo, Brazil，咪咕国籍标签 巴西 | [o](#o)、[o_birth](#o_birth)、[raw_o_0](#raw_o_0) | 部分核实。分别保留出生地、国籍候选和国家或地区标签。 | 只发布有证据的子项 |
| 选手身高 | 178 / 178cm | 70 in = 177.8 cm，展示 178 cm | [o](#o)、[raw_o_0](#raw_o_0) | 已核实 | 规则可试跑，保留证据检查 |
| 选手臂展 | 188 cm | 74 in = 187.96 cm，展示 188 cm | [o](#o)、[raw_o_0](#raw_o_0) | 已核实 | 规则可试跑，保留证据检查 |
| 常打量级 | 轻量级 | 轻量级，UFC 335 轻量级 BMF 头衔战 | [o](#o)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手所属拳馆 | 无独立字段 | Chute Boxe | [o](#o) | 已核实。来源是 UFC 档案列示的训练团队。该档案没有提供任职起止日期。 | 规则可试跑，保留证据检查 |
| 职业MMA战绩 | 37-11-0，NC 1 | 37 / 11 / 0 / 1（胜 / 负 / 平 / NC） | [raw_o_0](#raw_o_0)、[o](#o)、[o_nc](#o_nc) | 部分核实。职业 W/L/D 与 UFC 档案抬头一致。NC 依据原 JSON 和已找到的官方赛果，职业生涯全场覆盖未复核。 | 只发布有证据的子项 |
| UFC组织内战绩 | 无独立字段 | 总数空，已核局部 1 / 0 / 0 / 1 | [o_nc](#o_nc)、[o](#o)、[o_bonus](#o_bonus) | 待核。只纳入本轮能逐条验证的正式赛。当前采集范围不足以发布组织内总数。 | 该人组织内总数待历史覆盖核验 |
| 选手当前排名 | 2026-11-21 历史榜 | Meta 轻量级第 3、媒体 轻量级第 3 | [rank_meta](#rank_meta)、[rank_date_cross](#rank_date_cross)、[rank_media](#rank_media)、[media_date_cross](#media_date_cross)、[raw_o_1](#raw_o_1)、[raw_rank](#raw_rank) | 部分核实。首页可见日期与有日期存档交叉校验。没有适用榜单证据的量级单独留空。 | 只发布已核日期和榜别；缺的榜位保持空 |
| 选手个人荣誉 | 无独立字段 | UFC 轻量级冠军、Performance of the Night | [o_highlight](#o_highlight)、[o_bonus](#o_bonus) | 部分核实。仅列出本轮有可定位官方证据的荣誉，尚未穷尽历史。 | 只发布有证据的子项 |
| 选手技术特点 | Heart | 档案 Jiu-Jitsu，本轮所查多场 UFC 胜利体现出稳定的降服终结表现。 | [o](#o)、[raw_o_0](#raw_o_0)、[o_highlight](#o_highlight)、[o_bonus](#o_bonus) | 部分核实。档案风格与样本归纳单列，相对薄弱环节待核。 | 只发布有证据的子项 |
| 公开伤病信息 | 无独立字段 | 眉部受伤后退赛 | [o_injury](#o_injury) | 部分核实。只列本轮核实的历史公开披露，康复状态单独核实。 | 只发布有证据的子项 |
| 选手绰号与由来 | Do Bronxs | Do Bronxs，已有由来证据 | [raw_o_0](#raw_o_0)、[o](#o)、[preview](#preview)、[o_highlight](#o_highlight) | 已核实 | 规则可试跑，保留证据检查 |
| 选手教练 | 无独立字段 | Diego Lima | [o_coach](#o_coach) | 部分核实。仅证实历史关系。现任主教练和 UFC 335 角落名单待核。 | 只发布有证据的子项 |

### 亚历克斯·佩雷拉（espn:4705658）

| 字段 | 原值或预期 | 实际样例值 | 原始出处 | 二次自审结论 | 对下一步的影响 |
|---|---|---|---|---|---|
| 选手姓名 | Alex Pereira | 亚历克斯·佩雷拉 / Alex Pereira。别名 亚历克斯-佩雷拉、A. Pereira | [raw_a_0](#raw_a_0)、[a](#a)、[raw_a_1](#raw_a_1)、[raw_a_2](#raw_a_2) | 已核实 | 规则可试跑，保留证据检查 |
| 选手年龄 | 1987/7/7、1987-07-07 | 生日 1987-07-07，查询日 39，UFC 335 计划赛日 39 | [raw_a_0](#raw_a_0)、[a](#a)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手国籍与出生地 | 巴西，出生地点缺 | 出生地 São Bernardo do Campo, SP, Brazil，咪咕国籍标签 巴西 | [a](#a)、[raw_a_0](#raw_a_0) | 部分核实。分别保留出生地、国籍候选和国家或地区标签。 | 只发布有证据的子项 |
| 选手身高 | 193 / 194cm | 76 in = 193.04 cm，展示 193 cm | [a](#a)、[raw_a_0](#raw_a_0) | 已核实 | 规则可试跑，保留证据检查 |
| 选手臂展 | 201 cm | 79 in = 200.66 cm，展示 201 cm | [a](#a)、[raw_a_0](#raw_a_0) | 已核实 | 规则可试跑，保留证据检查 |
| 常打量级 | 重量级 | 重量级，UFC 335 重量级 | [a](#a)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手所属拳馆 | 无独立字段 | Teixeira MMA & Fitness — Bethel, CT | [a](#a) | 已核实。来源是 UFC 档案列示的训练团队。该档案没有提供任职起止日期。 | 规则可试跑，保留证据检查 |
| 职业MMA战绩 | 13-4-0，NC 0 | 13 / 4 / 0 / 0（胜 / 负 / 平 / NC） | [raw_a_0](#raw_a_0)、[a](#a) | 部分核实。职业 W/L/D 与 UFC 档案抬头一致。NC 依据原 JSON 和已找到的官方赛果，职业生涯全场覆盖未复核。 | 只发布有证据的子项 |
| UFC组织内战绩 | 无独立字段 | 10 / 3 / 0 / 0（胜 / 负 / 平 / NC） | [a](#a)、[a_highlight](#a_highlight)、[a_title](#a_title)、[a_gane](#a_gane) | 已核实 | 规则可试跑，保留证据检查 |
| 选手当前排名 | 2026-11-21 历史榜 | Meta 轻重量级第 1、Meta 重量级第 3、媒体 轻重量级第 4 | [rank_meta](#rank_meta)、[rank_date_cross](#rank_date_cross)、[rank_media](#rank_media)、[media_date_cross](#media_date_cross)、[raw_a_1](#raw_a_1)、[raw_rank](#raw_rank)、[raw_a_2](#raw_a_2) | 部分核实。首页可见日期与有日期存档交叉校验。没有适用榜单证据的量级单独留空。 | 只发布已核日期和榜别；缺的榜位保持空 |
| 选手个人荣誉 | 无独立字段 | UFC 中量级冠军、UFC 轻重量级冠军 | [a_highlight](#a_highlight)、[a](#a)、[a_title](#a_title) | 部分核实。仅列出本轮有可定位官方证据的荣誉，尚未穷尽历史。 | 只发布有证据的子项 |
| 选手技术特点 | 无标签 | 档案 Kickboxer，UFC 已核胜场中多次以 KO/TKO 结束比赛，档案将其列为踢拳手。 | [a](#a)、[raw_a_0](#raw_a_0)、[a_title](#a_title)、[a_highlight](#a_highlight) | 部分核实。档案风格与样本归纳单列，相对薄弱环节待核。 | 只发布有证据的子项 |
| 公开伤病信息 | 无独立字段 | 空 | [a](#a) | 待核。本轮未完成历史伤病及最新恢复信息检索；留空。 | 该值暂不采用，其他字段可继续 |
| 选手绰号与由来 | Poatan | Poatan，已有由来证据 | [a](#a)、[raw_a_0](#raw_a_0) | 已核实 | 规则可试跑，保留证据检查 |
| 选手教练 | 无独立字段 | Glover Teixeira、Plinio Cruz | [a_coach](#a_coach) | 部分核实。仅证实历史关系。现任主教练和 UFC 335 角落名单待核。 | 只发布有证据的子项 |

### 金·格林（espn:2502364）

| 字段 | 原值或预期 | 实际样例值 | 原始出处 | 二次自审结论 | 对下一步的影响 |
|---|---|---|---|---|---|
| 选手姓名 | King Green | 金·格林 / King Green。别名 金-格林、K. Green、Bobby Green | [raw_k_0](#raw_k_0)、[k](#k)、[kg_official](#kg_official)、[kg_event](#kg_event)、[preview](#preview) | 已核实 | 规则可试跑，保留证据检查 |
| 选手年龄 | 1986/9/9、1986-09-09 | 生日 1986-09-09，查询日 40，UFC 335 计划赛日 40 | [raw_k_0](#raw_k_0)、[k](#k)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手国籍与出生地 | 美国，出生地点缺 | 出生地 San Bernardino, CA, United States，咪咕国籍标签 美国 | [k](#k)、[raw_k_0](#raw_k_0) | 部分核实。分别保留出生地、国籍候选和国家或地区标签。 | 只发布有证据的子项 |
| 选手身高 | 178 / 178cm | 70 in = 177.8 cm，展示 178 cm | [k](#k)、[raw_k_0](#raw_k_0) | 已核实 | 规则可试跑，保留证据检查 |
| 选手臂展 | 180 cm | 71 in = 180.34 cm，展示 180 cm | [k](#k)、[raw_k_0](#raw_k_0) | 已核实 | 规则可试跑，保留证据检查 |
| 常打量级 | 轻量级 | 轻量级，UFC 335 协议体重 | [k](#k)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手所属拳馆 | 无独立字段 | 空 | [k](#k)、[k_gym_alt](#k_gym_alt) | 待核。UFC 档案两个版本对拳馆的记载冲突，且缺生效时间。 | 当前拳馆暂缓发布 |
| 职业MMA战绩 | 36-18-1，NC 1 | 36 / 18 / 1 / 1（胜 / 负 / 平 / NC） | [raw_k_0](#raw_k_0)、[k](#k)、[kg_official](#kg_official) | 部分核实。职业 W/L/D 与 UFC 档案抬头一致。NC 依据原 JSON 和已找到的官方赛果，职业生涯全场覆盖未复核。 | 只发布有证据的子项 |
| UFC组织内战绩 | 无独立字段 | 总数空，已核局部 0 / 0 / 0 / 1 | [kg_official](#kg_official)、[kg_event](#kg_event) | 待核。只纳入本轮能逐条验证的正式赛。当前采集范围不足以发布组织内总数。 | 该人组织内总数待历史覆盖核验 |
| 选手当前排名 | 原样例未匹配到榜单记录 | 空 | [rank_meta](#rank_meta)、[rank_media](#rank_media) | 待核。本轮网页证据未验证该选手所在榜单的完整范围，不能认定有名次或未上榜。 | 只发布已核日期和榜别；缺的榜位保持空 |
| 选手个人荣誉 | 无独立字段 | Performance of the Night | [k_award](#k_award) | 部分核实。仅列出本轮有可定位官方证据的荣誉，尚未穷尽历史。 | 只发布有证据的子项 |
| 选手技术特点 | Slams, well-rounded finisher | 档案 MMA | [k](#k)、[raw_k_0](#raw_k_0) | 部分核实。档案风格与样本归纳单列，相对薄弱环节待核。 | 只发布有证据的子项 |
| 公开伤病信息 | 无独立字段 | 空 | [k](#k) | 待核。本轮未完成历史伤病及最新恢复信息检索；留空。 | 该值暂不采用，其他字段可继续 |
| 选手绰号与由来 | 格林 | 空 | [raw_k_0](#raw_k_0)、[k](#k)、[preview](#preview) | 待核。King 已用于现役姓名。需要能说明历史绰号及命名背景的直接证据。 | 该值暂不采用，其他字段可继续 |
| 选手教练 | 无独立字段 | 空 | [k](#k) | 待核。已核资料未明示主教练或指定场次角落成员，保留待核。 | 该值暂不采用，其他字段可继续 |

### 杰瑞德·戈登（espn:3894823）

| 字段 | 原值或预期 | 实际样例值 | 原始出处 | 二次自审结论 | 对下一步的影响 |
|---|---|---|---|---|---|
| 选手姓名 | Jared Gordon | 杰瑞德·戈登 / Jared Gordon。别名 杰瑞德-戈登、贾里德·戈登、J. Gordon、贾里德-戈登 | [raw_j_0](#raw_j_0)、[j](#j) | 已核实 | 规则可试跑，保留证据检查 |
| 选手年龄 | 1988/9/6、1988-09-06 | 生日 1988-09-06，查询日 38，UFC 335 计划赛日 38 | [raw_j_0](#raw_j_0)、[j](#j)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手国籍与出生地 | 美国，出生地点缺 | 出生地 New York, NY, United States，咪咕国籍标签 美国 | [j](#j)、[raw_j_0](#raw_j_0) | 部分核实。分别保留出生地、国籍候选和国家或地区标签。 | 只发布有证据的子项 |
| 选手身高 | 175 / 175cm | 69 in = 175.26 cm，展示 175 cm | [j](#j)、[raw_j_0](#raw_j_0) | 已核实 | 规则可试跑，保留证据检查 |
| 选手臂展 | 173 cm | 68 in = 172.72 cm，展示 173 cm | [j](#j)、[raw_j_0](#raw_j_0) | 已核实 | 规则可试跑，保留证据检查 |
| 常打量级 | 轻量级 | 轻量级，UFC 335 协议体重 | [j](#j)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手所属拳馆 | 无独立字段 | Kill Cliff FC | [j](#j)、[j_gym_old](#j_gym_old) | 已核实。来源是 UFC 档案列示的训练团队。该档案没有提供任职起止日期。 | 规则可试跑，保留证据检查 |
| 职业MMA战绩 | 21-10-0，NC 1 | 21 / 10 / 0 / 1（胜 / 负 / 平 / NC） | [raw_j_0](#raw_j_0)、[j_record](#j_record)、[kg_official](#kg_official) | 部分核实。职业 W/L/D 与 UFC 档案抬头一致。NC 依据原 JSON 和已找到的官方赛果，职业生涯全场覆盖未复核。 | 只发布有证据的子项 |
| UFC组织内战绩 | 无独立字段 | 总数空，已核局部 1 / 0 / 0 / 1 | [kg_official](#kg_official)、[kg_event](#kg_event)、[j_win](#j_win)、[j](#j) | 待核。只纳入本轮能逐条验证的正式赛。当前采集范围不足以发布组织内总数。 | 该人组织内总数待历史覆盖核验 |
| 选手当前排名 | 原样例未匹配到榜单记录 | 空 | [rank_meta](#rank_meta)、[rank_media](#rank_media) | 待核。本轮网页证据未验证该选手所在榜单的完整范围，不能认定有名次或未上榜。 | 只发布已核日期和榜别；缺的榜位保持空 |
| 选手个人荣誉 | 无独立字段 | 空 | [j](#j) | 待核。检索了 UFC 档案及戈登对莫伊塞斯的赛事结果，未核到可采用的奖项公告。继续查历年奖金档案。 | 该值暂不采用，其他字段可继续 |
| 选手技术特点 | Boxing and carido | 档案 Freestyle | [j](#j)、[raw_j_0](#raw_j_0) | 部分核实。档案风格与样本归纳单列，相对薄弱环节待核。 | 只发布有证据的子项 |
| 公开伤病信息 | 无独立字段 | 赛事方确认因健康问题退赛 | [j_withdraw](#j_withdraw) | 部分核实。只列本轮核实的历史公开披露，康复状态单独核实。 | 只发布有证据的子项 |
| 选手绰号与由来 | Flash | Flash，由来待核 | [j](#j)、[raw_j_0](#raw_j_0)、[j_gym_old](#j_gym_old) | 部分核实 | 只发布有证据的子项 |
| 选手教练 | 无独立字段 | 空 | [j](#j) | 待核。已核资料未明示主教练或指定场次角落成员，保留待核。 | 该值暂不采用，其他字段可继续 |

### 石铭（ufc:ming-shi）

| 字段 | 原值或预期 | 实际样例值 | 原始出处 | 二次自审结论 | 对下一步的影响 |
|---|---|---|---|---|---|
| 选手姓名 | 石铭 | 石铭 / Shi Ming。别名 无样例 | [raw_s_0](#raw_s_0)、[s](#s) | 已核实 | 规则可试跑，保留证据检查 |
| 选手年龄 | 无生日 | 生日 待核，查询日 待核，UFC 335 计划赛日 不适用 | [s](#s)、[card](#card) | 部分核实。官网年龄只是档案观察值。 | 只发布有证据的子项 |
| 选手国籍与出生地 | 无标签，出生地点缺 | 出生地 Heilongjiang, China，咪咕国籍标签 待核 | [s](#s)、[raw_s_0](#raw_s_0) | 部分核实。分别保留出生地、国籍候选和国家或地区标签。 | 只发布有证据的子项 |
| 选手身高 | 缺 | 62 in = 157.48 cm，展示 157 cm | [s](#s)、[s_measure](#s_measure) | 已核实。与另一个标注英寸单位的公开档案交叉核验。保留 UFC 原数值。 | 规则可试跑，保留证据检查 |
| 选手臂展 | 缺 | 60 in = 152.4 cm，展示 152 cm | [s](#s)、[s_measure](#s_measure) | 已核实。与另一个标注英寸单位的公开档案交叉核验。保留 UFC 原数值。 | 规则可试跑，保留证据检查 |
| 常打量级 | 缺 | 女子草量级，UFC 335 不适用 | [s](#s)、[card](#card) | 已核实 | 规则可试跑，保留证据检查 |
| 选手所属拳馆 | 无独立字段 | 空 | [s](#s) | 待核。UFC 档案提到上海 UFC Performance Institute，未明确当前日常拳馆。 | 该值暂不采用，其他字段可继续 |
| 职业MMA战绩 | 缺 | 18 / 6 / 0 / 待核（胜 / 负 / 平 / NC） | [s](#s) | 部分核实。观察到的官方档案职业战绩。无结果次数待核。 | 只发布有证据的子项 |
| UFC组织内战绩 | 无独立字段 | 总数空，已核局部 1 / 1 / 0 / 0 | [s_weigh_loss](#s_weigh_loss)、[s_loss](#s_loss)、[s_weigh_win](#s_weigh_win)、[s_win](#s_win) | 待核。只纳入本轮能逐条验证的正式赛。当前采集范围不足以发布组织内总数。 | 该人组织内总数待历史覆盖核验 |
| 选手当前排名 | 原样例未匹配到榜单记录 | 空 | [rank_meta](#rank_meta)、[rank_media](#rank_media) | 待核。本轮网页证据未验证该选手所在榜单的完整范围，不能认定有名次或未上榜。 | 只发布已核日期和榜别；缺的榜位保持空 |
| 选手个人荣誉 | 无独立字段 | 精英之路第三季女子草量级冠军、Performance of the Night | [s_final](#s_final)、[s_weigh_final](#s_weigh_final)、[s_bonus](#s_bonus) | 部分核实。仅列出本轮有可定位官方证据的荣誉，尚未穷尽历史。 | 只发布有证据的子项 |
| 选手技术特点 | 无标签 | 档案 Wrestler | [s](#s)、[raw_s_0](#raw_s_0) | 部分核实。档案风格与样本归纳单列，相对薄弱环节待核。 | 只发布有证据的子项 |
| 公开伤病信息 | 无独立字段 | 空 | [s](#s) | 待核。本轮未完成历史伤病及最新恢复信息检索；留空。 | 该值暂不采用，其他字段可继续 |
| 选手绰号与由来 | 缺 | 空 | [s](#s) | 待核。UFC 档案提及职业为医师，不能据此生成绰号或命名背景。 | 该值暂不采用，其他字段可继续 |
| 选手教练 | 无独立字段 | 空 | [s](#s) | 待核。已核资料未明示主教练或指定场次角落成员，保留待核。 | 该值暂不采用，其他字段可继续 |

## 来源登记

<a id="req"></a>
- **req** 飞书《UFC观赛智能体 字段数据要求》，定位 选手信息章节。15 项个人维度及 1 项双方交手维度。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://my.feishu.cn/wiki/TKbJwNCB5ifagwkU5nNcD6q6nvf#ScU7dvJFlo0GdDxdgwMc5fMTnhc)

<a id="map"></a>
- **map** 第一步字段对照工作簿，定位 字段对照!B10:F25；样例证据!B9:N28。字段路径、样例、审核规则和例外。以本轮重新取得的原始证据修订样例结论。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC选手信息字段对照表.xlsx)

<a id="raw_rank"></a>
- **raw_rank** 原 JSON 榜单文件说明，定位 $.数据来源.UFC排名。2026-11-21 版历史快照。源说明未给出榜单类型。 资料日期 2026-11-21，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="card"></a>
- **card** UFC 335 官方赛事页，定位 Main Card / Las Vegas / King Green vs Jared Gordon。拉斯维加斯当地 2026-12-12 已排赛。奥利维拉对洛佩斯，佩雷拉对帕夫洛维奇，格林对戈登为协议体重对阵。 资料日期 2026-12-12，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/event/ufc-335)

<a id="preview"></a>
- **preview** UFC 335 官方逐场前瞻，定位 King Green vs Jared Gordon；BMF 主赛；佩雷拉联合主赛。关联格林新旧姓名，说明格林与戈登 2023 年第一战为无结果及 UFC 335 再战。也说明佩雷拉转战重量级。 资料日期 2026-12-12，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/fight-fight-preview-ufc-335-oliveira-vs-lopes)

<a id="rank_policy"></a>
- **rank_policy** UFC 与 Meta 的榜单公告，定位 榜单方法和更新规则。Meta 榜是官方数据模型榜，独立于媒体投票榜。 资料日期 2026-06-22，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/ufc-and-meta-unveil-meta-ufc-rankings)

<a id="rank_meta"></a>
- **rank_meta** UFC 官网 Meta 榜，定位 All Meta Rankings / Lightweight、Light Heavyweight、Heavyweight；页面底部双榜更新日期。轻量级奥利维拉第 3，轻重量级佩雷拉第 1，重量级佩雷拉第 3。页面显示 12 月 5 日与 8 日两个更新时间。 资料日期 2026-12-05，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/rankings?id=%3Fredirect)

<a id="rank_media"></a>
- **rank_media** UFC 官网媒体榜，定位 All Rankings / Lightweight、Light Heavyweight；页面底部双榜更新日期。轻量级奥利维拉第 3，轻重量级佩雷拉第 4。 资料日期 2026-12-08，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/rankings?id=%3Fredirect)

<a id="rank_date_cross"></a>
- **rank_date_cross** 双榜日期交叉核对，定位 2026-12-05 历史 Meta 榜。将官网并列显示的 12 月 5 日日期对应到 Meta 榜。榜位以 UFC 原页为准。 资料日期 2026-12-05，核验 2026-12-10T10:42+08:00。[原页面](https://rcmma.com/rankings/history/2026-12-05/)

<a id="media_date_cross"></a>
- **media_date_cross** 赛后双榜更新报道，定位 关于 UFC.com 媒体榜更新时间。明确 UFC 官网媒体榜更新时间为 2026-12-08。 资料日期 2026-12-08，核验 2026-12-10T10:41+08:00。[原页面](https://pop-mma.com/news/ufc-rankings-after-saudi-arabia-kopylov-no-10-adesanya-drops/)

<a id="o"></a>
- **o** UFC 奥利维拉档案，定位 选手抬头、Info、Q&A 的比赛史。Charles Oliveira，37-11-0 W-L-D，档案轻量级、São Paulo、Chute Boxe、70 与 74（Height、Reach），年龄栏 37。Q&A 列 2011 年 Lentz 无结果及 2025 年 Gamrot 胜。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/athlete/charles-oliveira?language_content_entity=en-zxx)

<a id="a"></a>
- **a** UFC 佩雷拉档案，定位 选手抬头、Info、UFC 268 至 Freedom 250 逐场叙述、绰号自述。Alex Pereira，13-4-0 W-L-D。重量级。出生地 São Bernardo do Campo，Teixeira MMA & Fitness。身高 76，臂展 79。年龄栏 39。Q&A 包含 13 场 UFC 结果。表示 Poatan 为原住民名称。 资料日期 未标注，核验 2026-12-10T10:42+08:00。[原页面](https://www.ufc.com/athlete/alex-pereira)

<a id="k"></a>
- **k** UFC 格林档案（英文主页面），定位 选手抬头、Info、Q&A 的对戈登赛果。King Green，36-18-1 W-L-D。轻量级，San Bernardino，Icon MMA，身高 70，臂展 71，年龄栏 40。2023-04-22 的交手为 NC。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/athlete/king-green)

<a id="k_gym_alt"></a>
- **k_gym_alt** UFC 格林档案（另一语言参数版本），定位 Info / Trains at。此版本显示 Pinnacle MMA，和英文主页面不同，字段没有生效日期。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/athlete/king-green?language_content_entity=ko)

<a id="j"></a>
- **j** UFC 戈登档案，定位 选手抬头、Info。Jared Gordon，Flash，轻量级，New York, NY，Kill Cliff FC，身高 69，臂展 68，年龄栏 38，档案风格 Freestyle。 资料日期 未标注，核验 2026-12-10T10:42+08:00。[原页面](https://www.ufc.com/athlete/jared-gordon?language_content_entity=en&page=6)

<a id="j_record"></a>
- **j_record** UFC 戈登战绩档案，定位 选手抬头 / W-L-D。档案职业胜负平为 21-10-0。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/athlete/jared-gordon?page=1)

<a id="s"></a>
- **s** UFC 石铭档案，定位 Info、fighter facts、Q&A。Shi Ming，女子草量级，18-6-0 W-L-D。出生地 Heilongjiang, China，档案年龄 31，Height 62，Reach 60，风格 Wrestler。Q&A 描述 Bruna Brasil 胜石铭，部分赛卡标签显示 Win。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/athlete/ming-shi)

<a id="o_dob"></a>
- **o_dob** 佛罗里达州体育委员会赛果文档，定位 第 1 页 UFC Orlando / Charles Oliveira。该行完整出生日期 1989-10-17。 资料日期 2015-12-19，核验 2026-12-10T10:41+08:00。[原页面](https://www2.myfloridalicense.com/pro/sbc/documents/12-19-2015_ufc_results.pdf#page=1)

<a id="o_nc"></a>
- **o_nc** UFC 奥利维拉对伦茨改判公告，定位 Charles Oliveira vs Nik Lentz / 改判段。宾州体育委员会将提交胜改为无结果。 资料日期 2011-06-26，核验 2026-12-10T10:41+08:00。[原页面](https://jp.ufc.com/news/oliveira-lentz-result-changed-no-contest)

<a id="o_birth"></a>
- **o_birth** UFC 里约赛事选手背景，定位 Charles Oliveira / Birthplace。官方专题明确出生地为 Guarujá, São Paulo, Brazil。 资料日期 未标注，核验 2026-12-10T10:45+08:00。[原页面](https://www.ufc.com/news/homefield-advantage-oliveira-brazilians-ufc-rio)

<a id="s_measure"></a>
- **s_measure** OctagonStats 石铭档案，定位 Height / Reach。把官网同样的两个数值明确列为 5 英尺 2 英寸和 60 英寸，仅用于核对量纲。 资料日期 未标注，核验 2026-12-10T10:45+08:00。[原页面](https://octagonstats.com/fighter/shi-ming/)

<a id="o_highlight"></a>
- **o_highlight** UFC 奥利维拉职业回顾，定位 Career Highlights／Title Wins／Nickname。介绍 UFC 轻量级头衔、不同比赛的降服胜和绰号起源。该文使用 Do Bronx 拼写。 资料日期 2023-10-10，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/charles-oliveiras-career-highlights-title-wins-best-submissions)

<a id="o_bonus"></a>
- **o_bonus** UFC 2025 奖金公告汇编，定位 UFC Fight Night: Oliveira vs Fiziev / Performance Of The Night: Charles Oliveira。对马特乌什·加姆罗特一场获得当晚最佳表现奖金。原合集部分配图说明量级不用于本样例。 资料日期 2025-10-11，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/bonus-coverage-2025-performance-fight-of-the-night)

<a id="o_injury"></a>
- **o_injury** UFC 294 退赛发布会摘要，定位 Dana White 确认 Oliveira 退赛段。公开披露奥利维拉眉部受伤，退出 UFC 294。公告没有给出正式恢复日期。 资料日期 2023-10-21，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/dana-white-gives-update-ufc-294-recaps-season-7-dwcs)

<a id="o_coach"></a>
- **o_coach** UFC 奥利维拉 UFC 262 赛前报道，定位 2018 年转入 Chute Boxe Diego Lima 受训段。该报道把 2018 年后的训练与 Diego Lima 联系起来，可证历史关系。 资料日期 2021-05-15，核验 2026-12-10T10:41+08:00。[原页面](https://jp.ufc.com/news/charles-oliveiras-time-has-arrived-main-event-do-bronx-ufc-262)

<a id="a_gane"></a>
- **a_gane** UFC Freedom 250 官方赛果，定位 Ciryl Gane vs Alex Pereira。Gane 第二回合 1:27 TKO 战胜佩雷拉。正文与佩雷拉档案 Q&A 相符。 资料日期 2026-06-14，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/ufc-freedom-250-results-highlights-interviews)

<a id="a_title"></a>
- **a_title** UFC 320 官方赛果与计分卡，定位 Alex Pereira vs Magomed Ankalaev。佩雷拉夺回轻重量级头衔。 资料日期 2025-10-04，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/ufc-320-ankalaev-vs-pereira-2-official-scorecards-las-vegas)

<a id="a_highlight"></a>
- **a_highlight** UFC 佩雷拉职业回顾，定位 早期战绩到 UFC 295 的比赛回顾。列出 UFC 首秀、连续获胜及两量级冠军路径，可与档案 Q&A 逐场对读。 资料日期 未标注，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/alex-pereira-career-highlights-journey-belt-middleweight-light-heavyweight-ufc)

<a id="a_coach"></a>
- **a_coach** UFC 287 赛前佩雷拉专访，定位 UFC 281 角落团队回忆。报道明确 Glover Teixeira 当时在 UFC 281 对阵中提供场边指导，并明确 Plinio Cruz 是其教练之一。 资料日期 2022-11-12，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/alex-pereira-lightning-strikes-twice-main-event-ufc-287)

<a id="kg_official"></a>
- **kg_official** 格林对戈登 UFC 官方计分卡，定位 Bobby Green vs Jared Gordon / Official Result。2023-04-22，第一回合 4:35，无结果，意外碰头。 资料日期 2023-04-22，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/official-judges-scorecards-ufc-fight-night-pavlovich-vs-blaydes)

<a id="kg_event"></a>
- **kg_event** 格林对戈登历史 UFC 赛事页，定位 Main Card / King Green vs Jared Gordon。赛事页使用现在的 King Green 名称，双方均标示 No Contest。 资料日期 2023-04-22，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/event/ufc-fight-night-april-22-2023)

<a id="k_award"></a>
- **k_award** UFC 329 奖金公告，定位 Performance Of The Night: King Green。授予格林该场赛事的最佳表现奖金。 资料日期 2026-07-11，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/index.php/news/bonus-coverage-ufc-329-mcgregor-vs-holloway-2)

<a id="j_gym_old"></a>
- **j_gym_old** UFC 戈登本人访谈，定位 谈及 Paul Felder 与 Roufus Sport 的问答。他在采访时表示加入 Roufus Sport，报道中使用 The Flash。该历史关系与后来档案不同。 资料日期 2018-12-13，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/jared-gordon-i-deserve-be-here)

<a id="j_withdraw"></a>
- **j_withdraw** UFC 211 戈登退赛说明，定位 Gordon 退赛说明。公告确认健康问题导致戈登退出当场。这里没有进一步采用具体诊断或恢复结论。 资料日期 2017-05-13，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/gordon-out-ufc-211-featherweight-fight)

<a id="j_win"></a>
- **j_win** UFC 戈登对莫伊塞斯官方赛果，定位 Jared Gordon vs Thiago Moisés。戈登第一回合获胜，作为逐场核验样例。 资料日期 2025-05-17，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/prelim-results-highlights-winner-interviews-ufc-fight-night-burns-vs-morales-apex-las-vegas)

<a id="s_weigh_win"></a>
- **s_weigh_win** 精英之路第五季官方称重，定位 Day 2 / Main Event。石铭对 Puja Tomar 明确标为 UFC 女子草量级正式对阵。 资料日期 2026-05-29，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/official-weigh-in-results-road-to-ufc-season-5-opening-rounds)

<a id="s_win"></a>
- **s_win** 精英之路第五季官方赛果，定位 Shi Ming vs Puja Tomar。石铭第一回合 3:12 降服胜。 资料日期 2026-05-29，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/road-to-ufc-season-5-results-scorecards-opening-rounds-day-2)

<a id="s_weigh_loss"></a>
- **s_weigh_loss** 精英之路第四季官方称重，定位 Official Weights / Episode 6。石铭对 Bruna Brasil 明确标为 UFC 草量级正式对阵。 资料日期 2025-08-22，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/official-weigh-in-results-road-to-ufc-season-4-semifinals-shi-vs-brasil)

<a id="s_loss"></a>
- **s_loss** 精英之路第四季官方赛果及计分卡，定位 Episode 6 / Shi Ming vs Bruna Brasil。Bruna Brasil 三回合一致判定获胜。 资料日期 2025-08-22，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/road-to-ufc-live-results-season-4-semifinals-shi-vs-brasil-recaps-official-scorecards-interviews-shanghai)

<a id="s_weigh_final"></a>
- **s_weigh_final** UFC 澳门官方称重，定位 Women’s Strawweight RTU Tournament Final。石铭对冯萧灿标为精英之路女子草量级锦标赛决赛。 资料日期 2024-11-23，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/official-weigh-results-ufc-macau-fight-night-yan-figueiredo)

<a id="s_final"></a>
- **s_final** UFC 澳门官方计分卡，定位 Road To UFC Strawweight Final / Shi Ming vs Feng Xiaocan。石铭赢得 2024 年锦标赛决赛。 资料日期 2024-11-23，核验 2026-12-10T10:41+08:00。[原页面](https://www.ufc.com/news/official-judges-scorecards-ufc-macau-yan-vs-figueiredo)

<a id="s_bonus"></a>
- **s_bonus** UFC 2024 年奖金公告汇编，定位 UFC Macau / Performance Of The Night: Shi Ming。UFC 澳门当晚石铭获得最佳表现奖金。 资料日期 2024-11-23，核验 2026-12-10T10:42+08:00。[原页面](https://www.ufc.com/news/bonus-coverage-2024-performance-fight-of-the-night?language_content_entity=en)

<a id="stats_access"></a>
- **stats_access** UFCStats 可用性检查，定位 选手索引页。此前页面返回浏览器校验，本轮直接访问超时。未使用该索引判断历史完整性。 资料日期 未标注，核验 2026-12-10T10:40:39+08:00。[原页面](https://www.ufcstats.com/statistics/fighters?char=a)

<a id="raw_o_0"></a>
- **raw_o_0** UFC运动员信息.json，定位 $.主赛[0].选手[0]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_o_1"></a>
- **raw_o_1** UFC运动员信息.json，定位 $.UFC排名选手.量级列表[3].选手[3]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_a_0"></a>
- **raw_a_0** UFC运动员信息.json，定位 $.主赛[1].选手[0]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_a_1"></a>
- **raw_a_1** UFC运动员信息.json，定位 $.UFC排名选手.量级列表[6].选手[1]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_a_2"></a>
- **raw_a_2** UFC运动员信息.json，定位 $.UFC排名选手.量级列表[7].选手[3]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_k_0"></a>
- **raw_k_0** UFC运动员信息.json，定位 $.主赛[3].选手[0]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_j_0"></a>
- **raw_j_0** UFC运动员信息.json，定位 $.主赛[3].选手[1]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

<a id="raw_s_0"></a>
- **raw_s_0** UFC运动员信息.json，定位 $.UFC中国选手[6]。已按 ESPN ID 或石铭的名单位置定位原条目。保留姓名及当前分组。 资料日期 未标注，核验 2026-12-10T10:40+08:00。[本地来源](../审核资料/UFC运动员信息.json)

