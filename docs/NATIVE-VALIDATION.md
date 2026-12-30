# 用单个程序检查数据包

解压 [原生 ZIP](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.45.8)，进入含有 `examples` 的目录。Windows PowerShell 把 `./moonfriction` 换成 `.\moonfriction.exe`。这几条命令不需要 Node、Python 或联网。

```sh
./moonfriction replay
./moonfriction validate examples/shop/datapackage.json --format text
./moonfriction validate-schema examples/producer/stations.schema.json examples/producer/stations.csv
./moonfriction infer examples/producer/stations.csv --schema-only
```

若业务编号在 Python 工具中通过，在这里报 `pattern`，可先查看 [正则兼容样例](PATTERNS.md)。

第一条在临时目录中复验订单错引、交付回执、站点数据与一场真实比分更正，结束时应见 `"ok":true`。在商店样例中，商品和订单各有两行。回放将订单 102 的商品改为 999，定位到 `orders.csv` 第 3 行，随后模拟生产者确认该文件的字节变动。更新后的回执能通过全量核验，订单仍违反外键规则。接收方要分别检查“是否收到指定内容”和“内容能否用于业务”。

## 把自己的表接进来

- `validate` 以包描述文件所在目录解析数据文件、schema 和 dialect。可使用包内相对路径、多文件资源、内联数据、JSON 和 CSV。校验字段类型、约束、主键、组合键和表间引用。本地外部文件声明字节数或摘要时，按路径顺序核对原始字节。内联资源没有独立文件字节，未执行这两项检查。输入应为稳定的本地普通文件，避免并发写入。不会下载远程引用或放宽路径检查。
- 自定义 profile 用 `--profile-schemas profiles.json` 提供本地 JSON 对象，按 profile 标识映射到规则。需要显式绑定隐藏文件时对每个名称重复传 `--bind-hidden NAME`，两种选项互斥。参见[支持范围](CONFORMANCE.md)与[已知差异](INTEROP.md)。
- `validate-schema` 适合单个 CSV，可传 `--dialect dialect.json`。自引用能在表内处理。若外键需要另一张表，报告 `foreign-key-scope`，请把两张表写入同一个包再执行 `validate`。
- `infer` 使用默认 UTF-8 CSV，前 100 条记录用于推断，扫描至文件末尾检查语法与列数。单条记录按 Unicode 标量计数，上限 1 Mi，样本最多 4 Mi 个 UTF-16 码元，表头最多 4,096 列。`--schema-only` 只写出规则对象。先复核编号前导零、金额精度、主键和必填约束，再把规则作为长期契约。

## 检查无时区时间和独立几何对象

```sh
./moonfriction validate examples/frictionless-import/datapackage.json --format text
./moonfriction validate examples/frictionless-import/datapackage.json --external --strict
```

第一条通过并指出 `events.csv` 第 2 行的两个字段。`datetime-no-zone` 表示按原文保留了没有时区的日期时间。`topojson-fragment` 表示独立几何对象通过了结构检查，缺少弧表，无法验证弧引用。第二条将这两个值判为类型错误，退出 1。去掉 `--strict` 后，外存模式与内存模式同样可以读取这条记录。

