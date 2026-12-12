# 分组很多时，怎样少占内存

一家连锁店每天上报每个门店、商品组合的销售条数。没有收到新修改时，索引不必重新读取全部订单。但如果历史里有几万个分组，构造计数表和查找旧告警仍会占用不少内存。这次把评分、查询和状态恢复分开测量。

## 快速复验

在 v0.43.0 源码根目录执行以下命令。示例使用合成记录，只需 MoonBit。末尾的 reverse 会把每期记录改成倒序。

```sh
moon update
moon run examples/volume-scale --target native -- 10000 8 reverse
```

前八期每组各有 5 条。新一期第一个分组消失，最后一个分组仅剩 1 条。总数应从 50,000 变成 49,991，报告按编号列出缺少 5 条和 4 条的两个分组。把 reverse 改成 sorted，报告应完全相同。也可以向示例传入一份自己的小窗口。

```sh
moon run examples/volume-scale --target native -- --review '{"previous":[{"total":3,"partitions":[{"group":["001"],"count":3}]},{"total":3,"partitions":[{"group":["001"],"count":3}]}],"current":{"total":0,"partitions":[]},"min_history":2,"min_drop":1,"mad_multiplier":3}'
```

## 总数相同，哪些记录变了

[OurAirports](https://ourairports.com/data/) 在 2026 年 12 月 10、11、12 日发布的三份全球机场表中，`small_airport` 都有 42,810 条。把前两天作为基线，第三天按 202 个国家或地区代码检查，美国从 15,215 变为 15,214，乌兹别克斯坦从 49 变为 50。全表数量检查没有告警。按国家设置最小下降量 1 时仅美国触发，调到 2 后没有告警。

用以下命令复验。首次下载约 38 MB，随后可加 `--offline`。三个[上游提交和文件摘要](../examples/volume-scale/airports.json)已固定，文件存放在 `work/airport-cache`。脚本用 Python 读取 CSV 和分组，将预聚合窗口送到 MoonBit Native 接口，用 SQLite 复核分组并在完整机场表中按编号查证两侧记录。这里只验证数量监控和事件解释，CSV 解析器另行测试。

```sh
moon build --target native --release examples/volume-scale
python3 scripts/test_airport_window.py
```

[上期](https://github.com/davidmegginson/ourairports-data/blob/b025de815aa02d2f0e4de740fb469f73d130e5ce/airports.csv)中的 16383（Chael Airport）在[本期](https://github.com/davidmegginson/ourairports-data/blob/921b4612fbd9266d07851c8f959ccb7da37b51b3/airports.csv)仍存在，分类改为 `closed`。613521（Kunkhodzha Airport）是新出现的编号。这个例子展示了公开数据分类发生变化时怎样排查告警，不能据此判定漏交、上游错误或实际机场关停。阈值 1 用于重放这次已知变化。

### 换成真实的增量导入

对相同快照另跑[分期交付示例](../scripts/replay_airport_index.py)。第一次命令已将数据下载到同一个缓存目录时可直接离线复验。以下命令以独立进程调用本地 CLI，不修改输入。

```sh
moon build --target native --release examples/indexed-monitor
python3 scripts/replay_airport_index.py --offline
```

| UTC 交付日 | 完整行数 | 交给 MoonBit 的行数 | 结果 |
| --- | ---: | ---: | --- |
| 12 月 10 日 | 86,505 | 86,505 | 分 18 次提交首期，积累基线 |
| 12 月 11 日 | 86,508 | 4 | 3 个新编号和 1 个已变更的编号 |
| 12 月 12 日 | 86,517 | 10 | 9 个新编号和 1 次分类变化，命中美国小型机场数量下降 |

这里以编号为键，只跟踪分类、国家或地区和名称。Python 读取完整 CSV，SQLite 比较相邻两天并生成变化集。MoonBit 在每次启动后恢复状态，检查变更并生成报告。每期用 SQL 双向差集核对全部四列，并对比 1,048 组计数。第二、三天的 4 条和 10 条是增量引擎的输入量，生成变化集依然读取全表。

示例另在临时副本中删除 16383。后续提交必须退出 2、标准输出为空，序号保持 19。正常副本仍能处理分类变化并到达序号 20。删除是故障注入，和真实数据中的分类变动分别报告。

## 哪些内存省了下来

- [MoonBit 评分](../src/core/csv_monitor.mbt)逐期检查分组宽度、非空值、重复项和总数。已排序的输入直接复用，每期只记录一个读取位置。乱序输入先复制该期的分区数组再排序，保留调用者的原顺序。按组合键合并时，对缺失期补零。每组共用一个计算中位数及绝对偏差中位数的数组，只有触发告警的结果需要保留。
- 给定 W 期历史、G 个不同分组，归并时每组扫描 W+1 个游标。每组的中位数计算还需要两次排序，历史最多 64 期。忽略输入和输出，有序路径的额外状态与 W 成正比。乱序路径还要保存乱序期的浅拷贝。大多数分组缺席、组名很长或告警密集时，时间和内存可能不同。
- [持久化恢复](../src/core/delivery_index.mbt)先校验历史，提交新数据时只评分一次。借用本次恢复独占的组计数验证已读取的记录，再恢复其计数。失败即丢弃本次临时状态。不会修改传入的数据库或投影对象。
- 版本 1 的状态头仍按原格式保存。读取大状态头时，先定位每期的分组数组，每 256 个分组交给标准 JSON 库解码。处理字符串中的引号和反斜杠时跳过转义字符。其余字段仍由标准库解码。写入时复用自动派生的元数据，逐项写出分组。加载时保留校验和、重新编码的完整文本比较及业务约束检查。单条超长分组或大量活动告警仍可能占用较多内存。
- [SQLite 宿主](../scripts/indexed_monitor.py)按索引最多探测 1,025 个历史数量告警键。没有告警时跳过分组解码，仅有全表告警时查询空键。最多 1,024 个告警时匹配当前和历史窗口，密集情况下回到窗口内的全部键查询。仍核验命中记录的摘要。新建的 SQLite v2 数据库会记录通过普通 SQL 绕过宿主所做的编辑。[恢复保护与旧库升级](INDEXED-MONITOR.md#防止覆盖错误的历史)说明哪些情况仍需全库审计或独立保存的回执。
- 仍须完整传递版本 1 状态头、历史分组和报告。遇到全量输出或大型历史窗口，内存仍会随数据增加。SQLite 投影和 Native 进程的峰值是分开测得的，不能相加或当作整个服务的峰值。

## 同一批输入对照

基线来自 [v0.42.0 源码](https://github.com/Kleinrat/MoonFriction/tree/v0.42.0)，候选是 v0.43.0。[逐次数据和源文件摘要](benchmarks/volume-memory.json)来自 macOS arm64。四轮交替先后次序，报告每项中位数。每次单独启动进程，用 wait4 记录峰值 RSS，计时包括启动和读写。未清理操作系统文件缓存，时间受同期任务影响。

| 独立进程与输入 | 基线 → 候选峰值 MiB | 基线 → 候选耗时 ms |
| --- | ---: | ---: |
| Native 评分，5 万组 × 8 期，有序 | 90.047 → 61.828 | 103.448 → 34.546 |
| Native 评分，同一批数据倒序 | 90.047 → 65.344 | 106.105 → 49.326 |
| Native 评分，5 千组 × 64 期，有序 | 67.766 → 47.250 | 65.487 → 26.763 |
| SQLite 投影，1 万行 1 组 | 15.226 → 15.320 | 30.190 → 30.387 |
| SQLite 投影，1 万行 1 万组，无历史告警 | 44.000 → 23.453 | 109.758 → 39.213 |
| SQLite 投影，1 万行 1 万组，曾有 1 次已修复告警 | 43.914 → 26.578 | 109.667 → 58.877 |
| Native 恢复，1 万行 1 组 | 2.383 → 2.492 | 2.206 → 2.195 |
| Native 恢复，1 万行 1 万组，无历史告警 | 44.609 → 35.344 | 82.459 → 46.612 |
| Native 恢复，1 万行 1 万组，曾有 1 次已修复告警 | 44.609 → 35.344 | 88.268 → 48.453 |

评分包含创建每期的输入。SQLite 对照先用基线建立一个 v1 库，再将副本升级为带写入保护的 v2 库。升级前后核对序号、回执及分类条数，再分别启动新进程生成下一期无增删时的投影。测量包含打开数据库和日常读取检查，未计建库和一次性升级。Native 恢复读取相同的投影，输出完整补丁。仅有一个分组时，两个阶段的峰值都有小幅上升。进程启动和系统分配器也会影响这些数值。表格数据不能推导出固定内存上限。

## 一条主记录关联两万条明细

合成一条线路和两万条引用该线路的明细。第四期删掉线路，补交后第五期又漏交一次，再补齐。第一次删除的 20,003 条证据包含 20,000 条断开的引用、1 个消失的主键、1 个消失的分组和 1 次总量下降。复发时旧告警必须再次被识别，不能当作首次发现。

| Native 阶段 | 峰值 MiB | 耗时 ms |
| --- | ---: | ---: |
| 建立索引 | 16.875 → 16.914 | 22.841 → 14.492 |
| 删除线路 | 106.609 → 43.484 | 82.919 → 72.325 |
| 补交线路 | 75.172 → 40.125 | 180.337 → 119.688 |
| 再次漏交 | 121.578 → 51.219 | 126.145 → 101.897 |

[原始四轮记录](benchmarks/index-cascade.json)沿用上表基线和交替次序。每个输入由同一份 SQLite 投影生成，所有轮次的完整补丁逐字节相同。每次提交后重启宿主连接，用另一套 SQLite 全表查询核对七份报告和每一条异常。表中只计 Native 子进程，含进程启动、读取请求、计算和输出。Python 解析、SQLite 读写和独立核对在计时之外。首次建库内存几乎没变，不能用删除时的降幅推算全部场景。

SQLite 原先取回关联编号后会逐条查找引用和历史。新实现按发生变化的主键范围连接引用与历史，再与显式更改的明细去重。这减少了宿主反复发起的查询，仍需读取每个相关明细。多主键和改挂情形见[投影回归](../scripts/test_volume_index.py)。

MoonBit 将未解决的告警按最多 256 个对象一批解码。写出大批结果时，逐块序列化原记录、出现历史和诊断，无须额外构造整棵报告 JSON 树。标准输入按 64 KiB 读取，完整接收后解码 UTF-8。[C 文件](../examples/indexed-monitor/stdio_chunks.c)只在 Native 示例中负责读写标准流。分块不拆分事务，原始请求、结果对象和索引头仍随数据量增长。应用侧仍要留够内存接收整份报告。

### 压力复验，五万条明细

同样的线路删除、补交和复发过程扩大到五万条。下表仍然比较 v0.42.0 和v0.43.0，只统计 Native 进程。七份报告和 SQLite 全量核对一致，四个测量阶段的新旧输出逐字节相同。[四轮原始数据](benchmarks/index-cascade-50000.json)

| Native 阶段 | 峰值 MiB | 耗时 ms |
| --- | ---: | ---: |
| 建立索引 | 39.234 → 38.172 | 53.834 → 34.562 |
| 删除线路 | 249.641 → 103.828 | 206.050 → 178.576 |
| 补交线路 | 180.531 → 97.844 | 429.163 → 286.120 |
| 再次漏交 | 293.203 → 110.797 | 299.384 → 247.735 |

之前分批处理了告警和输出，但补交时 JSON 投影的临时对象已占用大量内存。现在对长度超过 1,048,576 个 UTF-16 单元的非初始宿主请求，尝试分段读取。按宿主的紧凑字段顺序划分请求，链接和发生历史按完整元组分批解码。单批超过 16,384 个单元后，在引号之外的下一处元组边界切开。每个批次仍通过标准 JSON 解析和类型检查，遇到不同布局或切片失败会重新校验整个输入。超长单项、完整输入文本、状态头和最终结果仍受可用内存限制。

小请求保留整段解析。在状态头编码改动前的探索实验中，两万条删除的请求长 600,912 个单元，过早切分会使峰值从约 57 MiB 升至 68 MiB。这里的阈值是本机实验后的取舍，其他平台可能不同。[分段读取检查](../scripts/test_projection_chunks.py)将紧凑输入与两种整段解码结果逐字节比较，并把三种请求的结果与独立 SQL 对照。在两类数组的首个、第二个和最后切点分别注入四种损坏，共 24 次，全部必须返回错误。

[复验脚本](../scripts/benchmark_index_cascade.py)的快速模式覆盖 255、256 和 257 条诊断，包含跨块多字节字符、换行、引号及看似 JSON 的键名。测试还在 255、256、511、512 下标注入重复字段、额外字段、多余逗号及空对象值，重算外层校验和，确认全部 16 个损坏状态都无法生成补丁。

## 独立验证与重测

在 macOS 或 Linux 的本地源码根目录，用 Python 3.9+ 和当前 MoonBit 工具链运行。常规检查不需要历史仓库。

```sh
moon build --target native --release examples/indexed-monitor
moon build --target native --release examples/volume-scale
python3 scripts/test_volume_oracle.py
python3 scripts/test_volume_index.py
python3 scripts/benchmark_volume_memory.py --rounds 1 > work-volume.json
python3 scripts/benchmark_index_cascade.py --check-only
python3 scripts/test_projection_chunks.py
python3 scripts/benchmark_index_cascade.py --rounds 1 > work-impact.json
python3 scripts/check_volume_memory.py --replay work-volume.json --cascade work-impact.json
```

Python 使用有理数和标准库独立计算中位数及偏差，对照 177 个窗口，含 34 个应拒绝的输入。覆盖多列、补充平面字符、前导零、空组、缺席组、重复组、极大整数、错误总数及冷启动。SQLite 测试逐批比较旧告警读取集，验证更正后再次下降、稀疏与密集查询切换、错误记录及事务回滚。校验脚本复算四轮中位数，逐格核对本文 17 行表格，并检查结果摘要和测量方法，耗时或内存数字浮动不会导致测试失败。

重跑两版时，在未占用的临时目录中展开基线源码并复制相同的测量入口。保留目录便于检查。以下命令要求本地有对应标签。

```sh
baseline=$(mktemp -d)
git archive v0.42.0 | tar -x -C "$baseline"
cp -R examples/volume-scale "$baseline/examples/"
(
  cd "$baseline"
  moon update
  moon build --target native --release examples/indexed-monitor
  moon build --target native --release examples/volume-scale
)
python3 scripts/benchmark_volume_memory.py --baseline "$baseline" > volume-ab.json
python3 scripts/benchmark_index_cascade.py --baseline "$baseline" > impact-ab.json
python3 scripts/benchmark_index_cascade.py --baseline "$baseline" --children 50000 > impact-50k.json
python3 scripts/check_volume_memory.py --replay volume-ab.json --cascade impact-ab.json --large impact-50k.json
python3 scripts/test_delivery_head_compat.py \
  --reference "$baseline/_build/native/release/build/examples/indexed-monitor/indexed-monitor.exe" \
  --candidate _build/native/release/build/examples/indexed-monitor/indexed-monitor.exe
```

脚本逐次核对新旧输出的 SHA-256。分组示例另有独立计算的总量和两组预期损失。索引场景核对窗口内分组数、历史发生次数、读取量及当前无告警。它们是受控实验，不能视作真实用户采用或上游漏批。

### 已存状态能否继续读取

[状态头编码](../src/core/delivery_index.mbt)在活动告警或单期分组达到 256 条时分批追加 JSON，每批最多 256 项。校验和按原顺序累计，再对正文转义。输出前核对各数组的位置，布局不符时回到完整序列化。[Native 宿主](../examples/indexed-monitor/main.mbt)对外层字符串分段转义，每段最多 16,384 个 UTF-16 单元，避开代理对中间的切点。完整状态和单条大记录仍会影响峰值。

在五万条关联明细再次漏交时，Native 子进程峰值 RSS 中位数下降 62.2%。该比例仅指上表特定阶段，不包含 Python 和 SQLite 的内存。

[兼容性脚本](../scripts/test_delivery_head_compat.py)从空库开始，用旧版逐期生成下一次请求，并比较两个 Native 程序的完整标准输出。47 笔正常交易逐字节相同。另有 106 个损坏状态，包括 255、256、511、512 下标处的重复字段、未知字段和多余逗号。对正文变动重新计算校验和，防止只测到外层校验。候选实现拒绝了全部 106 个。v0.42.0 接受了其中 4 个，分别为小窗口和大窗口里的活动数量告警被改成非告警、首次出现时间晚于当前批次。

复验时 `accepted_before` 会列出旧版误收的个案。错误输出允许诊断文字不同，但必须返回单个带非空错误信息的 JSON 对象，不能崩溃或产生可提交的补丁。这组检查只针对项目自己的版本 1 存储格式，不证明外部数据标准完全兼容。
