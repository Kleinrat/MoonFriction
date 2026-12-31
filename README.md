# MoonFriction

MoonFriction 是 MoonBit 的表格数据校验库。它读取 Frictionless 数据包和 Table Schema，检查类型、字段约束、主键及表间引用，也支持单表内的数值比较。

**直接试用**　下载免安装的 [Windows x64](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-native-windows-x64.zip)、[macOS Apple 芯片](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-native-macos-arm64.zip) 或 [Linux x64](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-native-linux-x64.zip) 压缩包。解压进入程序目录，执行 `./moonfriction replay`，Windows 使用 `.\moonfriction.exe replay`。无需安装运行时或联网。

**校验上限很高的编号**　订单号只填了 `1234`，规则 `[0-9]{1,100000}` 也能直接读取。校验器仍会拒绝混入字母或超过十万位的编号。[匹配边界](docs/PATTERNS.md#大计数和深层分组) · [W3C 样例复验](docs/W3C-PATTERNS.md)

**校验无时区的日期时间和独立 TopoJSON 几何对象**　解压后运行 `./moonfriction validate examples/frictionless-import/datapackage.json`。第 2 行会有两条告警，整包通过。若要求默认格式的日期时间带时区、TopoJSON 提供完整拓扑，加 `--strict`，这两个字段都会报错。[对照示例与适用范围](docs/UPSTREAM-V1.md) · [保留告警并原样导出](docs/UPSTREAM-V1.md#原样交付缺少上下文的字段)

**导入旧数据**　包内普通隐藏目录可直接读取。日期缺少前导零或月日有歧义时，默认读法会告警。若要复核扩展年份或损坏的 CSV 引号，给 `validate` 加 `--reference-frictionless`，先核对行数和 `csvRecovery.possibleRowLoss` 再使用结果。[三种读法对照](docs/INTEROP.md#七个历史反例)

**先找一条出错的订单**　回放把订单 102 的商品编号改成 999。程序应当指出 `orders.csv` 第 3 行引用不存在的商品。更新交付回执后，文件可以完整送达，外键仍不合法。[操作步骤](native/README.md) · [真实比分更正与模拟错误的区别](docs/NATIVE-VALIDATION.md)

**为什么同一个编号一边通过、一边被拒？**　规则 `[A-Z-[IO]]{2}\d{2}` 在 XML Schema 中接受 `AB05`，Python 却会接受 `A]]05`。0.46.1 默认指出有分歧的行和字段。上游按 Python 编写规则时，加 `--pattern-mode python`，可检查命名引用、前瞻、定宽后顾、条件组、原子组与局部标志。[编号对照与运行上限](docs/PATTERNS.md#商品编号为什么在下游变了)

**把正则约束交给 Python**　先用 Node CLI 的 `inspect` 检查字段。需要交给 Frictionless 5 时，用 `export 包路径 新目录 --python-patterns` 生成专用副本，让下游也能识别 Unicode 字母和字符类减法，拦住末尾多出的换行。保留原包供标准读者使用。[三种导出方式、命令与边界](docs/PATTERNS.md#把规则交给其他工具)

[验证七组跨工具日期](docs/INTEROP.md#日期交接) · [在独立 MoonBit 项目中试用](examples/date-consumer) · [机场总数不变，哪些编号进出了分类？](docs/CONSUMER-AIRPORTS.md)

| 要做什么 | 从这里开始 |
| --- | --- |
| 校验自己的数据包、检查大 CSV | [`validate` 和 `validate-schema`](docs/NATIVE-VALIDATION.md) · [一千万行与 SQLite 对照](docs/benchmarks/native-mixed-0.45.1.json) |
| 规则或文件有误，怎么判断错误来自哪里？ | [四种入口的同包复验](docs/VERIFY-DISTRIBUTION.md) · [214 项字段对照与 Frictionless 5 兼容读取](docs/UPSTREAM-V1.md) |
| 嵌入自己的 MoonBit 程序 | [示例](examples/embedded-audit/) · [自定义索引存储](docs/EMBEDDED-INDEX.md) · [更正历史批次](docs/MONITOR-REVISION.md) |
| 比较两种异常告警规则 | [纽约航班档案的 30 天回顾与误报](docs/ARCHIVE-WATCH.md) |
| 十万个文件只改十个 | [按可信清单局部更新](docs/DISK-INDEX.md) · [跨机交换回执](docs/SHARD-INTEGRITY.md) |
| PR 只拦截新增错误 | [双检出模板](examples/producer/check-changes.yml) · [独立 MoonBit 导出实验](docs/producer.md) |
| 150 条观测能否少查一些？ | [Iris 旧表筛出 5 条，核对历史修订的 2 条更正](docs/IRIS-AUDIT.md) · 同时报告 3 条未更改样本 |
| 查兼容性与局限 | [五条路径对照](docs/benchmarks/native-exchange.json) · [三种读法与七个历史反例](docs/INTEROP.md) · [下载独立复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-quality-evidence.zip) |

[三个导入与修复场景](docs/SCOPE.md) · [数据来源及许可](docs/DATA-SOURCES.md) · [软件及发行声明](docs/SOFTWARE-NOTICES.md)

**从源码运行完整校验**　从 Git 或源码 ZIP 打开项目时，在根目录运行 `moon update` 和 `sh scripts/build.sh`，再试 `node scripts/cli.mjs validate examples/shop/datapackage.json`。预期返回 `"ok": true`。环境要求见[构建与运行](#运行)。只有文件名含 `transit-replay` 的离线复验包预置了以下示例所需的 JavaScript，解压后可跳过编译。

**升级提示**　显式 UTF-16LE/BE 和文件头标记相反时，程序会停止并指出文件。旧版 UTF-16 目标表的 [SQLite 索引需重建](docs/INDEX-SNAPSHOTS.md)。[Frictionless 重新导出的 CSV 方言](docs/INTEROP.md#读回-frictionless-重导出的数据包)现在可直接读入。

[本版变化与升级](CHANGELOG.md) · [选择原生或 Node 命令](docs/NATIVE-CLI.md) · [两次交付之间哪些异常恢复了](docs/EVENT-COMPARISON.md)

**安装正式版**　在 MoonBit 项目中运行 `moon add Kleinrat/frictionless@0.46.1`。

**先试一次漏报复核**　两天的跑道表都有 48,433 条记录，大小精确到字节也相同。解压[离线复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-transit-replay.zip)，用 Python 3.9+ 和 Node.js 24 执行 `python3 scripts/replay_airport_delivery.py`。程序通过小样本复现漏报，找出 7 条修改并验证补交结果。[核对原始文件和模拟条件](docs/DELIVERY-REPLAY.md)

**表格行数没变，为什么要更正比分？**　运行 `python3 scripts/replay_score_correction.py`，用 MoonBit 与 SQLite 从进球明细找出赛果的一处变动。[从原始行验证 4 比 0 到 5 比 0 的更正](docs/EVENT-AUDIT.md)

**机场目录改了，哪条跑道也变了？**　运行 `python3 scripts/holdout.py`。两座机场的类型变动关联到 4 条跑道，只有编号 `235183` 的关闭标记发生变化。脚本离线运行字段追踪，再用 SQLite 逐条核对。[查看原始行、时间留出检验和局限](docs/HOLDOUT.md) · [下载预编译离线包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-transit-replay.zip)

**只改了一条价格，还要重算全部订单吗？**　运行 `python3 scripts/benchmark_lineage_state.py`。程序生成订单，核对一次改价的影响，撤回改动，再和全量计算对比。[增量追踪与适用条件](docs/LINEAGE-STATE.md)

**直接追踪宽表**　两期机场和跑道原表无需手工删列。运行 `python3 scripts/replay_lineage.py --download`，用 SQLite 核实全部 5 条关联路径。[完整实验与大表用法](docs/LINEAGE-SCALE.md)

[0.46.1 发布包](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.46.1)支持[多字符 CSV 分隔符](docs/DIALECT-TOKENS.md)、[按可信清单增量复核文件](docs/SHARD-INTEGRITY.md)和[跨版本字段追踪](docs/CSV-LINEAGE.md)。从更早版本升级时请查看[旧索引重建条件](docs/INDEX-SNAPSHOTS.md)。

**试用一个真实表格的接入流程**　运行 `python3 examples/iana-gate/run.py --local .`。独立 MoonBit 程序会加载当前源码，在 MoonFrame 汇总前检查 IANA 国家代码。把一项漏计和另一项重复计入，关系总数仍为 423，分组已变。脚本会拦截错误，再用恢复后的表逐组对照 SQLite。[输入、模拟故障与运行要求](examples/iana-gate/README.md) · [本地发行包复验](docs/STABLE-API.md#发包前复验)

### 如何判断一次交付是否可信

| 要回答的问题 | 可复验记录 |
| --- | --- |
| 样本总数和三类计数都相同，为什么聚类得分变了？ | [Iris 上游更正复验](examples/iris-correction/README.md) · `python3 examples/iris-correction/run.py --check` |
| 为什么合法文件会被拒绝，旧版本能重现吗？ | [导入检查、历史失败记录与两种校验结果](docs/INTEROP.md) · 先构建，再运行 `python3 scripts/interop_matrix.py` |
| Python 工具生成的分片和带时区时刻能否正确读回？ | [交换检查与范围](docs/COMPATIBILITY.md#交换检查与适用范围) |
| 一条线路消失，如何找出两万条受影响的明细？ | [内存、耗时与逐条复验](docs/VOLUME-MEMORY.md#一条主记录关联两万条明细) |
| 上次中断后如何确认正在续写正确的数据库？ | [回执校验、异常拦截和旧库迁移](docs/INDEXED-MONITOR.md#防止覆盖错误的历史) |
| 没有新订单时，重启为何还会占用内存？ | [分组监控实验](docs/VOLUME-MEMORY.md) · [MoonBit 窗口示例](examples/volume-scale/main.mbt) |
| 为什么设置 4 MiB 排序预算，进程仍占用更多内存？ | [外存排序对照和 SQLite 核验](docs/SPILL-MEMORY.md) · [按偏移排序](examples/sort-consumer/main.mbt) |
| 异常密集时如何完整导出并防止坏文件混入结果？ | [CSV 和 SARIF 内存实测](docs/EXPORT-MEMORY.md) · [逐行导出示例](examples/export-consumer/main.mbt) |
| 代码还在，为什么航线却连到了另一座机场？ | [719 个历史端点及 SQLite 复核](docs/CODE-DRIFT.md) · [离线数据](examples/openflights/) |
| 内存紧张时怎样检查两份 CSV？ | [MoonBit 原生对账、两个后端和三个外部工具比较](docs/NATIVE-LOOKUP.md) |
| 一百万条跨行备注需要多少内存？ | [固定输入、逐字节对账及峰值对照](docs/SAME-TASK.md#两版对账对照) · [逐行接入 MoonBit](examples/lookup-consumer/main.mbt) |
| 合法日期和路径能否交换，非法数据能否定位？ | [版本反例与双向读回](examples/exchange-regression/README.md) · [支持范围](docs/COMPATIBILITY.md) |
| 两期小型机场总数都为 42,810，哪些编号变了？ | [增量导入和编号核查](docs/VOLUME-MEMORY.md#换成真实的增量导入) · [每日监测](docs/PUBLIC-WATCH.md) · [运行记录](https://github.com/Kleinrat/MoonFriction/actions/workflows/public-watch.yml) |
| 1,024 期后只删一个商品，服务重启需要读回多少数据？ | [MoonBit Native 与 SQLite 索引恢复](docs/INDEXED-MONITOR.md) · [百万行稀疏删除实测](docs/benchmarks/indexed-monitor-0.38.0.jsonl) |
| 四种工具能否找出相同的 1,000 条孤儿订单？ | [DuckDB、Polars、Frictionless 与本库的 64 次同题测量](docs/SAME-TASK.md) |
| 为什么合法的秒小数被拒绝，怎样把四行输入缩成一行？ | [0.37.0 真实反例、7 个核心变体与解码错误变体](docs/MUTATION.md) |

**[复验七组公开更正和一组合成时刻表](https://kleinrat.github.io/MoonFriction/corrections/)**　为什么人口表一行没少却需要更正，合成时刻表按计划撤销三站时该怎样核对？逐行查看每个字段的变化，下载 SQLite 对照结果。0.46.1 的在线和离线演示使用不含旧版 `extension-functions.c` 的 SQLite 浏览器构建。[复验方法和数据来源](docs/CORRECTIONS.md)

**在 MoonBit 中监控多期交付**　安装依赖后在源码根目录运行 `moon run examples/native-monitor --target native`。跟踪商品缺失、订单受影响、补交与复发，查看[存储接口、检查点和三端测试](docs/NATIVE-MONITOR.md)。

**大表修订**　[按行重算及实测](docs/ROW-DELTA.md) · [核对换号凭据与受影响订单](docs/CSV-EVIDENCE.md) · [十万组独立差分测试](docs/DIFFERENTIAL.md)

源码完成[构建](#运行)后，或解压 `transit-replay` 离线复验包后，在根目录运行下面两条命令。第一条用磁盘索引复验九次交付，查看 `incremental.row_delta`。第二条复核另一份含换号和下架的样例，有两笔订单仍然断链，预期退出 1。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --external --state-dir work/state --row-delta
node scripts/cli.mjs csv evidence examples/csv-evidence/plan.json
```

**[一条命令复验交付异常](docs/CSV-EXTERNAL-DIAGNOSIS.md)**　下载 [0.46.1 离线包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-transit-replay.zip)，用 Node.js 24 和 Python 3.9+ 在解压目录运行 `python3 scripts/replay_delivery.py`。北区商品 001 在收件中消失，交付清单确认当批应有该商品。五表追踪定位到订单 A 直接断链，另有 4 条潜在影响。补交后自动复查。

| 想解决的问题 | 入口 | 验证范围 |
|---|---|---|
| 总数相同也能定位差异吗？ | [`csv diagnose --external`](docs/CSV-EXTERNAL-DIAGNOSIS.md) | 两期各千万行合成数据、332 万条公开公交记录与 SQLite 核对 |
| 会影响哪些下游表？ | [`csv trace`](docs/CSV-TRACE.md) · [MoonBit 样例](examples/trace-consumer/main.mbt) | 直接断链、潜在影响、循环和多路径去重 |
| 两期各千万行，如何复验多表与清单？ | [磁盘模式与实测](docs/DELIVERY-SCALE.md) | 仓库、订单、发运三表，追踪断链，再用生产方清单核对 |
| 补交后还缺什么，后来有没有复发？ | [连续交付监控](docs/CSV-MONITOR.md) | 七天九次交付，按编号跟踪告警，另有五期公交站点回放 |
| 每期有千万行，怎么追踪漏批和复发？ | [磁盘监控与原始测量](docs/MONITOR-SCALE.md) | 八次交付、等量替换、两级引用、百万分组同时缺失 |
| 每天交付都要重算历史吗？ | [增量监控](docs/MONITOR-INCREMENTAL.md) | 按摘要复核历史，追加计算，模拟中断、并发写入和同日修订 |
| 总数相同，为什么仍有告警？ | [异常归因](docs/MONITOR-CAUSES.md) · [MoonBit 接入](examples/cause-consumer/main.mbt) | 区分可核对的事实、可能原因和下一步排查 |
| 其他工具能查到相同问题吗？ | [四种工具对照](docs/MONITOR-PEERS.md) | 同批文件分别用 csv-diff、Frictionless、DuckDB 与 Python 独立核对 |
| 比简单的按键比较多查到了什么？ | [公开异常基准](docs/PUBLIC-BENCHMARK.md) | 14 个带标签场景，逐项核对误报、归因和物理行 |
| 无需等待更正，如何确定当批少了什么？ | [`csv manifest create / verify`](docs/CSV-MANIFEST.md) | 核对生产方清单、分区、连续缺号和疑似改号 |

在复验包目录中，首次联网执行 `python3 scripts/benchmark_public.py --download --cache work/austria --report result.json`。两份原表按固定提交下载并校验 SHA-256。缓存成功后，可去掉 `--download` 离线复验。运行 `node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json` 回放补交过程。三次异常均有记录，最终状态已恢复。大表可以沿用相同计划与历史回执，启用磁盘监控。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --external --memory-mib 16 --state-dir state --history receipts > report.json
```

先看 `open_periods` 了解哪个周期还有问题，再看每次交付的 `counts`。`examples_truncated` 为真时，明细只展示部分样例。`timeline[i].causes` 给出可定位的现象和待核实的解释。再次执行同一命令，`incremental` 显示复用了几次交付。请为每个计划使用独立的状态和回执目录。

完整订单快照 1,000 万行的合成测试中，已有六次检查点时，分两次追加异常与修订共用 27.969 秒。无状态从头回放八次用时 85.123 秒，报告逐项一致。首次建库另用 71.574 秒。即使没有新交付，程序仍要读取历史文件校验摘要。[实验条件与原始记录](docs/MONITOR-INCREMENTAL.md)

**[试用跨版本异常诊断](https://kleinrat.github.io/MoonFriction/#counts)**。点「试用门店缺失与关联诊断」。两期各有 6 条流水，北店的 B02 和 B03 却消失了。四笔订单都找不到对应流水，只有 A 的引用没变且上期匹配成功。用 `csv diagnose` 一次核对缺失、移组、关联影响与行号。[四份样例与 SQLite 复验](docs/CSV-DIAGNOSIS.md) · [MoonBit 调用示例](examples/diagnosis-consumer/main.mbt)

导入数据包时支持紧凑日期以及含连续斜杠的相对路径。按业务编号比较两期 CSV 的记录数，支持带引号的编号、字段内逗号和跨行备注。也可以按主键定位具体记录和字段变化，追查跨表引用。[公交漏数示例](docs/CSV-COUNTS.md) · [按主键查明细](docs/CSV-VERSIONS.md) · [单表校验最小程序](examples/check-csv/main.mbt) · [安装与升级](docs/STABLE-API.md)

**[一键复验真实漏报：奥地利队的 11 场比赛](https://kleinrat.github.io/MoonFriction/austria/)**。上游一次补回了 11 条历史赛果。点「运行复验」从上游联网读取两份原表、验证摘要后，可查看四个地点的前后计数、每场比赛的原始行号和 SQLite 的独立核对结果。[上游更正与两份原始文件](examples/austria-correction/README.md)

## 三分钟复验：七行都读进来了，数据就一定对吗？

MoonRainflow 的样例含七条循环记录。第 4 行的起点是 `4`、终点是 `5`、幅度是 `4`。把终点改成 `4`，两个下标仍是合法整数，但已经指向同一个采样点。

| 用同一条规则检查 | 原始七行 | 临时改坏第 4 行 | 恢复原始值 |
|---|---:|---:|---:|
| 各字段的类型与范围 | 通过 | 通过 | 通过 |
| 同时要求 `start_index < end_index` | 通过 | 第 4 行失败 | 通过 |

1. **[在浏览器里改一次终点](https://kleinrat.github.io/MoonFriction/#row-rules)**，观察 MoonBit 对同一文件的两次判定。原始数据始终可以恢复。
2. **[核对原始 CSV、SQLite 查询与本地复跑命令](docs/ROW-RULES.md)**。可检查物理第 4 行的两个字段和值，也可把同一套规则用于库存与气温。
3. **[查看独立仓库的 GitHub Actions 记录](docs/ROW-RULES-CI.md)**。在自己的仓库检出代码后，只需指定 CSV 和规则文件即可使用。

`x-moonfriction-rowRules` 是 MoonFriction 扩展。也可以从这里复核标准 CSV 的交换能力：SQLite 用默认 CSV 设置读回 Chinook 曲库的 3,503 条记录，编号、曲名和专辑共 10,509 个文本字段逐一与源库相符。[原始曲库与验证程序](docs/CSV-NORMALIZE.md)

## 当公交时刻表每周更新

某趟车上周停三站，这周的数据只剩两站。余下两行的车站编号都有效，外键校验仍会通过。用 `csv counts` 按 `trip_id` 比较，报告会单独指出 `T1` 从 3 条降到 2 条。换成自己的文件和业务列，也能查某一家门店或某个订单的明细是否突然变少。[在线试跑](https://kleinrat.github.io/MoonFriction/#counts) · [命令、阈值与公开数据对照](docs/CSV-COUNTS.md)

同一份时刻表里，`001` 与 `1` 可以是两个不同车站。如果本期撤销了 `001`，上一期的站点索引应当怎样更新，才能指出仍然引用它的那趟车？下载离线复验包，运行 `python3 scripts/test_transit_replay.py`，可以看到撤站前、撤站后和修复后的三次结果。五期公开档案还分别比较了沿用索引、重建索引和 SQLite 查询。[下载离线复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-transit-replay.zip) · [五期结果与完整复验方法](docs/TRANSIT-REPLAY.md)

## 使用入口

- [安装与升级](docs/STABLE-API.md) · [Mooncakes 0.46.1](https://mooncakes.io/docs/Kleinrat/frictionless@0.46.1) · [中文入门](docs/zh/getting-started.md) · [Windows x64 便携包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-windows-x64.zip) · [Windows 用法](docs/zh/windows.md)
- [单表规则试验台](https://kleinrat.github.io/MoonFriction/) · [两表编号对账](https://kleinrat.github.io/MoonFriction/#reconcile) · [离线 HTML](https://github.com/Kleinrat/MoonFriction/releases/download/v0.46.1/MoonFriction-0.46.1-trial.html) · [试用记录](docs/TRIAL.md)
- [规范覆盖与边界](docs/COMPATIBILITY.md) · [符合性报告](docs/CONFORMANCE.md) · [规则变更影响分析](docs/SCHEMA-IMPACT.md) · [外存校验与基准](docs/EXTERNAL-VALIDATION.md) · [版本更新](CHANGELOG.md)
- [多表依赖规划](docs/RELATIONSHIP-PLAN.md) · [持久化索引](docs/INDEX-SNAPSHOTS.md) · [内存外键索引](docs/FOREIGN-KEY-INDEX.md) · [IANA 对账与独立读回](docs/RECONCILIATION-EXCHANGE.md) · [持续集成](https://github.com/Kleinrat/MoonFriction/actions)

## 能做什么

- 读取带内嵌 schema 的本地 UTF-8 CSV 数据包，保留原始描述信息。
- 转换文本、精确数值、布尔、日期时间、数组和对象和地理数据，区分缺失值、类型错误与约束错误。
- 检查 required、unique、minimum、maximum、minLength、maxLength。
- 检查单字段 / 组合主键、跨表与自引用外键。
- 输出资源名、逻辑记录号、字段名和错误代码。
- 导出新目录，保留描述信息和 CSV 原始内容；拒绝覆盖已有目标。
- 可作为纯 MoonBit 库调用；Node.js CLI 只负责本地文件 I/O 和参数。
- 从 CSV 表头和样本生成保守、可编辑的 Table Schema 草稿，并明确提示采样范围与歧义。

三个合成示例：商品与订单、学生与成绩、传感器与读数。它们用于验证数据交换能力，不代表真实用户采用。

公开数据接入示例使用 IANA tzdb 2025b 的 312 条时区记录，比较两版规则并定位受影响的 34 条记录。[可复现步骤与结果](examples/iana-tzdb/README.md)

## 按标准交换数据

音乐目录中的引号、逗号和反斜杠可以通过 CSV 方言声明传递。Chinook 示例把 3,503 个曲名与 SQLite 原表逐条比对，改动两条输入后可定位三处关系错误。[三条测站记录的快速示例](examples/escaped-csv) · [曲库复验与支持范围](docs/CSV-EXCHANGE.md)

[仓库发货示例](examples/standard-exchange/README.md)演示 Table Schema 的日期、数值、布尔和键规则，并用 Frictionless Framework 独立验证导出结果。该示例还提供通用 Data Package，包含本地文件分片、内嵌 JSON 和 HTTP(S) 引用。`validate` 可把前两种资源放在同一数据包校验跨表外键。要读取可信 HTTP(S) 资源或远程描述符，请在 Node CLI 命令后加上 `--allow-remote`。`inspect-package` 和 `export-package` 提供通用包描述符检查及导出。

## 独立业务接入示例

**MoonRainflow 的 CSV 导出。** 已向其原仓提交 CI 接入提案。fork 上用真实 CLI 输出验证了 7 条循环记录和仅有表头的空文件。将一个循环权重从 2 改为 3，校验器准确定位到第 4 行。[集成记录、上游 PR 和复跑命令](docs/MOONRAINFLOW-CI.md)

[物资借用检查工具](examples/asset-loans/README.md)是独立 MoonBit 模块，从 Mooncakes 安装固定版本 0.30.4。接入记录同时保留 0.2.1 和 0.30.3 的兼容性实测。覆盖规则草稿、人工确认、关联数据检查、JSON申请字段检查和导出；属于合成业务演示，尚无真实试用反馈。

## 运行

从源码构建 Node CLI 需要 MoonBit（`moonc >= 1.0.0-rc1`）和 Node.js 22+。SQLite 持久化索引命令需要 Node.js 22.13 或更高版本。发布和 CI 以 `moonc 1.0.0-rc3` 为最低版本，使用 `sh scripts/check_moonc.sh --release` 检查。普通源码构建仍兼容 RC1。

```sh
moon update
sh scripts/build.sh
node scripts/cli.mjs inspect examples/shop/datapackage.json
node scripts/cli.mjs validate examples/shop/datapackage.json
node scripts/cli.mjs plan examples/iana-tzdb/relations.json --analyze
node scripts/cli.mjs validate-external examples/iana-tzdb/relations.json --memory-mib 4
node scripts/cli.mjs export examples/shop/datapackage.json /tmp/shop-export
```

`export` 目标必须不存在。验证成功退出码为0；数据或描述符无效为1；文件访问、命令参数等错误为2。

另两个示例：

```sh
node scripts/cli.mjs validate examples/school/datapackage.json
node scripts/cli.mjs validate examples/sensors/datapackage.json
```

例如，订单引用不存在的商品时，报告 `foreign-key` 错误，而不是自动删除或改写记录。

## 独立校验一张表（无需 Data Package）

Table Schema 也可以脱离 `datapackage.json` 单独使用。`parse_table_schema` 解析字段、`missingValues`、主键和自引用外键，`validate_table_schema` 只校验这一张表；跨表外键不会假装已经解析，而会返回 `foreign-key-scope`。

```moonbit
let schema = @core.parse_table_schema(
  #|{"fields":[{"name":"id","type":"integer"},{"name":"title"}],"primaryKey":"id"}
).unwrap()
let report = @core.validate_table_schema(
  "books", schema, ["id", "title"], [["1", "MoonBit"], ["1", "重复"]],
)
println(report.valid()) // false：主键重复
```

可运行的全新消费者见 [`examples/standalone-consumer`](examples/standalone-consumer)；`scripts/test_embedding.py` 会把它作为独立项目编译。完整说明见[独立 Table Schema](docs/zh/standalone-schema.md)。

## 比较两版规则

从仓库根目录运行。唯一一条订单状态为 draft；旧规则允许 draft 和 paid，新规则只允许 paid。

```sh
sh scripts/build.sh
node scripts/cli.mjs schema diff examples/schema-diff/old.json examples/schema-diff/new.json
node scripts/cli.mjs validate-stream examples/schema-diff/old.json examples/schema-diff/orders.csv
node scripts/cli.mjs validate-stream examples/schema-diff/new.json examples/schema-diff/orders.csv
```

比较命令返回字段、规则、旧值、新值及影响。此例返回 `status / enum / tightened`，移除成员为 draft。随后两条校验命令分别通过和报告第 1 条订单的枚举错误。交换规则顺序会得到 relaxed。

MoonBit 接口为 `diff_table_schemas(old, current)`，输入由 `parse_table_schema` 解析。按字段名比较 required、unique、enum、数值及长度上下限；枚举同时增删时分别报告两个方向及对应成员。字段增删、顺序或类型改变、主外键及缺失标记变化标记为 review。类型变化时，原有的 `type` 记录后紧跟同字段的 `fieldConstraints` 记录。`before` 和 `after` 列出两侧生效的全部字段约束，含默认值。例如从必填整数改为可选数值，能直接看到 `required` 从 `true` 变为 `false`。复合主键仅重排时输出 `primaryKeyOrder`，其 `impact` 为 `orderOnly`：同一批行的唯一性判定相同，按位置使用键元组的调用方仍可看到前后顺序。主键成员增删或替换继续输出 `primaryKey / review`。结果仅说明各条规则的潜在影响，元数据不参加比较。从描述符解析的整数和小数界限按精确值比较。直接构造 `Field` 时传入超出安全整数范围的 Double 界限仍会标记为 review。比较成功（含发现差异）退出 0，规则无效退出 1，参数或文件错误退出 2。

脚本集成可按退出码选择输出流，再读取枚举的增删成员。[CLI 输出约定与五个可运行示例](examples/schema-diff/README.md)

## 逐行检查一张表

用 `RowValidator::new("orders", schema, header, max_errors=10)` 创建检查器。向 `feed` 传入一条已分列的文本记录，或向 `feed_json` 传入一个已解析的 JSON 行。JSON 行可采用数组或对象；同一次检查中的 JSON 行使用相同形状。创建时的错误（如表头不匹配）通过 `Err` 返回。

`finish()` 返回独立快照，包含总记录数、错误总数和最前面的错误样本。用 `error_count == 0` 判断通过；`max_errors=0` 可以只计数。默认保留前 100 个诊断。字段校验失败时按批量校验规则仅报告字段错误；全部字段通过后才报告主键错误。

只检查字段时，内存主要取决于规则、当前行和诊断样本。启用精确主键或唯一约束后，还要保留不同键值的索引。自引用和跨表外键请走批量接口。直接检查文件可使用下方命令。[10 万行示例](examples/row-consumer/main.mbt)

### 从命令行检查大 CSV（仓库源码）

从仓库根目录运行，参数依次为独立 Table Schema 和带表头的 UTF-8 CSV 文件：

```sh
sh scripts/build.sh
node scripts/cli.mjs validate-stream examples/shop/products.schema.json examples/shop/products.csv --max-errors 10
```

示例有 2 条数据，输出 `ok: true`、`rows: 2`、`error_count: 0`。命令默认只展示前 10 个数据错误，仍会统计全部错误；设为 0 可以只计数。可选 `--delimiter ';'` 或 `--delimiter tab`，单引号包裹的字段使用 `--quote "'"`。引号内换行算同一条记录。

退出码 0 表示通过，1 表示规则或数据错误，2 表示命令参数、文件读取或 UTF-8 解码错误。表头或引号结构错误会停止解析并返回 `complete: false`；此时 `rows` 是已交给校验器的记录数。命令按块读文件，单条超长记录和大量不同键值仍可能占用较多内存。数据包和外键继续使用 `validate`。

## 限定状态等字段的取值

例如，在字段定义中写入 `{"name":"status","type":"string","constraints":{"enum":["draft","paid"]}}`。订单状态为 `paid` 时通过，为 `void` 时报告 `enum` 及记录号和字段名。CSV 和 JSON 共用这项检查。允许列表须非空，成员按该字段声明的类型和格式转换后再比较。缺失值仍由 `required` 决定。

## 读取不同方言的 CSV（仓库源码）

在 `datapackage.json` 的资源对象中设置方言。例如，数据以分号分列、用单引号包住含分号的文本时，添加：

```json
"dialect": {"delimiter": ";", "quoteChar": "'"}
```

Tab 分隔用 `"delimiter": "\t"`。各资源可以分别配置；省略选项时使用逗号和双引号。校验和导出命令与普通 CSV 相同，导出保留原文件字节及方言声明。嵌入库时可调用 `input_from_csv(name, text, dialect={delimiter: ';', quote_char: '\''})`。无描述文件的草稿推断命令仍按默认 CSV 读取。

[测站观测示例](examples/annotated-csv/datapackage.json)使用竖线分列。文件开头有设备注释，一条观测备注也含有换行。构建后可运行：

```sh
node scripts/cli.mjs validate examples/annotated-csv/datapackage.json
```

预期结果为 `ok: true`，资源 `observations` 有 2 条记录。批量包校验按方言跳过记录开头的注释，引号内的 `#` 保留在备注中。`skipInitialSpace` 控制分隔符后的普通空格。`nullSequence` 可声明额外缺失值，例如 `"NULL"`。表头匹配默认忽略 ASCII 字母的大小写，如需严格匹配，可在方言里设置 `"caseSensitiveHeader": true`。

同一测站文件也可逐块校验。以下命令应返回 2 条记录和 0 个错误：

```sh
node scripts/cli.mjs validate-stream examples/annotated-csv/schema.json examples/annotated-csv/observations.csv --dialect examples/annotated-csv/dialect.json
```

`--dialect` 接受方言 JSON 文件；省略时使用默认方言。CSV 错误的 `source` 提供文件名以及从 1 开始的 `startLine` 和 `endLine`。批量包中的重复主键还包含 `firstOccurrence`，可分别定位到两个 CSV 分片。运行 `node scripts/explain.mjs 路径/datapackage.json` 可查看中文位置提示。

## 多个数据包共用一份规则（仓库源码）

把规则保存为 UTF-8 JSON 文件，例如 `schemas/products.json`，内容为 `{"fields":[{"name":"id","type":"integer"}],"primaryKey":"id"}`。在每个需要它的描述文件中，将对应资源的 `schema` 写成 `"schemas/products.json"`。路径相对于该描述文件所在目录，因此同目录的月报描述文件可以共用这份规则。

Node CLI 的 inspect、validate、validate-json、中文 explain 和 export 都支持这种写法。导出会将规则写入新描述文件，移动导出目录后仍能独立校验。引用仅限包目录内的本地文件，每份最多 16 MiB。纯 MoonBit 接口由调用者提供已内嵌的规则。

## JSON 批量行输入

0.3.0 新增 `validate_json_package`，可把多张内存 JSON 表一起检查，例如定位订单引用的商品编号。可用命令行直接检查两份 JSON 文件，见[可复制的命令和错误示例](docs/zh/json-input.md#用命令行检查商品和订单)。中文解释可用 `node scripts/explain.mjs --json 描述文件 资源名=文件 ...`。库调用见[订单与商品示例](examples/json-consumer/main.mbt)。

`input_from_json` 接收顶层 JSON 数组，元素既可以按字段顺序的数组，也可以是按字段名取值的对象；对象键顺序不影响字段顺序。原生 JSON 数字/布尔不再转字符串：

```moonbit
let input = @core.input_from_json("books", #|[[1,"MoonBit"],[2,"数据"]]
).unwrap()
let report = @core.validate_json_table("books", fields, input)
```

规则与 CSV 对等：`null` 和缺失属性都视为 Missing；原生数字只用于 integer/number，原生布尔只用于 boolean，其他标量不会被偷偷字符串化；对象行出现未声明属性会报 `extra-property`。字符串值仍使用与 CSV 相同的严格词法。批量输入完全在内存中处理，不做流式或固定内存承诺。详见[JSON 批量输入](docs/zh/json-input.md)。

## 从 CSV 生成规则草稿

```sh
node scripts/infer.mjs examples/shop/products.csv
```

草稿只包含可推断的字段类型，不会猜主键或 `required`，也不会修改原 CSV；目标描述文件已存在时拒绝覆盖。默认采样前100条，可用 `--sample N` 调整；整个文件仍会读入并解析。前导零编号和不兼容混合类型回退文本，整数与小数混合可推断为 number。生成后请人工编辑，再 `validate` 和 `export`。详见[从 CSV 生成草稿](docs/zh/inference.md)。

## 作为 MoonBit 库使用

从本版固定标签运行示例：

```sh
git clone --depth 1 --branch v0.46.1 https://github.com/Kleinrat/MoonFriction.git
cd MoonFriction
moon update
moon run examples/check-csv --target js
```

在自己的模块中使用时，先按[安装说明](docs/STABLE-API.md)添加依赖。一张表可以直接导入根包，调用 `check_csv`。返回的每条诊断包含 `resource`、`row`、`field`、`code`、`message`。下面的完整程序保存在 [examples/check-csv](examples/check-csv)，可以直接运行。

```sh
moon run examples/check-csv --target js
# stock row 3: sku (primary-key-duplicate)
```

需要构造字段、复用已解析的规则或验证跨表关系时，在调用包的 `moon.pkg` 中加入：

```moonbit
import {
  "Kleinrat/frictionless/src/core",
}
```

高级 API 的包路径为 `Kleinrat/frictionless/src/core`。文件 I/O 不进入核心库；调用者可以提供从任意来源获得的表头和原始字符串记录。

```moonbit
let fields = [@core.field("id", @core.Integer), @core.field("title", @core.Text)]
let report = @core.validate_table("books", fields, ["id", "title"], [["1", "MoonBit"]])
println(report.valid())
```

上述代码需要在调用包的 `moon.pkg` 中导入公共包，并放在函数中；完整可运行示例见 `src/main`：

```sh
moon run src/main --target js
```

API 主入口：

| 函数 | 用途 |
|---|---|
| `parse_data_package` / `DataResource::read` | 读取通用包描述符并通过宿主解析资源 |
| `parse_descriptor` | 读取用于表格校验的数据包描述符 |
| `parse_table_schema` / `validate_table_schema` | 不建数据包，直接解析并校验单表的 Table Schema |
| `input_from_csv` | 将常规 CSV 转换成表输入 |
| `encode_csv_record` | 将一行文本字段写成逗号分隔、CRLF 结尾的 CSV，可直接交给文件或网络写入器 |
| `parse_tabular_csv_settings`、`TabularCsvSettings::decode` | 从方言描述读取使用转义符的表头和字段 |
| `input_from_json` / `validate_json_table` | 批量 JSON 行输入与类型化校验 |
| `infer_table_schema` | 从表头和样本生成保守的规则草稿 |
| `cast_cell` | 在缺失值匹配之后转换逻辑类型 |
| `validate_table` | 校验字段及行数据 |
| `validate_primary_key` / `validate_foreign_key` | 检查类型转换后的键 |
| `validate_package` | 组合多表与关系校验 |

仅在对应报告 `valid()` 为真后使用逻辑表进行后续处理。独立调用测试覆盖数据包、独立 schema、流式行检查、JSON、关系计划和索引等调用方式。[1.0 升级复验](docs/STABLE-API.md)

## 测试与交叉验证

```sh
moon fmt --check
python3 scripts/check_warnings.py
sh scripts/build.sh
moon test --target js
node scripts/test_host.mjs
python3 scripts/test_path_policy.py
node scripts/test_beginner.mjs
node scripts/test_infer.mjs
node scripts/check_diagnostics.mjs
node scripts/test_tutorial.mjs
python3 scripts/test_embedding.py
```

可选的官方 Python 工具交叉验证（只用于测试，运行库不需要 Python）：

```sh
python3 -m venv .venv-reference
.venv-reference/bin/python -m pip install -r scripts/requirements-reference.txt
.venv-reference/bin/python scripts/test_reference.py
```

CI 运行 MoonBit 单元测试、中文诊断映射检查、教程命令和独立 MoonBit 消费者示例；host 集成测试覆盖导出、内容保留、覆盖拒绝和路径包含检查。使用 Frictionless Framework 5.21.0 核对7个正反用例、另外两个示例，并验证导出包和自动推断草稿能被该工具读取。这些结果仅证明已测场景，不等价于完整规范认证。

## 兼容性与边界

开发目标为完整实现 **Table Schema v1** 与 **Data Package v1**。当前源码的已验证行为和待补规范条目见[兼容范围与验证状态](docs/COMPATIBILITY.md)。

校验声明了自定义 profile 的包时，可以用 `--profile-schemas profiles.json` 提供 profile ID 或 URL 到 JSON Schema 文档的映射。MoonBit 调用方可通过 `DataPackage::validate_profiles` 使用同一套校验。示例命令为 `node scripts/cli.mjs inspect-package datapackage.json --profile-schemas profiles.json`。

缺失值按物理字符串精确匹配后再转换。省略 missingValues 时采用 `[""]`；显式空数组保留空字符串。空 CSV 记录不被跳过，BOM 在 CLI 与库接口中一致处理。记录号是逻辑数据记录号，不是包含表头的物理文件行号。

从文本及 JSON 数字字面量读取的整数和小数可保留精度。超出普通整数或浮点表示时，逻辑值使用 `BigIntegerValue` 或 `ExactNumberValue`。导出保留原始数据。

Node CLI 的批量入口在内存中加载资源，每个源文件限制 16 MiB。大型本地 CSV 可使用 Node 的 `validate-external` 或[原生 `validate --external`](docs/NATIVE-VALIDATION.md)。这些命令适用于本地可信输入。

## 结构与许可

- `src/core`：MoonBit 数据模型、描述符、转换、约束、键与 CSV 适配。
- `src/api`：供 CLI 调用的 JSON 边界。
- `scripts`：I/O、构建、独立调用和交叉验证。
- `reviews`：规范审查、代码审查和问题修复记录。

原创代码采用 [MIT](LICENSE)。CSV 解析复用 NyaCSV 0.3.4（Apache-2.0），参考 [来源与许可](NOTICE.md)。这是新实现，不是 Python Frictionless Framework 的移植。