`validate` 和 `validate-schema` 支持 `--strict`、`--compat-frictionless`（默认）和 `--reference-frictionless`，一次只选一个。选择参考模式时请检查引号恢复告警，避免误把跨行合并当成完整数据。默认及严格读法拒绝损坏的引号。原生内存模式可报 CSV 错误并退出 1，外存读取中断时退出 2，错误写入标准错误流且 `complete` 为假。[策略和行数说明](INTEROP.md#七个历史反例)

## 读懂结果和文件位置

两种校验命令默认输出 JSON，也可选 `--format text` 或 `--format sarif`。自动化先看退出码。0 表示通过，1 表示发现校验问题，2 表示未完成，此时从标准错误流读取 JSON。`--max-errors N` 限制展示数量，默认 100，接受 0 到 10,000。设为零仍计算 `error_count`，SARIF 在省略诊断时附加 `moonfriction.truncated` 提示。

有告警时，JSON 的 `warning_count` 表示告警总数，`warnings` 最多列出 100 条。无告警时省略这两个字段。告警不占用 `--max-errors` 的错误名额，不改变退出码，SARIF 中对应 `level: warning`。即使出现告警，也要检查错误和退出码。

数据包、表结构或方言文档的 JSON 语法错误、重复成员名、外置规则类型错误都返回 1，在标准输出给出诊断。缺文件或解码失败返回 2。另作配置的 `--profile-schemas` 文件若语法错误或根值不是对象，返回 2，重复成员名返回 1。[外部文件对照脚本](../scripts/test_native_validation.py)可加 `--compare-node` 复核。

原生外存扫描遇到使扫描中断的 CSV 结构错误时返回 2。Node 的 `validate-external` 对同一错误沿用返回 1 的约定，读取它的报告时要同时检查 `complete`。[五条入口的逐项对照](benchmarks/native-exchange.json)记录了两种扫描行为。两端的描述符错误都返回 1，但 `complete` 字段可能不同或缺省。请综合退出码、`ok` 和 `errors` 判断。

- `resources[].rows` 按资源统计数据记录，各分片合计，跳过表头，跨行字段仍算一条。遇到字段错误时，内存模式可能省略出错的表，外存模式仍可列出该表读到的记录数。判断是否通过请看退出码和 JSON 的 `ok`。
- 诊断的 `row` 从第 1 条数据开始编号。`source.startLine` 和 `source.endLine` 指向所在文件的物理行。`source.path` 在包内相对于描述文件目录，单表为 CSV 文件名。
- 文本和 SARIF 定位时会补上调用参数中的目录。SARIF 的 `artifactLocation.uri` 通常相对于启动命令的工作目录，空格、`#` 和 `%` 会转义。若目录含 `..`，先按文件系统解析，避免把 `link/..` 指向错误的父目录。绝对路径使用 `file:` URI，分享前请检查其中的本地路径。原始来源仍在 `properties.source` 中。

## 同时检查大表与关联键

```sh
./moonfriction validate examples/shop/datapackage.json --external --memory-mib 4 --partitions 4 --max-errors 10 --errors-jsonl findings.jsonl
```

`findings.jsonl` 需为新文件名。通过时它为空。有问题时每行一条本轮有效诊断，包含未进入摘要的错误。字段错误可能暂缓相关的主外键检查，例如数量不是整数时，先修正类型再重跑，才能查出同一张表中的无效商品引用。`--temp-dir DIR` 可指定已存在且有足够空间的本地目录。安装报告前会重新读取并核对写入的内容摘要。若发生写入失败，保留原输入，换新路径重试，切勿依赖未完成的报告。

| 选择 | 适用条件与代价 |
| --- | --- |
| 默认内存模式 | 外部文件单份最多 16 MiB，合计 64 MiB。内联与 JSON 资源需在内存中解析，限制摘要个数不会限制校验时的所有分配。 |
| `--external` | 本地 CSV 和多段 CSV。流式解析，并在磁盘上排序和合并关联键。大 JSON 或内联资源应先转换成单独的 CSV。 |
| 两种模式 | 控制文档每份最多 4 MiB，引用文档合计最多 16 Mi 个序列化 UTF-16 码元。CSV 数据支持 UTF-8、UTF-16LE 和 UTF-16BE，UTF-16 逐文件按开头的字节序标记读取，未带标记时按小端。显式 UTF-16LE 或 UTF-16BE 与开头标记冲突时退出 2，提示具体分片。 |

`--memory-mib` 为排序缓冲区预算，范围 1 到 256，默认 4。进程还需要解码、归并、记录、规则与诊断空间。`--partitions` 默认 1，可选 2、4、8 或 16，每个分区至少分配 1 MiB。超长记录会受预算限制。默认方言下，未用于约束、行规则或键的普通文本可以跳过内容分配，仍检查 CSV 结构和列宽。按类型化键分区，最终比较完整键，避免把散列碰撞当作相等。临时文件可能包含输入的敏感值，选用可信目录。

### 0.45.1 千万行混合订单

[五轮原始读数](benchmarks/native-mixed-0.45.1.json)来自同一台 macOS arm64。0.45.0 使用公开附件，0.45.1 为本地 rc3 候选，二进制摘要见记录。每轮交替顺序，使用完全相同的 CSV，含 36 万条跨行备注、热点键、空键和复合外键配错。每个进程都输出与独立 SQLite 查询一致的 1,201 项诊断，逐条核对字段、记录位置和物理行跨度。

| 版本 | 耗时中位数与范围 | 峰值 RSS 中位数 | 临时文件峰值中位数 | 归并次数 |
| --- | ---: | ---: | ---: | ---: |
| 0.45.0 | 79.59 秒（51.45–94.03） | 13.500 MiB | 1258.07 MB | 72 |
| 0.45.1 | 41.49 秒（29.69–78.87） | 13.906 MiB | 666.31 MB | 15 |

原生程序按键宽选择归并路数，优先合并较小的有序段，以相对行号保存诊断位置。此批输入临时文件峰值下降 47.0%，耗时中位数下降 47.9%。进程峰值 RSS 中位数略有上升。4 MiB 是排序缓冲参数。测量时系统同时运行其他测试，缓存未清空，时间波动见表。不能据此推算其他平台的速度或内存上限。

在 macOS 或 Linux 解压对应平台的两个原生版本，把程序绝对路径分别赋给 `OLD` 和 `BIN`，在新版本源码根目录运行。

```sh
python3 scripts/benchmark_native_external.py --binary "$BIN" --baseline-binary "$OLD" --rows 10000000 --rounds 5 --memory-mib 4 --scenario mixed --require-merge > mixed.json
python3 scripts/check_native_bench.py mixed.json
```

### 0.45.0 一千万行实际用量

原生和 Node 两条路径各跑三轮，**六次都定位到相同的 1,191 条异常**。Python 重新解析两份 UTF-8 CSV，用 SQLite 3.54.0 查出 1 条重复主键和 1,190 条外键错误。脚本逐项比对错误码、资源、字段、数据行、文件和物理行范围，重复主键还核对首次出现的位置。[原始读数与每轮诊断摘要](benchmarks/native-external-0.45.0.json)

合成输入包含 100 万条商品记录和 900 万条订单，覆盖超出 JS 安全整数范围的编号、前导零、引号和跨行字段。两端的排序预算均为 4 MiB，错误上限均为 10,000。每轮交替调整先后顺序，每次启动新进程。计时包括命令启动和输出，排除数据生成、SQLite 查询和输入核对。首次计时前及每次命令结束后都核对两个 CSV 和包描述文件的 SHA-256。

| 运行路径 | 用时中位数 | 最短至最长 | 峰值 RSS 中位数 | 临时文件峰值 |
| --- | ---: | ---: | ---: | ---: |
| 原生外存，单分区 | 135.595 秒 | 94.435–221.639 秒 | 13.547 MiB | 1,146,160,594 字节 |
| Node.js 24.24.0 外存 | 124.012 秒 | 62.636–298.061 秒 | 246.016 MiB | 1,179,560,156 字节 |

本次原生进程的峰值内存较低，耗时中位数多约 11.6 秒。RSS 取自 macOS 的 `wait4`。临时文件统计来自各自的 `peakTempBytes`，原生计入排序文件和诊断日志，Node 统计排序文件。两端均不含输入和 SQLite 对照库。本组外键错误只涉及一种地区值错配，其他键分布需要另测。

测量时间为 2026-12-27 13:32:47–13:49:23 UTC。Apple 芯片 Mac 当时还有其他任务运行，未清空系统缓存，耗时波动较大。原生程序是用 `moonc 1.0.0-rc3` 编译的本地 0.45.0 候选版，SHA-256 以 `4c7cc09506a4` 开头。测量早于最后一次 UTF-16 字节序修订，结果仅适用于这次本地构建和负载，不能推断最终发布包或 Windows、Linux 的性能。

**快速复核记录**可在源码根目录用 Python 3.9 或更高版本运行，无需安装依赖或生成千万行数据。

```sh
python3 scripts/check_native_bench.py docs/benchmarks/native-external-0.45.0.json
```

应见 `"ok": true`、`"matching_host_diagnostics": 6` 及 `independent.errors` 为 1191。脚本按生成规则独立推算 CSV 字节数、异常所在行及诊断摘要，将记录中的 CSV 摘要与固定值比较，并重算各项中位数。复核记录不会重新测量时间和内存。

**重新测量**需在 macOS 或 Linux 上留出数 GiB 空闲空间，准备 Node.js 24 和原生程序，令 `BIN` 指向原生程序。Linux 还需 GNU `/usr/bin/time`。

```sh
sh scripts/build.sh
python3 scripts/benchmark_native_external.py --binary "$BIN" --rows 10000000 --memory-mib 4 --rounds 3 --compare-node --require-merge
python3 scripts/test_native_journal.py --binary "$BIN"
```

## 复核一致性与历史失败

[差分记录](benchmarks/native-exchange.json)含 22 个合法包、24 个单项错误包和 7 个[历史反例](INTEROP.md#七个历史反例)。[脚本](../scripts/test_native_exchange.py)对照原生与 Node 的内存、外存命令和 MoonBit API 的 JS 导出。严格读取有 6 个策略差异。四个 CLI 入口还会按默认与参考模式重跑全部 53 个包，结果见 `default_cli` 和 `reference_cli`，分别有 3 和 0 个策略差异。样本限本地 UTF-8 CSV、内嵌 schema 和方言。参考端用 Python 3.12 和 Frictionless 5.21.0，其中 6 个包还用 SQLite 和 DuckDB 复核组合键。

独立的 94 包测试可分两步复现。先记录参考工具实际读到的值、拒绝原因和 Python 严格 CSV 的判断，再用同一批输入测试 4 个入口及 3 种策略，共 1,128 次。输入或参考观测摘要变化会中止测试。使用下面同一个 Python 环境。

在源码根目录运行。先执行 `sh scripts/build.sh`，准备 Node.js 24，并将 `BIN` 设为原生程序路径。以下命令共用一个 Python 环境。

```sh
python3.12 -m venv work/exchange-env
PY=work/exchange-env/bin/python
"$PY" -m pip install -r scripts/requirements-reference.txt duckdb==1.3.2
"$PY" scripts/test_import_holdout.py --freeze-only --output work/frozen.json
"$PY" scripts/test_import_holdout.py --binary "$BIN" --frozen work/frozen.json --output work/import-holdout.json
"$PY" scripts/test_native_exchange.py --binary "$BIN" --check --output work/exchange.json
"$PY" scripts/test_native_exchange.py --binary "$BIN" --replay work/exchange.json
```

若分开安装依赖，主解释器需要 DuckDB 1.3.2，生成与重放命令都加 `--reference-python PATH`，指向装有 Frictionless 5.21.0 的 Python 3.12。选用此版本是为了复现 `%I` 对空格补位的处理，例如 ` 9:05 PM`。

`--check` 比较整份快照。遇到新分歧时保留 `--output` 文件，修复后用 `--replay` 单独复验。它会逐项重跑 `unexpected` 中的全部失败用例及对应实现，包括没有缩减样例的失败，再检查 `reduced` 中的所有缩减样例。若仍有意外分歧，命令会失败。上面的正常快照没有意外分歧，只重放一条已知差异 `2024-1-1`，预期输出 `{"replayed": 1}`。

要复核历史日期，在生成和重放时都加 `--baseline-cli work/baseline-018/scripts/cli.mjs`。按[历史版本构建步骤](INTEROP.md#复跑独立工具和旧版)准备该文件。旧实现误拒的样例缩减为一条 `2024年2月9日`，重放时还会验证当前五条路径均可接收。
