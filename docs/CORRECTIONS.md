# 八组公开数据更正复验

[在浏览器中一键复验](https://kleinrat.github.io/MoonFriction/corrections/) · [固定的逐行结果](benchmarks/corrections-0.37.0.json) · [离线版 HTML](https://github.com/Kleinrat/MoonFriction/releases/download/v0.37.0/MoonFriction-0.37.0-corrections.html)

先看两组结论相反的例子。苏格兰人口表行数完全相同，地区人口却曾全部为零。列车时刻表少了五行，公告恰好说明了为什么应该删掉这五站。程序能精确定位变化，判断变更是否合理还需要业务证据。所有案例均回放上游已经记录的更正，不能据此推断自动发现率或外部采用情况。

## 核对范围

每一项的名称链接到样本目录。目录内的 `case.json` 记录来源、两个版本的摘要、键与许可，`record.txt` 保留更正依据，`rebuild.py` 说明如何取得同一组数据。表中的数量只针对所选范围。

| 案例与原始记录 | 旧行数 → 新行数 | 核对结果 |
| --- | ---: | --- |
| [人口数字归零，行数没变](../examples/corrections/population/) · [上游](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/datasets/populationestimatesforukenglandandwalesscotlandandnorthernireland/mid2014) | 182 → 182 | 苏格兰 Dumfries and Galloway 的 2013 年分年龄、性别人口被误报为零。两份表各有 182 条地区记录，更正后合计 150,280 人。 |
| [SEPTA 817 次列车始发站更正](../examples/corrections/timetable/) · [上游](https://github.com/septadev/GTFS/releases/tag/v202601140) | 9 → 4 | SEPTA 公告确认，817 次列车应从 Wayne Junction 于 09:40 始发。旧表从 Fox Chase 09:25 开始列出 9 站，更正删除了前 5 站，序号 6 至 9 的 4 站不变。这是有公告依据的删站，不能据此认定数据漏传。 |
| [奥地利队补录 11 场比赛](../examples/corrections/austria/) · [上游](https://github.com/martj42/international_results/commit/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65) | 202 → 213 | 数据维护者补回了 1903 至 1948 年的 11 场比赛。其中五场在斯德哥尔摩举行。只凭旧表无法预知这批漏记。 |
| [英国原油出口吨数和每吨平均价值更正](../examples/corrections/trade/) · [上游](https://www.ons.gov.uk/economy/nationalaccounts/balanceofpayments/datasets/tradeingoodsmretsallbopeu2013timeseriesspreadsheet/current) | 5 → 5 | 英国国家统计局更正了原油出口统计中的人工处理错误。2026 年 5 月，出口吨数序列 BOQM 从 21552.37 改为 2.15，每吨平均价值序列 BPBN 从 0 改为 877。 |
| [英格兰中部日均气温的截断误差更正](../examples/corrections/weather/) · [上游](https://www.metoffice.gov.uk/hadobs/hadcet/releases/HadCET_v2_1_0_0_release_notes.pdf) | 31 → 31 | 英国气象局修复了计算区域日均气温时截断气象站均温小数位的问题。对比两版 2020 年 12 月的日均气温，18 天上调了 0.1°C，13 天不变。 |
| [行政区划交付使用了旧年度工作表](../examples/corrections/geography/) · [上游](https://github.com/datagouv/decoupage-administratif/commit/9d0cf07628ebba703ee49e72325fb3cb55bd5e0b) | 46 → 46 | 上游已标明使用 2026 年的 EPCI 数据，提交前的工作表仍为 Epcicom2025，修正后为 Epcicom2026。34,871 个市镇键不变，其中 45 个所属机构编号发生变化。年度归属变化本身不代表错误。 |
| [Trainline 罗斯托克车站的父站编号错列](../examples/corrections/transit/) · [上游](https://github.com/trainline-eu/stations/commit/270673ae12e783ed0f27e97f41d647845ccbe3dc) | 3 → 3 | 站点 74282 的父站编号 15461 曾填在 sncf_tvs_id 列。上游将其移至 parent_station_id，恢复了该站与 Rostock-Marienehe 的关联。 |
| [F1DB 摩纳哥站两名车手的积分更正（2026 年 6 月）](../examples/corrections/sports/) · [上游](https://github.com/f1db/f1db/issues/136) | 10 → 10 | 按车手编号比对 6 月 13 日的两版记录。第六名 Lawson 从 9 分改为 8 分，第七名 Lindblad 从 8 分改为 6 分。9 月上诉后名次又有调整，此处仅回放 6 月的更正。 |

行政区划案例保留全部 45 个归属编号改变的市镇及 1 个对照市镇。气温案例只核对 2020 年 12 月。按日期对齐两份归档后，完整共同日期中有 14,204 个值的文本不同，发布说明给出的变化数为 50,246。差异原因待核，详见[两版归档与计数口径](../examples/corrections/weather/README.md)。

## 在自己的机器上复验

解压 [0.37.0 离线工具包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.37.0/MoonFriction-0.37.0-transit-replay.zip)，准备 Node.js 24 和 Python 3.9 或更高版本。使用源码时先按 [README](../README.md) 构建。以下命令在根目录运行。

```sh
python3 scripts/replay_corrections.py --report corrections.json
python3 scripts/replay_corrections.py --case timetable
node scripts/cli.mjs csv diff examples/corrections/timetable/before.csv examples/corrections/timetable/after.csv --key trip_id --key stop_sequence
```

首条命令无需联网。看到 `8 real corrections, 24 CLI/SQLite comparisons verified` 即表示八组均通过。要验证上游文件，额外运行 `python3 scripts/replay_corrections.py --online --report upstream.json`。这会下载原始数据并核对固定 SHA-256，站点不可用或内容变化都会中止在线复验。更正说明可通过上表链接人工回查。

1. 从保留的摘录或归档重建两期输入，校验记录、输入和元数据摘要。行号对应提取后的 CSV 文件，原件位置见各目录说明。
2. 用 MoonFriction 执行正向、反向和更正后自比。Python 的 CSV 解析器与独立 SQLite 查询重新计算相同输入，按文本键核对增删、前后值、字段、行号和未变数量，保留前导零。
3. 检查既定范围、反向增删对称性及自比零变化，再对照仓库内固定结果。发生差异时返回非零退出码。修改基准前先查原始版本与更正记录。
4. 浏览器版在本地使用同一 MoonBit 核心和独立的 Papa Parse、SQLite（sql.js）执行对照。可下载结果，浏览器测试逐项核对这些结果与命令行记录。

样本数据各自沿用上游条款，详见各案例的许可说明。离线文件仅含本次核对需要的材料。
