# 七组公开更正和一组合成时刻表

[在浏览器中一键复验](https://kleinrat.github.io/MoonFriction/corrections/) · [固定的逐行结果](benchmarks/corrections-0.45.2.json) · [离线版 HTML](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.0/MoonFriction-0.46.0-corrections.html)

苏格兰人口表行数完全相同，一个地区的人口却曾全部为零。合成时刻表少了三行，原因是班次从第四站始发。程序能定位变化，判断变更是否合理还需要业务证据。七组历史案例均在上游公布更正后选取，不能据此推断自动发现率或外部采用情况。

## 核对范围

每一项的名称链接到样本目录。`case.json` 记录来源、键与许可，历史案例另有两版原件摘要。`record.txt` 记录更正依据或模拟规则，`rebuild.py` 可重建两张表。表中的数量只针对所选范围。

| 案例与原始记录 | 旧行数 → 新行数 | 核对结果 |
| --- | ---: | --- |
| [人口数字归零，行数没变](../examples/corrections/population/) · [上游](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/datasets/populationestimatesforukenglandandwalesscotlandandnorthernireland/mid2014) | 182 → 182 | 苏格兰 Dumfries and Galloway 的 2013 年分年龄、性别人口被误报为零。两份表各有 182 条地区记录，更正后合计 150,280 人。 |
| [合成时刻表](../examples/corrections/timetable/) · [历史背景](https://github.com/septadev/GTFS/releases/tag/v202601140) | 6 → 3 | 项目自制班次 SIM-RIVER 从第 4 站始发，删除序号 10、20、30，保留 40、50、60。SEPTA 公告只用来查证历史事件，模拟结果不代表其行程变化。 |
| [奥地利队补录 11 场比赛](../examples/corrections/austria/) · [上游](https://github.com/martj42/international_results/commit/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65) | 202 → 213 | 数据维护者补回了 1903 至 1948 年的 11 场比赛。其中五场在斯德哥尔摩举行。只凭旧表无法预知这批漏记。 |
| [英国原油出口吨数和每吨平均价值更正](../examples/corrections/trade/) · [上游](https://www.ons.gov.uk/economy/nationalaccounts/balanceofpayments/datasets/tradeingoodsmretsallbopeu2013timeseriesspreadsheet/current) | 5 → 5 | 英国国家统计局更正了原油出口统计中的人工处理错误。2026 年 5 月，出口吨数序列 BOQM 从 21552.37 改为 2.15，每吨平均价值序列 BPBN 从 0 改为 877。 |
| [英格兰中部日均气温的截断误差更正](../examples/corrections/weather/) · [上游](https://www.metoffice.gov.uk/hadobs/hadcet/releases/HadCET_v2_1_0_0_release_notes.pdf) | 31 → 31 | 英国气象局修复了计算区域日均气温时截断气象站均温小数位的问题。对比两版 2020 年 12 月的日均气温，18 天上调了 0.1°C，13 天不变。 |
| [行政区划交付使用了旧年度工作表](../examples/corrections/geography/) · [上游](https://github.com/datagouv/decoupage-administratif/commit/9d0cf07628ebba703ee49e72325fb3cb55bd5e0b) | 46 → 46 | 上游已标明使用 2026 年的 EPCI 数据，提交前的工作表仍为 Epcicom2025，修正后为 Epcicom2026。34,871 个市镇键不变，其中 45 个所属机构编号发生变化。年度归属变化本身不代表错误。 |
| [Trainline 罗斯托克车站的父站编号错列](../examples/corrections/transit/) · [上游](https://github.com/trainline-eu/stations/commit/270673ae12e783ed0f27e97f41d647845ccbe3dc) | 3 → 3 | 站点 74282 的父站编号 15461 曾填在 sncf_tvs_id 列。上游将其移至 parent_station_id，恢复了该站与 Rostock-Marienehe 的关联。 |
| [F1DB 摩纳哥站两名车手的积分更正（2026 年 6 月）](../examples/corrections/sports/) · [上游](https://github.com/f1db/f1db/issues/136) | 10 → 10 | 按车手编号比对 6 月 13 日的两版记录。第六名 Lawson 从 9 分改为 8 分，第七名 Lindblad 从 8 分改为 6 分。9 月上诉后名次又有调整，此处仅回放 6 月的更正。 |

奥地利案例用 [2022 年明确授权的版本](https://github.com/martj42/international_results/blob/49629246cff18c9cf3e47b16694d90666c0347fc/LICENSE)中 211 条记录和两场另行核实的比赛事实重建。在线复验还将两张表分别与 2021 年两份原件中相同范围的记录逐字节核对。报告中的两份原件摘要对应 2021 年的对照版。重建用的来源、摘要与筛选规则见 [case.json](../examples/corrections/austria/case.json)。

行政区划案例保留全部 45 个归属编号改变的市镇及 1 个对照市镇。气温案例只核对 2020 年 12 月。按日期对齐两份归档后，完整共同日期中有 14,204 个值的文本不同，发布说明给出的变化数为 50,246。差异原因待核，详见[两版归档与计数口径](../examples/corrections/weather/README.md)。

## 在自己的机器上复验

解压 [0.46.0 离线工具包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.0/MoonFriction-0.46.0-transit-replay.zip)，准备 Node.js 24 和 Python 3.9 或更高版本。使用源码时先按 [README](../README.md) 构建。以下命令在根目录运行。

```sh
python3 scripts/replay_corrections.py --report corrections.json
python3 scripts/replay_corrections.py --case timetable
node scripts/cli.mjs csv diff examples/corrections/timetable/before.csv examples/corrections/timetable/after.csv --key trip_id --key stop_sequence
```

首条命令无需联网。看到 `7 historical, 1 synthetic, 24 CLI/SQLite comparisons verified` 即表示八组均通过。要验证七组历史案例的原件，额外运行 `python3 scripts/replay_corrections.py --online --report upstream.json`。这会下载原始数据并核对固定 SHA-256，站点不可用或内容变化都会中止在线复验。合成时刻表始终在本地生成，不访问 SEPTA。更正说明可通过上表链接人工回查。

从 0.45.2 起，命令行报告采用 `moonfriction.corrections.v2`。浏览器和命令行报告以 `kind` 区分历史案例（`retrospective`）和合成案例（`synthetic`）。两者都包含的报告标为 `mixed`。合成案例在命令行报告中的 `source_sha256` 为空数组，两张 CSV 各有独立校验和。

1. 从保留的摘录、归档或模拟规则重建两期输入，校验记录、输入和元数据摘要。行号对应重建后的 CSV 文件，历史原件位置见各目录说明。
2. 用 MoonFriction 执行正向、反向和更正后自比。Python 的 CSV 解析器与独立 SQLite 查询重新计算相同输入，按文本键核对增删、前后值、字段、行号和未变数量，保留前导零。
3. 检查既定范围、反向增删对称性及自比零变化，再对照仓库内固定结果。发生差异时返回非零退出码。修改基准前先查原始版本与更正记录。
4. 浏览器版在本地使用同一 MoonBit 核心和独立的 Papa Parse、SQLite（sql.js）执行对照。可下载结果，浏览器测试逐项核对这些结果与命令行记录。

历史数据各自沿用上游条款，详见各案例的许可说明。Trainline EU Stations 车站数据的摘录与投影均按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供，可下载[机器可读数据与重建脚本](https://github.com/Kleinrat/MoonFriction/tree/v0.45.2/examples/corrections/transit)。合成时刻表按本项目 MIT 许可提供。
