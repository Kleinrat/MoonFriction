# 更新记录

## 0.46.1 — 2026-12-31

- 修复读入大计数和深分组时提前拒绝合法规则的问题。MoonBit 使用区间记录可达字符位置，按需匹配，保留语法、执行超限和值不匹配的不同诊断。
- 扩展显式 Python 模式的命名组和引用、定宽后顾、条件组、原子组、局部标志。普通 XSD 规则保持整值匹配。[样例和预算](docs/PATTERNS.md)
- 新增[局部信息原样交付](docs/UPSTREAM-V1.md#原样交付缺少上下文的字段)。无时区时间和独立拓扑几何对象可保留原文和告警，普通导出与严格校验不变。
- 加入[W3C 复验](docs/W3C-PATTERNS.md)和跨模式差分。默认导入对三个代理区块名作兼容处理，显式 XSD 和严格模式仍按规范排除。

## 0.46.0 — 2026-12-31

- 修正 Python 模式下同一段字符类减法在两个工具中含义不同却未告警的问题。默认仍按 XML Schema 判定，`inspect` 可在交付前提示可能的差集歧义。
- 在 MoonBit 核心实现正负前瞻、编号反向引用、局部大小写、Unicode 词边界与占有式量词。新增 `FieldPattern::matches`。执行超限单独返回 `pattern-limit`，保留数据行和字段。
- 增加[商品编号反例及独立读回测试](docs/PATTERNS.md)。解压后的 Windows、Linux 和 macOS 命令行程序使用同一批规则与 Python Frictionless 对照。

## 0.45.9 — 2026-12-30

- [更正复验页](docs/CORRECTIONS.md)和离线 HTML 改用不含旧版 `extension-functions.c` 的 SQLite 浏览器构建。仍可在浏览器中逐行比对更正结果并下载 SQLite 对照结果。

## 0.45.8 — 2026-12-30

- Node 的 inspect 预检字段，普通导出保留规则并提示 Python 读回风险。新增 [MoonBit 正则转换与两种导出副本](docs/PATTERNS.md#把规则交给其他工具)，支持已知 Unicode 区块别名的显式规范化。
- Python 专用副本使用绝对末尾匹配，防止多余换行和顶层分支造成意外通过。共享副本继续使用 XML Schema 语义。
- 在独立数据包中重放 21 个 Python 编译异常，用实际 Frictionless 5.21.0 读回成功导出的包，并逐项改坏七个字段检查错误位置。

## 0.45.7 — 2026-12-29

- 新增 [正则模式](docs/PATTERNS.md)。只切换编号、金额等字段的正则读法时，可独立保留日期、年份和损坏 CSV 的处理策略。
- 默认使用 XML Schema，出现相反判定时按单元格告警。Python 模式覆盖 Unicode 简写及其反集、转义、锚点、末尾换行和常用量词。未知 Unicode 区块仍拒绝。
- 用 Frictionless 5.21.0 校验同一批数据包，在三个系统对比解压后的原生程序、Node 与外存入口。参考工具无法判定的规则单独列出。

## 0.45.6 — 2026-12-29

- 修正 Table Schema 的 `pattern` 整值匹配、字面 `^` 和 `$`、转义、字符类与重复次数检查。显式参考读法保留旧锚点，[旧规则迁移](docs/STABLE-API.md#0456-升级提示)。
- 统一键索引，逐行处理第二张表，原生 `csv diff` 分批写出报告。保留冲突顺序和物理行号，仍需读取原始文本。
- 增加跨平台原生包回放，逐字节比较历史报告，用 SQLite 核对三份 OurAirports 数据中的 26 个变动编号。

## 0.45.5 — 2026-12-29

- 修复显式日期格式中非 ASCII 文字的大小写匹配。对缺少星期的孤立周数和混用的周历给出定位告警，严格读法仍拒绝这两类格式。
- 增加 Node `export --portable-dates`。可将 `%e` 换为 Python 接受的 `%d`，或把已核对的周日期写成明确日历日期。输出写入新目录前重新检查约束和外键。
- 增加[七组日期交换测试](docs/INTEROP.md#日期交接)和[独立调用示例](examples/date-consumer)。在公开机场目录的[两次历史交付](docs/CONSUMER-AIRPORTS.md)中用 SQLite 与 Python 逐个核对发生变化的编号。

## 0.45.4 — 2026-12-28

- 允许读取 v1 本地包内的普通隐藏目录，检查资源、schema 和方言的真实路径。拒绝敏感目标、目录穿越和包外链接。显式隐藏文件清单仍需逐项匹配。
- 默认导入未补零日期与可推断的月日歧义时给出位置和告警。显式日期约定优先，严格模式继续拒绝这些未声明的写法。
- 新增 `--reference-frictionless` 与 MoonBit `FieldPolicy::Reference5`。复核四位年份和两种 CSV 引号恢复时，报告受影响分片的行数和可能的记录合并。默认校验保留扩展年份并拒绝损坏引号。
- [七个历史反例](docs/INTEROP.md#七个历史反例)和[独立参考复验](docs/NATIVE-VALIDATION.md#复核一致性与历史失败)涵盖三种读法与四条校验路径。[升级提示](docs/STABLE-API.md)

## 0.45.3 — 2026-12-28

- 原生 `validate`、`validate-schema` 和 Node `validate`、`validate-external` 默认保留无时区的 ISO 日期时间，并对独立 TopoJSON 几何对象做结构检查。遇到这些值会报告位置及限制。依赖原先拒绝行为的检查请加 `--strict`。[同一数据包的两种读法](docs/UPSTREAM-V1.md)
- JSON 仅在有告警时增加 `warning_count` 和 `warnings`，最多展示 100 条。告警不计入错误数。原有 MoonBit 解析函数继续严格校验，可显式选择 `FieldPolicy::Frictionless5`。[升级提示](docs/STABLE-API.md)

## 0.45.2 — 2026-12-28

- 修复无时区日期时间的误拒与 UTC 误标、数字两侧空白的误拒，以及小数弧下标经舍入后通过的错误。对受影响的旧索引要求重建。[七项差异及保留判定](docs/UPSTREAM-V1.md)
- 新增[仓储、学校与时区表复验说明](docs/SCOPE.md)，对照修复前后的错误位置和参考工具读回结果。
- 补齐[软件](docs/SOFTWARE-NOTICES.md)和[数据](docs/DATA-SOURCES.md)声明。奥地利整表首次复验需联网，缓存后可离线使用。独立更正页面提供七组历史样例与一组合成时刻表。

## 0.45.1 — 2026-12-28

- 修复日历日期和年内序数组合、英文序数日期、十二小时制及部分数字后缀的误拒。统一非法 JSON 描述符和外置规则的错误分类。[上游字段差异](docs/UPSTREAM-V1.md)和[跨入口复验](docs/VERIFY-DISTRIBUTION.md)可独立重跑。
- 原生订单回放依次检查原始包、未批准变更、已更新回执的错误包和恢复后的包。分别给出交付完整性和数据有效性。
- [磁盘索引](docs/DISK-INDEX.md)支持批量增删改名。外存校验压缩行号记录，用按键宽调整的多路归并减少临时读写。[复验](docs/NATIVE-VALIDATION.md)
- 新增 [MoonBit 示例](examples/embedded-audit/)，演示接入自定义页存储、补录历史和重放受影响的批次。用[纽约航班档案](docs/ARCHIVE-WATCH.md)回顾两种告警规则的误报和漏报。

## 0.45.0 — 2026-12-27

- [Iris 历史复验](docs/IRIS-AUDIT.md)先用旧表生成复核名单，再用 SQLite 和修订记录核对。保留未更改的候选及不同选择规则的结果。
- [原生程序](docs/NATIVE-VALIDATION.md)可在本地校验数据包、单表及跨表引用，推断 CSV 规则，输出 JSON、文本与 SARIF。`replay` 一次演示订单异常、清单变更、站点导出与历史比分更正。
- [磁盘索引](docs/DISK-INDEX.md)支持按可信变更表局部更新、选路核验、证明与可交换 JSON 导出。新增并发、损坏与中断恢复测试。
- 外存校验按需投影、分区和归并键值，支持完整 JSONL 诊断。[一千万行测试](docs/benchmarks/native-external-0.45.0.json)按原始 CSV 行号和独立 SQLite 结果逐项核对。
- [五条校验路径](docs/benchmarks/native-exchange.json)与外部工具对照，记录已知差异、自动缩减反例并支持重放。
- [GitHub Action](docs/ROW-RULES-CI.md)能区分新增、延续及消失的异常。[独立导出实验](docs/producer.md)保留模板与可重跑输入。公开数据监测收到截断的下载时，丢弃残缺响应并有限重试。
- 修复显式 12 小时制格式对空格补位小时的误拒。SARIF 现在保留调用时指定的相对目录，绝对路径转换为文件 URI。写出完整诊断时，重新读取临时文件并核对内容后才安装到新位置。
- 修复无表头 UTF-16 输入可能将多行误当一行的问题。通用 UTF-16 按每个文件的标记选择字节序，显式 LE 或 BE 与标记冲突时指出文件并停止。使用 UTF-16 目标表的 [旧版 SQLite 索引需重建](docs/INDEX-SNAPSHOTS.md)。
- 兼容 Frictionless 5.21.0 重导出时生成的 `dialect.csv` 和编码别名，保留原始描述符。显式 v2 声明、内外层冲突、描述文件或引用对象中的重复成员名会报错。[兼容范围](docs/INTEROP.md)
- GitHub Action 按实际存在的列核对键值，缺列不再遮住同一行中的重复编号。磁盘索引拒绝双头记录中相交或越界的根页。修正带目录别名的打包路径和缺失的离线文件。

## 0.44.9 — 2026-12-25

- 修复原生 CLI 在 64 KiB 分批处把文件名中的 `],[` 当成清单分隔符的问题。旧清单可直接复验。新增真实文件读回、混合转义更新、新旧回执和错误 UTF-8 的回归检查。
- 减少重建树时的摘要检查开销、重复路径拆分和写出 JSON 时的字符串分配。仍检查原清单的所有条目和回执，保留 32 MiB 输出上限与原子安装。[复验方法与基准](docs/NATIVE-CLI.md#大清单读取与回归测试)

## 0.44.8 — 2026-12-25

- 原生文件清单按批读取常规状态，以二进制摘要保存树节点。十万文件全量核验峰值 RSS 中位数从 94.58 降到 51.92 MiB。[对照与局限](docs/NATIVE-CLI.md)
- 给七个已知互操作差异增加显式处理方法，保留默认校验。按字段约定日期含义，逐文件授权本地隐藏目录，修复两类引号错误并报告位置。[导入规则](docs/INTEROP.md)
- MoonBit 接口和两种 CLI 支持跨期比较主表与事件明细。区分新增、持续、恢复和无法判断，候选冲突时保留人工复核。[历史回放](docs/EVENT-COMPARISON.md)

## 0.44.7 — 2026-12-25

- Reuse bounded read buffers and stream the JSON inventory into a private staging file. Full checks keep a byte per expected slot and the first 32 unexpected paths in UTF-8 order. The 32 MiB state limit still applies.
- Add ShardTree::entry_at and ShardTree::index_of to inspect the committed inventory without copying it. Ordered inputs avoid sorting. Unordered inputs retain canonical receipt order.
- Replay a simulated size-only handoff over 14 actual OurAirports snapshots. Check receipt recovery, seven same-size runway edits and physical lines with independent Python and SQLite calculations. The five-table replay keeps its original command.
- Keep non-constructible types opaque across MoonBit RC1 to RC3. Read the running diagnostic count and retained entries via RowValidator::error_sample without copying the entire sample. Use finish for a detached snapshot.

## 0.44.6 — 2026-12-22

- Check paired CSVs, event totals, references and field dependencies using standalone MoonBit executables for Windows x64, Linux x64 and Apple silicon. No Node installation is needed at runtime.
- Add a reusable fixed-inventory `ShardTree` with staged updates and shared-ancestor reuse. Verify whole deliveries, selected paths and single-file proofs. The JSON state and the Node SQLite cache exchange receipts and proofs only.
- Reject duplicate keys and fractional indexes before rounding in trace plans, event rules and file proofs across the native and Node tools. Integral decimal and exponent spellings remain valid.
- Build each test mutation in a temporary directory outside the report tree. A concurrent `moon test` no longer discovers incomplete copies under `work/mutation`.
- Apply the same UTF-8 order in both tools before selecting the first 32 file mismatches. A diagnostic containing supplementary characters now includes the same filenames.
- Test the actual ZIPs without command lookup on PATH. Compare against separate CSV and SQL readers, historical data and the existing host. Publish [measured gains, regressions and limits](docs/NATIVE-CLI.md).

## 0.44.5 — 2026-12-20

- Match Python strptime for standalone or leading fractional seconds and for day 366 of an ordinary year under explicit ordinal formats. Keep invalid calendar dates and out-of-range ordinals rejected.
- Compare 42 typed values and their near misses, 11 paths, and 10 constraint or CSV cases. Preserve seven reviewed differences and reduce import regressions against both the November cutoff and the preceding release.
- Reopen actual files from three writers with two generations of readers, in-memory and external validation. Run the offline replay from both release archives and the historical comparison in CI. See [the scope and evidence](docs/INTEROP.md).

## 0.44.4 — 2026-12-20

- 新增 `audit_event_totals` 和 `csv events`，按业务键检查双边明细的归属、计数及总表，可区分无主记录、身份冲突、超额、不足和未知数值。
- 附 CC0 历史赛果及更正前后两版的复验。SQLite 核对一处比分矛盾，DuckDB 独立核对 33 个月的状态和事件。保留三个月内没有确认恢复的观察结果。
- 源码、Windows 和离线包提供用例。新增无网络回归、错误输入与定期快照对照。

## 0.44.3 — 2026-12-19

- `csv lineage --external --state-dir` 持久化两期投影、引用、复制差异与传播前驱。改价、撤销、改键、换父项与重复键恢复只重算相关键与可达路径。
- 默认逐文件校验 SHA-256，可选由可信方锚定的完整变更清单。区分两种证据范围，保存 MFD1 内容根与绑定计划的修订回执。
- 从中断、写入竞争、摘要错误和历史损坏中安全退出。用 Python CSV、递归 SQLite 和无状态重算逐轮比较，报告首次建库、重复运行、稀疏修订和完整重算的实测成本。

## 0.44.2 — 2026-12-19

- [字段追踪](docs/CSV-LINEAGE.md)自动选列，保留跨行原始坐标。完整机场与跑道两期原表可直接处理。
- 增加磁盘模式，用前驱记录一条最短路径，终端显示有界样例，支持逐条导出完整事件和返回冲突行号。
- [独立核对](docs/LINEAGE-SCALE.md)覆盖四份未裁剪原表、千万行稀疏变更、百万行集中变更和循环引用。

## 0.44.1 — 2026-12-17

- 用 [14 期 OurAirports 数据](docs/HOLDOUT.md) 检查告警后同一编号和字段是否恢复原值。把时间窗口不足的事件单列，保留未命中的实验结果，提供离线重放和原始文件核验。
- [CSV 方言](docs/DIALECT-TOKENS.md)支持多字符字段与记录分隔符。批量、分块、外存与 Action 使用相同规则，旧版索引有复用回归。
- [分片完整性校验](docs/SHARD-INTEGRITY.md)提供分层摘要、事务更新、局部证明和全目录复核。局部更新依赖可信且完整的变更清单。
- [字段级追踪](docs/CSV-LINEAGE.md)按稳定键和显式映射区分新增复制差异与潜在下游影响，给出两期值、行号和可检查的路径。

## 0.44.0 — 2026-12-17

- 兼容旧版 CSV 写入器在带引号的字段末尾对转义符和字面引号的写法。批量与分块解析保持一致，继续拒绝闭引号后的杂字符。新增 [Python 和 Frictionless 跨表对照](docs/CSV-EXCHANGE.md#输入契约)。
- 修复普通数值列拒收 Unicode 十进制数字、周日期跨年时误报类型错误的问题。保留文本编号的原始拼写。
- 增加源码包 `python3 scripts/check_distribution.py --unpacked` 复验入口。CLI 未构建时提示构建步骤。
- 修复带单位数值的符号、小数点及分组符处理。核对整数元数据的原始精度。使用 `bareNumber: false` 的数值目标表需[重建索引](docs/INDEX-SNAPSHOTS.md)。
- 扩展 `date` 的 `any` 格式，覆盖紧凑日期、英文月份和年份在末尾且日月顺序明确的日期，避免空格改变日月判断。[兼容边界与复验](docs/COMPATIBILITY.md)
- SQLite 快照逐条校验分片元数据，保留 MFS1 摘要格式。[十万分片测量](docs/INDEX-SNAPSHOTS.md#大量分片的完整性校验)
- [OurAirports 定时巡检](docs/PUBLIC-WATCH.md)区分已核实的数据告警与运行故障。使用只读令牌查询提交，保留手动运行的严格退出码。SQLite 独立核对上一次正常快照中的缺失编号，Python 另算各组的数量告警。

## 0.43.0 — 2026-12-13

- 修复数字带币种、全角和其他 Unicode 十进制数字时的截断，核对类型、约束及跨表比较。修正引号未闭合时末尾换行造成的 CSV 行号偏差。
- 增加 [Iris 历史更正](examples/iris-correction/README.md)复验。用 SQLite 对照两期各 150 条记录，重算三处测量值变化对聚类得分的影响。
- 大状态头按批编码并累计校验和。五万条关联明细再次漏交时，Native 进程的峰值 RSS 中位数由 293.203 降至 110.797 MiB。保留[原始记录、未提速的情形和适用范围](docs/VOLUME-MEMORY.md)。

- 修复默认 time 拒绝带时区时钟的问题。普通和外存校验支持跨午夜比较并保留超过微秒的有效小数。
- 识别 Frictionless Framework 的 multipart 扩展，拒绝输入份数不一致的混合表格，修复导出时漏检本地引用表结构的问题。[兼容边界](docs/COMPATIBILITY.md#交换检查与适用范围)
- 优化大批引用失效时的索引恢复与原生进程读写。[两万条关联的删除、补交和复发对照](docs/VOLUME-MEMORY.md#一条主记录关联两万条明细)
- SQLite 新库增加持久化写入标记，旧库继续可用并支持显式升级。增加外部回执比对和同事务全库审计，修复 ASCII 终端下中文结果已提交却报错的问题。[兼容性与升级说明](docs/INDEXED-MONITOR.md#防止覆盖错误的历史)
- MoonBit 拒绝与合格历史、活动断链或已知分组矛盾的投影，保留同一期修复前合法出现的告警。加入三期机场数据的增量交付示例，逐期核对完整记录。
- 分组数量监控改为按有序窗口归并。乱序输入复制后排序，保留原始列序和分组顺序。增加[内存对照与复验](docs/VOLUME-MEMORY.md)。
- 索引恢复使用独立的计数校验，减少重复评分和分组表复制。SQLite 按历史告警密度选择读取方式，保留总量、补交和复发检查。损坏的二进制记录给出受控错误。
- 增加 [IANA 国家代码与时区归属的 MoonFrame 接入示例](examples/iana-gate/README.md)，检查连接前两类错误相互抵消的情况。添加[本地发行包解压复验](scripts/check_distribution.py)。
- 修复默认时间跨午夜时无法重新读取归一化值的问题。保留显式时区格式的比较键。普通校验与外存校验在纯注释分片上统一报告缺少表头。
- 分批解码大型 SQLite 投影中的引用和发生历史。[五万条关联明细重测](docs/VOLUME-MEMORY.md#压力复验五万条明细)逐期核对 SQL 和完整输出。
- 增加 [MoonBit 窗口示例](examples/volume-scale/main.mbt) 和基于有理数的独立检查，覆盖 64 期窗口、重复组、跨期缺席及阈值边界。
- 大状态头分批解码，保持版本 1 序列化结果。拒绝时间超前或告警标志矛盾的活动记录。
- 用三期 OurAirports 全量数据复现分类总数不变、地区数量下降的情况，按编号区分分类变化和实际缺失。

## 0.42.0 源码标签（未发布安装包）

- [外存校验与磁盘诊断](docs/SPILL-MEMORY.md)在连续缓冲区记录键和行号，改为按序号排序。保留原有 UTF-16 顺序、磁盘格式及批次界限。新增可独立复用的 [MoonBit 分块排序接口](examples/sort-consumer/main.mbt)。
- 临时文件读取现在也会检查单个块内以及最后一段超限的记录。补充嵌套归并、摘要破坏、跨块字符和拆开代理对的回归验证。
- 用相同的合成数据包与 MBTA 原始档案逐次比较新旧版本。SQL 反连接复核错误与物理行，注入的错误与上游原始记录分开计量。
- 新增 Linux WebKit 和 Firefox 持续检查，覆盖本地试用、历史更正回放及断网打开。
- 修复 Firefox 刷新后对账策略可能沿用上次的组合列和空白选项。新页面首次读文件恢复默认，同一对账过程中换表保留显式选择。
- 修复恢复索引时当前期为空、历史分组宽度与状态头不一致可能导致进程中止的问题。在写入前拒绝此类状态。

## 0.41.0 — 2026-12-12

- [流式导出 CSV 和 SARIF](docs/EXPORT-MEMORY.md)与 JSON 共用两表扫描器，保留全部异常和跨行关联证据。新增 [MoonBit 消费示例](examples/export-consumer/main.mbt)。不改变批量 API、浏览器和原生 JSON 命令的输入边界。
- 修复 CSV 文件尾解析失败时，错误 JSON 混入标准输出的问题。现在先完成私有暂存，解析失败退出 2，诊断写入标准错误。下游管道已接收的数据无法撤回。
- 对照 0.40.0 的百万行跨行明细及 9 万项异常报告，用 Python 逐项读回。CI 增加 12 万项导出、超长多字节键、截断、管道和磁盘故障复验。

## 0.40.0 — 2026-12-12

- [原生两表对账](docs/NATIVE-LOOKUP.md)复用 MoonBit 流式解析与报告逻辑，支持 JSON、复合键及按类截断。短单列 ASCII 编号按页紧凑存储，尾行号按需分配。与 Node 和三款外部工具同场核对。
- [代码重新分配检查](docs/CODE-DRIFT.md)追踪两期都存在却改归其他对象的代码，保留字典行号、受影响引用与历史编号。用 OpenFlights 两期机场目录及同一份历史航线复验。
- 磁盘关联追踪和代码检查只提取所需字段，仍核对完整记录的引号、列数、长度和物理行。修复只读导入误用导出文件名限制的问题，并在 CI 真实调用仓库 Action 检查航线切片。

## 0.39.0 — 2026-12-12

- 默认 `reconcile` JSON 逐块读取两表，跳过未选列内容。MoonBit 新增 `LookupAccumulator`，分页保留不同主键和必要行号，按类别限制样本。[九组内存实测](docs/SAME-TASK.md#两版对账对照)逐字节核对新旧输出。批量 API 及 CSV、SARIF 输入仍保留解析后的表。
- 修复显式时间格式缺省分量、部分 Unicode 数字、带偏移时刻的比较、小数点单侧数字与带单位整数界限的误拒。更严格地识别微小经纬度越界和 GeoJSON 定义字段冲突。[旧版反例及独立读回](examples/exchange-regression/README.md)。
- CI 增加百万行明细、百万主键和大比例异常回放，检查两组性能表、语料与原始报告之间的一致性。跨平台数值仅用于本机对照。

## 0.38.0 — 2026-12-12

- 修复自定义时间格式中秒小数与时区偏移小数贪婪匹配末尾数字的问题。独立差分在 0.37.0 找到 42 个触发输入，本版同批 528 组通过。新增[故障注入及反例缩减](docs/MUTATION.md)。
- 新增 MoonBit 原生 [DeliveryMonitor::stage_index](docs/INDEXED-MONITOR.md)，附 SQLite 事务宿主，支持稀疏恢复、有限回执、全库审计与空间回收。原有日志接口继续可用。
- 增加 [OurAirports 公开快照监测](docs/PUBLIC-WATCH.md)，保留相邻发布版本、字段和行号的独立复验结果，支持离线切片和定时工作流。
- 增加[四种工具同任务测量](docs/SAME-TASK.md)，公开固定种子、运行次序和全部耗时、内存及答案摘要。

## 0.37.0 — 2026-12-12

- 增加纯 MoonBit 的 `DeliveryMonitor`，接收行变更，沿主子表引用跟踪异常，支持批次修订、检查点恢复、存储后端和结构化事件证据。现有 CSV 命令保持兼容。
- 通过 SQLite 从完整表独立复算 71 个批次（含 23 次修订），核对 Native、JS、Wasm-GC 的 213 份报告，并覆盖并发冲突、事务回滚、重启和损坏记录。[验证记录](docs/benchmarks/native-monitor-0.37.0.json)
- 发布[八组真实更正](docs/CORRECTIONS.md)的网页、离线版与命令行复验。覆盖六类数据，核对上游原件和摘录，逐项运行正向、反向与自比。Windows 工具包增加列车时刻表示例。

## 0.36.0 — 2026-12-12

- 交付监控可按 CSV 逻辑记录比较快照，重算变化行和关联记录，校验原始文件与检查点。大面积变更自动全量回放，支持绑定可信摘要的生产方变更文件。
- `csv evidence` 用稳定身份、明确审批和订单引用区分已授权变更、未解释差异及断链，保留原始告警。提供 MoonBit 调用样例。
- 加入十万组可复现的自动差分测试、失败缩减与重播，保留千万行五档变更测量和跨进程回归用例。

## 0.35.0 — 2026-12-12

- [增量监控](docs/MONITOR-INCREMENTAL.md)新增 `--external --state-dir DIR`，校验历史输入和索引摘要后续算。覆盖中断、冲突写入、同日补交、复发和状态损坏。保留全量模式与原有回执格式。
- [异常归因](docs/MONITOR-CAUSES.md)新增 MoonBit 证据和解释接口，内存与磁盘报告列明事实、可能原因和排查步骤。验证等量替换、连续缺号、多重断链和大于明细上限的计数。
- [四种方法对照](docs/MONITOR-PEERS.md)在同一组 11 次交付上核对 csv-diff、Frictionless、DuckDB 与 Python、MoonFriction 的结果。增加五期公交数据的增量对照和千万行合成数据记录。

## 0.34.0 — 2026-12-12

- [连续交付监控](docs/CSV-MONITOR.md)新增 `--external`。用临时磁盘索引处理大表，跨期保留异常历史，按完整计数识别恢复和复发。完整明细仍可使用原有小表模式。两种模式共用规则与回执。
- 增加 [MoonBit 单窗口数量检查](examples/window-consumer/main.mbt)。监控按序归并历史分组，含缺席分组补零、同日修订和未核实引用的回归验证。
- 新增[八次交付与百万分组压力测试](docs/MONITOR-SCALE.md)。提供 Python 独立复核、合成数据的资源记录和五期公交数据的跨模式比对。同步更新 Windows 命令包、离线复验包和持续集成。

## 0.33.0 — 2026-12-12

- `csv trace --external` 用磁盘索引和分层遍历追踪多表引用，区分直接断链与潜在影响。`csv manifest create/verify --external` 增加独立的 v2 流式清单。两种命令均分开报告完整计数、证据示例和截减状态。[规模复验](docs/DELIVERY-SCALE.md)
- 清单拒绝空白来源名和不可能的物理行间隙，即使内容重新计算过摘要也会检查。原 v1 文件仍使用原命令。
- 新增 [csv monitor](docs/CSV-MONITOR.md) 与 MoonBit 数量检查接口。按业务周期比较，保留部分补交、恢复、复发和未核实引用。回执可用外部摘要校验。
- [公开异常基准](docs/PUBLIC-BENCHMARK.md) 对照总量、分组、整行差异及按键比较，独立核对缺失编号、引用归因和行号。离线包及 CI 加入相应复验。

## 0.32.0 — 2026-12-12

- `csv diagnose --external` 在磁盘上比较两期大表，逐行输出异常和组内收支，支持按输入快照恢复。新增千万行受控实验与公开公交逐条复验。
- `trace_csv_dependencies` 和 `csv trace` 追踪多表影响，循环保留最短路径，区分已断开的引用与潜在下游影响。
- `csv manifest create/verify` 核对生产端交付清单。以文件、键、分组和内容指纹定位缺失分区、连续编号、疑似截断或改号。可使用独立传递的 SHA-256 摘要。
- 新增 `python3 scripts/replay_delivery.py` 串联异常与修复。CLI 和离线包提供新命令，浏览器保留原来的小表诊断。

## 0.31.0 — 2026-12-12

- 新增 `diagnose_csv_versions` 和 `csv diagnose`，按稳定记录键定位缺失、新增、移组与冲突，按组核对数量变化。计数阈值不会过滤消失的唯一键。
- 可同时检查两期关联表，区分目标消失、引用改动、历史问题和新增引用。网页及离线 HTML 提供一键门店演示与 JSON 下载，Windows 便携包包含四份样例。
- 用 Python CSV 与 SQLite 独立复验，增加等量替换、复合键和跨行记录回归。真实赛果复验逐场核对已知更正的 11 条记录和行号。

## 0.30.7 — 2026-12-12

- 网页和离线 HTML 支持按两列联合计数。默认显示达到阈值的提醒，可切换查看增加与未达阈值的变化。更换文件时校验所选列，并在空编号处标出文件和行号。
- 命令行 `csv counts` 支持用 `--group=--id` 选择以双连字符开头的列名。
- 增加两家门店条数变化相抵的样例，随离线复验包和 Windows CLI 分发。用 SQLite 逐组核对变化，按 MoonBit 的 UTF-16 排序验证含补充平面字符的编号。

## 0.30.6 — 2026-12-10

- JS 接口包显式声明为外部库，使用 MoonBit 的导出属性保留 40 个既有 JS 函数名，修复新版工具链阻断 Linux 和 Windows 检查的问题。

## 0.30.5 — 2026-12-10

- 按数值范围和后续字段解析无分隔日期。`%Y%m%d` 下的 `2024229` 读作 2024-02-29，非闰年的同一天报错。用 Python 和 Frictionless 交叉检查。
- 接受包内路径分量之间的连续斜杠。引用的资源和外置 schema 均可导入与导出，保留描述符原文。
- 试验台首页增加真实赛果复验入口，单表文件读取失败时显示文件名。日期与路径复验包提供逐例预期结果。

## 0.30.4 — 2026-12-04

- 路径校验按 Data Package glossary 拒绝隐藏文件夹（如 `.hidden/events.csv`），同时保留末段隐藏文件（如 `.hidden.csv`）和 `./` 当前目录段；资源、外置 schema/dialect、多片数组及导入/导出使用同一规则。
- 合法 POSIX 冒号文件名（如 `data/events:2024.csv`）不再被误拒；首段 URI scheme、Windows 盘符仍被拒绝，Windows 宿主对不能存储的 POSIX 名称给出明确的宿主限制错误。
- 自定义日期格式的 ISO 上下限覆盖相等边界、越界和无效日期；Python `datetime.date` 作为独立判据，并在符合性证据中注明 Frictionless 5.21.0 对该组合抛 `TypeError`。
- 版本标签 CI 执行已有的全量外部验证和固定 MBTA 样例；五期公开公交回放也接受版本标签触发。
- 清理 23 条 `moon check` 编译警告；保留的 `link.js.exports` 是 JS 宿主导出表，当前与发布工具链均支持，迁移到 `#export_name` 留作单独的 ABI 变更。
- `examples/asset-loans` 修正跨版本 `FieldType` 匹配并升级到当前发布版 0.30.3；保留 0.2.1 与 0.30.3 的实际独立消费证据，0.30.4 发布后按接入记录升级。

## 0.30.3 — 2026-12-04

- 自定义日期、时间和日期时间格式支持 Unicode 固定文字；例如 `%Y年%m月%d日` 可读取合法闰日，并继续报告不存在的日期。
- 包导入和导出接受资源、外置 schema 与方言文件中的当前目录段，如 `./data/./events.csv`。路径检查仍要求文件位于包内。
- 新增独立对照，验证数据包导入、错误行和导出后的日期值。[复验用例](scripts/test_package_literals.py)

## 0.30.2 — 2026-12-03

- 加快 `csv counts` 扫描带引号及跨行字段的 CSV。按班次分组时，本机九轮中位耗时从 245.73 ms 降到 118.74 ms；直接按跨行备注分组从 227.42 ms 降到 146.31 ms。两组完整输出与 0.30.1 一致，并通过 SQLite 核对。[复验方法与逐轮数据](docs/CSV-COUNTS.md)
- 加入跨块备注、转义复合编号、错误物理行号及宽行内存回归，并验证 0.30.1 的下游调用可以升级。

## 0.30.1 — 2026-12-03

- 加快 `csv counts` 对普通 CSV 行的分组计数。两期完整 MBTA 停靠表的本机中位耗时从 2.252 秒降至 0.739 秒，全部比较结果与 0.30.0 一致。提供逐轮计时、全引号对照和宽行内存回归。[复验方法与数据](docs/CSV-COUNTS.md)
- 浏览器试验台调整阈值时复用已统计的编号。更换文件或分组列会重新计算对应输入。

## 0.30.0 — 2026-12-03

- 新增 `csv counts` 和 MoonBit 分组计数 API。按一个或多个业务列对比两期记录数，可同时设置减少条数与下降百分比。
- 公交样例覆盖部分缺站、整组消失、总数持平和仅重排。两期 MBTA 完整时刻表按班次与 SQLite 逐组比对。[复验步骤](docs/CSV-COUNTS.md)

## 0.29.0 — 2026-12-03

- 两期 CSV 可按单键或复合键对齐，报告记录增删、字段前后值、新旧物理行号和无法配对的冲突。
- 跨表影响分析区分原有订单因目标删除而失效、订单自己改填引用和新订单引用缺失。提供 MoonBit 库、CLI、Windows 示例及 SQLite / csv-diff 独立复验。[用法与结果](docs/CSV-VERSIONS.md)
- 修复显式声明 Frictionless v2 的官方描述符被当作 v1 验证的问题。校验返回 `unsupported` 并指明未执行的版本。本版执行 v1 规则。
- 为使 GitHub 与 Mooncakes 使用同一版本号，本轮沿用注册表的 0.x 序列。GitHub 历史标签 v1.0.0 的根包及升级功能均包含在本版。

## 1.0.0 — 2026-12-02

本版通过 GitHub 固定标签分发。Mooncakes 当前开放 0.x 版本发布，1.0 用户可按工作区方式安装。

- 新增根包 `Kleinrat/frictionless`。调用 `check_csv(schema_json, csv_text, resource="stock")` 即可校验一张内存中的 CSV；保留 `src/core` 高级 API。[最小程序](examples/check-csv/main.mbt) · [稳定接口与升级说明](docs/STABLE-API.md)
- 升级回归使用 Mooncakes 0.28.0 内的九份历史消费程序，并用真实的 0.28.0 CLI 建立索引，验证直接打开、检测缺失引用、更新与重建的结果。
- 修复本地外置方言引用的处理：`inspect` 和显式传入 JSON 数据的 `validate-json` 均可解析资源的 `dialect.json`；损坏的方言 JSON 给出文件名、资源及字段。此前同一数据包可通过 `validate` 却在另两个入口报错。

## 0.28.0 — 2026-12-02

- 新增公交站点引用的多期回放。按时间输入 GTFS 目录或 ZIP，逐期用持久化索引、全量重建、独立 SQLite 查询检查同一批停靠记录。
- 记录每期增删的站点编号、扫描行数及进程开销，单独列出主动引入的反例和 CSV 物理行。提供三个离线小样、五期公开档案的固定清单和可重复执行的工作流。[操作与实测](docs/TRANSIT-REPLAY.md)

## 0.27.0 — 2026-12-02

- 表格规则支持同一行两列数值的 `<`、`<=`、`=` 比较。批量和流式检查都可定位源 CSV 的物理行，并给出两个列名和值。独立 Python 与 SQLite 检查循环、库存和温度三组输入。
- 提供可直接从其他仓库调用的 GitHub Action，读取检出目录中的 CSV 和 schema。浏览器试验台支持亲手将循环终点改坏再恢复。[三分钟复验](docs/ROW-RULES.md) · [下游 CI 用法](docs/ROW-RULES-CI.md)
- 修复同数量级小数的大小比较。对固定旧版实际重放，现接受满足上限 1.3 的值 1.21。
- 从 0.26.0 升级时，直接手写 MoonBit `TableSchema` 或 `Resource` 完整结构体字面量的调用方需补上 `row_rules: []`；使用解析 API 的调用方可继续读取原有 JSON。含新行规则或数值型小数界限的目标表需要用新文件名重建旧索引。[索引迁移](docs/INDEX-SNAPSHOTS.md)

## 0.26.0 — 2026-12-02

- 新增 `csv normalize` 和可独立调用的 MoonBit 行写出器。可把一种方言的本地文件转换给使用普通逗号 CSV 的接收方，保留跨行文本、引号和前导零。
- 用 SQLite 自带的导入器检查 Chinook 的 3,503 首曲目。原始转义写法让 133 个曲名和 124 个专辑编号读错，转换后 10,509 个文本值与源库全部相符。
- 修复批量读取两次去除 UTF-8 签名而误改首字段的问题。CI 编译 0.25.0，用同一个十字节文件复验旧版误报和新版修复。[从原始记录到结论](docs/CSV-NORMALIZE.md)

## 0.25.0 — 2026-12-02

- MoonBit 库、数据包和流式校验支持 CSV 转义符与关闭双引号成对转义。含跨行备注的测站样例随 Windows 便携包发布。
- 索引更新检查追加点是否位于逻辑记录边界。对以转义换行结尾的分片重新解析，防止留下过期的键。
- 修复移除注释时特定 CR/LF 组合导致的空记录丢失，保留可重复执行的 12,000 例批量与流式差分检查。
- 加入 Python CSV 逐字段对照和只读 Chinook SQLite 复验，覆盖 3,503 个曲名、347 个专辑及跨行错误定位。[复现方法与数据边界](docs/CSV-EXCHANGE.md)

## 0.24.0 — 2026-12-01

- 两表对账新增 SARIF 2.1.0 输出。六类问题带有固定规则编号、源 CSV 的物理行范围以及必要的关联台账位置。
- 新增 MoonBit 回调写入接口，命令行分块传送报告。大报告基准可在不生成单个长字符串的情况下统计百万条结果。
- 新增公开 IANA 数据的两条跨工具验证。MoonFrame 0.9.0 从 CSV 分组核对原始编号，Microsoft sarif-tools 3.0.5 从 SARIF 读回对应行号。[复现步骤](docs/RECONCILIATION-EXCHANGE.md)

## 0.23.1 — 2026-12-01

- 两表对账在非空明细编号只有少量能在台账中找到时显示实际比例，支持回到选列或保留当前结果。
- 读取失败时显示具体文件名、所属表和原因。重新选择文件后各表独立更新状态。

## 0.23.0 — 2026-12-01

- 对账前可预览两边的原始编号，自动匹配同名或明确对应的列；零交集时可返回选列。文件选择同时展示载入状态，空表和格式错误给出中文提示。
- 库、网页与命令行支持可选的编号首尾空白处理。保留前导零、大小写、源行和原始编号，报告清理产生的台账冲突。
- 完整问题清单可导出 UTF-8 CSV，保留关联台账位置、组合键及源值。网页保留 JSON 摘要与每类前 5 个样本。

## 0.22.0 — 2026-12-01

- 新增两表编号对账。支持独立 MoonBit 库、命令行和在线或离线浏览器。单列与组合编号使用相同的比较逻辑。
- 分别统计明细漏填、找不到编号和指向多条台账的情况，并列出台账中的重复、漏填和未引用编号。定位支持跨行记录，每类样本数可控。
- 用 SQLite 和 Python CSV 独立比对 IANA 时区数据及固定种子的组合键样本，并在浏览器中验证更正后重新对账的流程。

## 0.21.0 — 2026-12-01

- CSV 试验台展示所选字段的新旧规则及每条受影响记录的两版判定。交换规则后同步更新说明与下载目标。
- 唯一值或复合主键重复时，影响分析可返回首次出现的 CSV 行号。试验台可在同一处展开首次记录与重复记录，支持跨行备注。
- 增加 MoonBit 回归、Python CSV 行号对照及在线与离线浏览器验证。

## 0.20.0 — 2026-12-01

- 发布可直接转发的浏览器试用页及离线 HTML。浏览器运行 MoonBit 的类型推断与影响分析，支持自选 CSV、修改规则、查看物理原行、导出规则和试用记录。
- 新增模拟试用复盘及独立反馈入口。CI 在联网入口和断网文件两种模式下检查自选 CSV、反向比较和下载内容，再部署通过验证的静态页面。[试用说明](docs/TRIAL.md)

## 0.19.0 — 2026-12-01

- 新增可嵌入的 MoonBit `SchemaImpact` 和 `schema impact` 命令。一次读取 CSV，对比两版规则的逐行结果，提供限量样例和物理行号。可按退出码在 CI 中拦截新引入的数据错误。
- 增加 IANA 时区记录与 SQLite 逐行对照、主键诊断优先级回归、独立消费者与 Windows 便携包测试。[使用与复验](docs/SCHEMA-IMPACT.md)

## 0.18.0 — 2026-11-30

- 提供 Windows x64 便携 CLI、内置 Node.js 运行时和两个离线数据包示例。解压后可从 PowerShell 或命令提示符运行。
- 修正 Windows 上索引发布后同步目录导致的错误。新增 Windows 原生构建、索引恢复和解压包端到端回归。[使用说明](docs/zh/windows.md)

## 0.17.0 — 2026-11-30

- 加入 MoonBit 多表外键规划器。普通包校验自动处理依赖组、复合键反序共享和同来源遍历合并。新增 `plan`、行数估算、实际执行报告及可重复调用的下游库接口。
- 验证 50 表、142 条外键的合成包，使用 SQLite 递归查询核对循环与依赖，并逐条比对 7,104 条错误。公开两版本的工作量和端到端计时。[使用与复验](docs/RELATIONSHIP-PLAN.md)

## 0.16.0 — 2026-11-30

- 新增持久化外键索引，可跨进程使用、追加和截断分片，使用版本号、内容指纹和事务保护增量更新。提供 MoonBit 类型化键投影接口与四条 CLI 命令。
- 增加十轮 SQLite 与全量重建对照、进程中断恢复、并发写入及损坏检测回归。公开十万条商品上的复现实验与逐轮计时。[使用与验证](docs/INDEX-SNAPSHOTS.md)

## 0.15.0 — 2026-11-30

- 新增 `validate-external` 和可嵌入的 MoonBit 外存排序与跨表校验接口。支持本地 CSV 分片、主键、唯一性及共享复合外键，保留源文件和物理行号。
- 用 SQLite 逐条核对百万商品、两百万引用及真实 MBTA 公交停靠数据。新增损坏暂存、空间耗尽与中断清理验证。[复现方法和资源用量](docs/EXTERNAL-VALIDATION.md)

## 0.14.0 — 2026-11-30

- 引入可复用的 MoonBit 外键索引。批量包校验在同一目标资源、相同有序列组合之间共享索引。
- 用 SQLite 独立计算预期错误，并与 0.13.0 对照端到端性能，公开原始数据及复现步骤。CI 编译故障版本验证回归检查能发现遗漏。
- 加入 IANA 2025b 国家与时区关系数据包、双工具错误定位验证及独立 MoonBit 消费者。[实现与验证](docs/FOREIGN-KEY-INDEX.md)

## 0.13.0 — 2026-11-30

- 批量与流式 CSV 共享方言配置，流式 CLI 支持 `--dialect FILE`，包括注释、多行、空格和空值标记。
- 年份和年月接受可选时区，范围校验按周期起点比较；`temporal_order` 显式返回不可比较状态。
- CSV 错误附带物理文件和起止行。分片数据的重复主键同时指出首次出现的位置。
- CI 对照重建[符合性实测报告](docs/CONFORMANCE.md)，记录参考工具之间的差异。

## 0.12.0 — 2026-11-30

- 批量包校验支持带注释的 CSV、分隔符后空格、额外缺失值标记及默认忽略大小写的表头。批量和流式入口均可使用竖线等单字符分隔符和自定义引号。
- 对数据包贡献者、数据包来源和资源来源的邮箱执行格式检查。
- 新增可运行的测站观测数据包，验证导出读回、带换行的备注与重复主键所在的逻辑记录号。

## 0.11.1 — 2026-11-29

- 最低编译器要求提高至 `moonc 1.0.0-rc1`，构建脚本和 CI 共用版本检查。
- 增加版本检查回归，覆盖旧版本拒绝、候选版本和正式版本识别。
- 在 `moonc 1.0.0-rc1` 下验证构建、110 项 MoonBit 测试、19 个教程代码块及独立消费者和跨工具交换。
- 更新 README 和 2026-11-29 测试记录。规范覆盖范围和已复现的差异见[兼容性记录](docs/COMPATIBILITY.md)。

## 0.11.0 — 2026-11-27

- 自定义 datetime 的 `%z` 支持秒和 1–6 位小数秒偏移。使用整数微秒转换到 UTC，并以转换后的值校验范围和唯一性。
- 默认 datetime 与 Data Package 的 `created` 校验已公布的历史闰秒。无时区的 `year` 和 `yearmonth` 支持负值和超四位年份。
- 内置表格 profile 校验资源声明、Table Schema 和内嵌 JSON 行结构。
- 110 项 MoonBit 测试通过。新增 Python `strptime`、Frictionless Framework 和 `xmllint` 对照，覆盖有效输入、错误输入和导出读回。
- 带时区的年份和年月、XML Schema 正则的部分语义、元数据邮箱格式及部分 CSV Dialect 行为仍有差异。[兼容性记录](docs/COMPATIBILITY.md)

## 0.10.0 — 2026-11-26

- 自定义日期和时钟格式支持英文月份与星期、年内日序、ISO 周日期、12 小时制和 C locale 格式简写。
- GeoJSON 检查边界框维数、范围及跨国际日期变更线的经度。TopoJSON 对解码后的坐标和各几何对象检查边界框。
- 新增包和资源的自定义 profile 校验。MoonBit API 接收 JSON Schema 文档映射，CLI 可用 `--profile-schemas FILE` 传入同一份规则。
- 增加与 Frictionless Framework 和 Python jsonschema 的正反例及导出读回对照测试。仍待补齐的规范条目见[兼容性记录](docs/COMPATIBILITY.md)。

## 0.9.0 — 2026-11-26

- 混合包校验支持多分片 CSV、内嵌 JSON 及显式启用的 HTTP(S) 资源、描述符和外部规则。
- XML Schema 正则新增字符类减法、Unicode 16 属性和 XML 名称类。日期时间新增小数秒，TopoJSON 新增端点衔接和环闭合校验。
- 新增通用 Data Package 描述符、资源和 schema 读取 API，以及 `inspect-package`、`export-package` 命令。
- 扩展 Table Schema 的日期时间、集合、时长和地理类型，支持精确数值、字段格式和更多约束。
- 新增标准数据交换案例及规范覆盖记录。 新增 Cell 变体和 Field 元素。使用完整结构体字面量或穷举匹配的调用方请按新 API 更新，例如通过 `field()` 创建默认字段。

## 0.8.1 — 2026-11-20

- 为 `schema diff` 提供五个可运行示例，说明退出码、stdout/stderr、枚举增删成员和错误报告。CI 使用同一组样例检查命令行输出。

## 0.8.0 — 2026-11-20

- 字段类型变更时保留原有类型记录，并附一条 `fieldConstraints` 记录，展示新旧必填、唯一、枚举、数值和长度约束。
- 复合主键仅变更字段顺序时使用 `primaryKeyOrder / orderOnly`。依赖差异报告的调用者请识别这一新增分类；主键成员变化仍需复核。

## 0.7.0 — 2026-11-20

- 新增 MoonBit API `diff_table_schemas` 和 CLI `schema diff OLD.json NEW.json`，报告字段规则的收紧、放宽和需要人工复核的结构变化。
- 保留枚举的大整数精度，分别报告新增和移除的成员。订单示例演示比较、交换方向以及用实际数据校验。

- 整数字段范围超出安全整数区间时明确报告需复核，避免舍入掩盖差异。增加固定 IANA tzdb 2025b 数据的规则变更与参考工具对照示例。

## 0.6.0 — 2026-11-20

- 新增 `validate-stream SCHEMA.json DATA.csv`，分块读取 UTF-8 CSV，支持分号、Tab、自定义单双引号及跨块多行字段。
- 使用 `--max-errors N` 限制数据错误样本，完整扫描后仍返回总记录数和错误总数。结构错误会标记扫描未完成。
- 加入单字节分块、异常输入、35 MiB 文件回归及与批量校验、参考工具的对照检查。

## 0.5.0 — 2026-11-20

- 新增 MoonBit 单表逐行校验接口，支持已解码文本行和 JSON 对象或数组行。
- 可限制错误样本数量，同时获取总记录数和完整错误计数。复用批量字段规则，支持精确唯一值与复合主键检查。
- 提供十万行独立调用示例与回归测试，覆盖索引大小、缺失和重复键、JSON 整数精度及批量诊断对照。外键继续使用批量校验。

## 0.4.0 — 2026-11-20

- 新增 CSV 和 JSON 共用的枚举约束，可校验字符串、整数、有限数值和布尔值。直接用完整结构体字面量创建 `Field` 的调用者需补 `enum_values: None`；用 `field()` 构建的代码沿用默认值。
- 支持资源级 CSV 方言，可配置逗号、分号、Tab 和单双引号，导出保留原始数据。
- 命令行支持本地相对路径引用共享 Table Schema，导出自动内嵌规则。
- JSON 可使用中文 explain 检查并定位错误，外键错误报告源字段。

## 0.3.0 — 2026-11-20

- 新增 MoonBit 接口 `validate_json_package`，按资源名校验多张内存 JSON 表的字段、主键和跨表外键。
- 新增 `validate-json` 命令及商品、订单示例。JSON 文件的原始数字文本传入 MoonBit，保留 64 位整数编号精度。
- 覆盖 CSV 与 JSON 诊断一致性、缺表、重复表、错误外键、格式错误和文件读取失败。

## 0.2.1 — 2026-11-19

- 修复推断的误导性0/1提示：仅所有非缺失整数样本均为0或1才提示；不改变推断类型和校验语义。
- 覆盖1/2、0/1/2、负数、单个0/1与缺失值回归。
- 核心API兼容0.2.0；独立应用改进以GitHub当前源码为准。

## 应用示例更新 — 2026-11-19

- JSON申请输出新增field_validation、business_validation和中文notice，保留ok兼容。
- 教程使用可重复运行的唯一临时目录，并自动实际运行两轮。
- 独立应用升级公开依赖到0.2.1，验证推断提示已修复。
- 精确说明可配置采样、完整读入及兼容/不兼容混合类型行为。
- 新增独立物资借用检查应用，固定使用注册表0.2.0，核心库API不变。
- 增加公开依赖安装、规则确认、业务错误修复及导出/官方工具读取的CI闭环。
- 提供真实试用反馈表；尚未进行外部试用，不宣称真实采用。

## 0.2.0 — 2026-11-19

- 新增独立 Table Schema 解析与单表校验 API；跨表外键以 `foreign-key-scope` 明确报告。
- 新增类型化 JSON 批量行输入，定义 null/缺失/额外属性/字段顺序和数字精度策略，并与 CSV 对等测试。
- 新增从 CSV 表头与样本生成保守规则草稿的 MoonBit API 和 `scripts/infer.mjs`，包含采样/歧义提示、拒绝覆盖和人工编辑闭环。
- 新增诊断代码、中文文档、独立消费者示例与官方工具读取推断草稿的对照测试。
- 兼容范围仍是明确子集；发布检查与记录见 docs/RELEASE-0.2.0.md。

## 0.1.2 — 2026-11-10

- 中文解释与文档表格共用一份诊断映射，覆盖23种当前核心/JSON接口诊断代码。
- 新增源代码诊断覆盖检查、缺失映射与新代码的反向验证、生成文档一致性检查。
- 新增固定表头错误数据包；四类错误均可在临时副本中修复并通过。
- 从中文教程提取并执行19个实际命令块，检查预期退出码及源样例不变。
- 保持核心 API 和 JSON 输出格式兼容。

## 0.1.1 — 2026-11-10

- 新增中文解释入口 scripts/explain.mjs，提供错误位置、原始诊断码、中文含义及修复建议。
- 新增三类故意无效的演示数据包：类型错误、主键重复、外键悬空。
- 新增中文入门、错误演示与参与方法；CI 增加新手入口和错误样例回归。
- 保持 MoonBit 核心 API、JSON CLI、验证语义及支持范围兼容0.1.0。

## 0.1.0 — 2026-11-09

首个公开版本：本地 CSV 数据包、类型和约束、主外键校验、导出与官方工具交叉验证。
