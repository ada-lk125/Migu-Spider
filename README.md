# Migu-Spider

咪咕体育历史数据、中文问答查询和交付素材。足球、篮球榜单按赛事独立维护，覆盖赛季、来源和截止日以各目录的验收报告为准。UFC 和球星图片单独交付。

## 找数据

| 项目 | 交付入口 | 内容 |
| --- | --- | --- |
| 欧洲五大联赛 | [英超](英超/) · [西甲](西甲/当前交付/) · [意甲](意甲/当前交付/) · [德甲](德甲/当前交付/) · [法甲](法甲/当前交付/) | 积分、球队统计、球员统计和验收报告。英超附件直接放在联赛目录 |
| 中国足球 | [中超](中超/当前交付/) | 按自然年整理的积分和技术统计 |
| 国家队赛事 | [世界杯](世界杯/当前交付/) | 1930 至 2018 年的 21 届赛事，含名次和技术统计 |
| 篮球 | [NBA](NBA/当前交付/) · [CBA](CBA/当前交付/) | 球队排名、球队与球员统计，CBA 另有攻防率复算 |
| 综合格斗 | [UFC 知识库 JSON](UFC/RAG交付/UFC选手信息.json) · [完整数据与字段对照](UFC/当前交付/) | 问答入库用精简版，核查来源用完整版本 |
| 足球球星 | [现役球员](Picture/交付/现役球员/) · [退役球员](Picture/交付/退役球员/) · [分榜名单](Picture/审核资料/足球球星现役及退役TOP50名单.xlsx) | 现役、退役各 50 人，共 200 张 JPG 和两份技术风格、人物故事及总结表 |

[球星审核资料](Picture/审核资料/)保留名单、图文来源和验收记录。三篇样稿的来源已收录在文字审核表的「故事补充来源」中。[原粉丝榜](Picture/足球球星粉丝总量TOP50.xlsx)仅供追溯最初的 50 人名单。

每个项目的审核资料用于核对来源、范围和差异。未取得的数据不能按零处理，历史榜单应带上对应赛季或日期。对外发布前请确认原始数据及图片的使用授权。

## 轻量使用

需要 Git、Git LFS 和 Python 3.11 或更高版本。下面的 macOS / Linux 命令只取查询和交付所需的文件。已有完整仓库可从第三行开始。

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone --filter=blob:none --no-checkout https://github.com/ada-lk125/Migu-Spider.git
cd Migu-Spider
git lfs install --local --skip-smudge
git show HEAD:.sparse-checkout | git sparse-checkout set --no-cone --stdin
git checkout main
git lfs pull --include="NBA/当前交付/*,中超/当前交付/*"
```

[轻量清单](.sparse-checkout)保留全部正式交付、查询索引和程序。部分审核底稿、原始快照及 UFC 输入资料按需检出。若 NBA 或中超球员榜打开后只有三行 LFS 指针，请重跑最后一行。

如需单个项目的底稿，在仓库根目录运行 `git sparse-checkout add "/世界杯/审核资料/**"`，将「世界杯」换成对应项目名。如有 LFS 指针，再运行 `git lfs pull --include="世界杯/审核资料/**"`。

## 查询

在仓库根目录执行。查询读取本地榜单，输出 JSON。问题里写明联赛、赛季、阶段和指标，避免同名球员或跨联赛歧义。

```bash
python3 scripts/query.py "2018/19 英超曼城积多少分？"
python3 scripts/query.py "2018年世界杯射手榜前1"
python3 scripts/query.py "2018年中超武磊进了多少球？"
python3 scripts/query.py "NBA 2015-16赛季库里常规赛三分命中多少个？"
python3 scripts/query.py "姚明在CBA生涯一共得到多少分"
```

## 完整复核与重建

轻量模式下可直接运行 `python3 scripts/verify_delivery.py` 核验英超，或加上 `--worldcup` 核验世界杯。复核其他赛事或重建前，先恢复审核资料。全部 LFS 文件合计约 2.7 GB，请预留磁盘空间。

```bash
git sparse-checkout disable
git lfs pull
python3 scripts/verify_delivery.py
for league in laliga serie-a bundesliga ligue1 csl worldcup; do
  python3 scripts/verify_delivery.py --"$league" || break
done
```

- [scripts/](scripts/) 集中存放采集、中文映射、查询、校验及发布工具。旧报告中的 `python3 query.py` 等命令需在脚本名前加 `scripts/`。
- [联赛重建](scripts/historical_delivery.py) 可用 `python3 scripts/historical_delivery.py --serie-a --check-only` 复算意甲。[世界杯重建](世界杯/build.py) 可用 `python3 世界杯/build.py --check-only`。重建和发布分开执行，正式发布会更新交付目录。
- 篮球重建依赖本机采集缓存和额外 Python 包。历史缓存不随 Git 分发。日常查榜无需运行采集脚本。NBA 和 CBA 的回归问题保存在各自的 `审核资料/本轮问句回归.csv`。

恢复轻量模式可运行 `git sparse-checkout set --no-cone --stdin < .sparse-checkout`。Git 历史和已下载的 LFS 对象仍保留在本机。
