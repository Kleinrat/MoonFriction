# 离线核对两次交付

[原生压缩包与 SHA256SUMS](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.44.7) · [解压后照着做](../native/README.md) · [源代码](../native/)

## 选哪个入口

| 任务 | 建议 |
| --- | --- |
| 自己核对两批记录，向同事转交一个程序和样例 | 下载文件名含 `native` 的 ZIP。Windows x64 用 PowerShell，Linux x64 和 macOS Apple 芯片用终端。无需安装开发工具。|
| 在程序内维护并更新一棵分片树 | 在已安装的 MoonBit 库中导入 `Kleinrat/frictionless/src/core`。参见下方示例。|
| 校验完整数据包和 Table Schema、磁盘归并、千万行或常驻增量索引 | 使用[完整 CLI](../README.md#运行) 和[大表指南](LINEAGE-STATE.md)。Windows 还可用带 Node 的 `windows-x64.zip`。|

原生包由对应系统分别编译、解压并运行。测试环境见 [CI](../.github/workflows/ci.yml)，覆盖 Windows Server 2025 x64、Ubuntu 24.04 x64、macOS 26 arm64。macOS 包的最低部署目标设为 15.0，CI 还会检查压缩包内程序的 Mach-O 版本信息。该设置不代表已在所有旧系统上实测。二进制依赖目标系统运行库。没有针对 musl、较旧 glibc、Intel Mac、Windows ARM 或其他系统做兼容性保证。文件未做代码签名或公证。下载后请从可信渠道核对 SHA-256。遇到系统策略阻止运行时可按组织要求从源码构建。

## 怎样读结论

解压进入 MoonFriction 目录，在两期赛果相同行数下，用五条进球明细发现一处总数不一致。换成上游更正后的表，两者一致。[这个差异的原始出处](EVENT-AUDIT.md)

```sh
./moonfriction csv events examples/pair-audit/prior.csv examples/pair-audit/goals.csv examples/pair-audit/goalscorers.json
./moonfriction csv events examples/pair-audit/fixed.csv examples/pair-audit/goals.csv examples/pair-audit/goalscorers.json
```

Windows 下命令开头用 `.\moonfriction.exe`。第一条返回 1，第二条返回 0。两条命令应分别执行，使用 `&&` 串联会在第一条停止。退出 2 表示输入错误、超限或未能完成计算，请查标准错误流中的 JSON。退出码 1 对应的复核结果写入标准输出。空输出、非预期退出和不完整报告都应中止交付。

- `csv diff` 报告新增、移除、变更和配对冲突，支持有序组合键。常规变更本身退出 0。如需阻止任何变化，请检查报告中的具体数组。键冲突返回 1。
- `csv impact` 追踪两张表中消失或改变的引用。`csv trace` 将受影响的记录串到多张表，可复查原始行号和传播路径。
- `csv lineage` 只保留计划用到的字段。直接复制值不符会触发复核。依赖关系只提供排查线索。不要把所有关联路径都当成已证实的数据错误。计划字段定义见[字段追踪](CSV-LINEAGE.md)。
- `shards` 的示例涵盖建清单、整批及抽样核验、更新、生成证明和独立检查。必须独立保存可信回执。第三方未经确认给出的文件及对应回执不能互相证明来源。

## 在 MoonBit 中复用

在调用包的 `moon.pkg` 中导入 `"Kleinrat/frictionless/src/core" @friction`。下面的调用方提供 UTF-8 文本的 SHA-256 函数和已审批的内容摘要，摘要使用小写十六进制。重开库存时应传入保存的 `revision~`，核对外部回执后再更新。

```mbt
fn revise(
  files : Array[(String, String)],
  revision : Int,
  expected : String,
  changes : Array[(String, String)],
  sha : (String) -> String,
) -> Result[@friction.ShardUpdate, String] {
  match @friction.ShardTree::new(files, sha, revision~) {
    Err(message) => Err(message)
    Ok(tree) => tree.apply(expected, changes)
  }
}
```

在长驻进程中保留同一个 `tree`，用 `index_of(path)` 查询位置、`entry_at(index)` 读取单条记录。未知路径或越界返回 `None`。需要完整副本时用 `entries()`，用 `proof(path)` 生成单文件证明。每次成功更新后应持久化新清单和修订号，再独立保管新回执。库只处理清单和摘要，调用方负责按真实内容计算摘要、核对路径并保证变更清单完整。

[实现](../src/core/shard_tree.mbt)按路径 UTF-8 字节排序。固定文件集合有 n 条记录。初建需排序和建树，空间与 n 成正比。更新 k 个不同叶子至多逐层处理 k 条路径。每个父节点最多读取 16 个孩子，重复祖先只更新一次。所有新节点和回执先暂存，全部成功才更改树。相同内容保持原修订号和回执。旧回执、未知或重复路径、无效摘要和修订号溢出均拒绝。[边界及回滚测试](../src/core/shard_tree_wbtest.mbt)

命令行使用 `MFD1-json-v1`，每次都读取并重建元数据，更新时另写一份完整 JSON，保留原文件。上述稀疏更新复杂度仅适用于已打开的树。文件内容按块处理，整批读取至多同时发起 8 个文件任务。完整重开清单的开销会随 n 增长。新旧宿主共享 [MFD1 规则](SHARD-INTEGRITY.md)，可以交换回执和单文件证明。SQLite 与 JSON 文件不可直接互读。`branches` 在原生更新中仅统计变更后重算的父节点。

## 适用边界

- CSV 用 UTF-8、逗号和双引号。每份最多 16 MiB，总计 64 MiB，每行最多 4,096 列，最多保留 4,194,304 个单元格，累计扫描上限 1,000,000 个数据行次。预算按输入和计划计算，并非峰值内存承诺。计划文件最多 1 MiB、256 张表、1,024 条关系和 1,024 个字段映射。路径相对于计划文件，支持 `./` 和重复的 `/`。不跟随表路径内部的符号链接，不跨出计划目录。
- 追踪计划、事件规则和分片元数据的 JSON 对象中不能有同名成员（含转义后重名），嵌套最多 64 层。数值须为 0 到 9,007,199,254,740,991 的精确整数。举例来说，索引 `1.0` 有效，`1.00000000000000001` 和 `1e-1000` 无效。这里的规则不限制 CSV 数据单元格的精度。
- 清单文件最多 32 MiB、100,000 个文件。路径选择和更新列表各最多 16 MiB。状态和凭据放在交付目录外。只支持本地普通文件，拒绝交付内部的链接和特殊文件。使用稳定、只读的输入快照。并发期间的元数据复核能发现部分变化，无法替代系统快照。新增、删除、改名需要重新建立基线。
- 局部核验和更新只读取指定文件的内容。`coverage=selected` 不能排除漏报的修改。交付前用独立取得的回执执行全量 `verify`。全量检查按原清单顺序报告缺失或内容不符的文件，再按路径的 UTF-8 字节序列出新增文件。最多展示前 32 项，汇总计数包括未显示项。已存在的目标文件不会被覆盖。异常终止可能留下临时目录，旧清单仍可核验。

## 交付清单的内存开销

原生程序在全量扫描时最多并发读取 8 个文件，每个任务复用 64 KiB 缓冲区。核对时用清单位置记录存在和内容匹配状态，每个预期文件占 1 字节，额外路径只保留按 UTF-8 排序的前 32 个名称用于报告。文件时间、大小和链接信息仍会复核。写状态时分批编码，按实际 UTF-8 字节累计，超过 32 MiB 会放弃临时文件。

已排序的输入只需一次线性顺序检查。乱序输入仍需排序。程序仍在内存中保存树、路径与元数据，读回清单需要解析完整 JSON。清单长度和文件数量都会影响峰值内存。只更新 10 项也要重新打开旧清单，并写出完整的新清单。

下表从 0.44.6 指向 0.44.7。两版使用同一台 Apple 芯片 Mac、同一编译器 `moonc v1.0.0-rc1+3c0520448` 和相同文件。每项交替先后顺序测量 6 轮，保留每个新进程的耗时与峰值 RSS，分别取中位数。含程序启动与输出，未清空操作系统缓存。时间和内存只适用于该组本机合成负载。

| 文件数 × 单文件大小 | 操作 | 峰值 RSS（MiB） | RSS 变化 | 耗时（毫秒） |
| --- | --- | ---: | ---: | ---: |
| 100,000 × 22 B | 建立清单 | 176.41 → 89.39 | -49.3% | 7810.9 → 6718.6 |
| 100,000 × 22 B | 全量验证 | 138.54 → 96.19 | -30.6% | 7310.0 → 6886.1 |
| 100,000 × 22 B | 更新 10 项 | 131.08 → 82.52 | -37.0% | 311.6 → 293.7 |
| 100,000 × 22 B | 抽查 10 项 | 87.16 → 82.45 | -5.4% | 274.1 → 273.8 |
| 8,192 × 1,024 B | 建立清单 | 17.73 → 11.22 | -36.7% | 578.5 → 541.4 |
| 8,192 × 1,024 B | 全量验证 | 15.68 → 12.43 | -20.7% | 569.2 → 543.8 |
| 8,192 × 1,024 B | 更新 10 项 | 15.09 → 10.43 | -30.9% | 40.0 → 43.8 |
| 8,192 × 1,024 B | 抽查 10 项 | 10.61 → 9.96 | -6.1% | 38.7 → 37.0 |
| 2,048 × 32,768 B | 建立清单 | 6.95 → 6.17 | -11.3% | 599.0 → 463.7 |
| 2,048 × 32,768 B | 全量验证 | 6.59 → 6.49 | -1.5% | 616.4 → 469.8 |
| 2,048 × 32,768 B | 更新 10 项 | 6.44 → 5.86 | -9.0% | 17.7 → 16.5 |
| 2,048 × 32,768 B | 抽查 10 项 | 5.41 → 5.34 | -1.1% | 16.7 → 14.7 |
| 16 × 4,194,304 B | 建立清单 | 3.47 → 4.08 | +17.6% | 457.4 → 331.7 |
| 16 × 4,194,304 B | 全量验证 | 3.55 → 4.17 | +17.4% | 464.0 → 331.0 |
| 16 × 4,194,304 B | 更新 10 项 | 3.59 → 3.89 | +8.5% | 395.3 → 213.0 |
| 16 × 4,194,304 B | 抽查 10 项 | 3.55 → 3.85 | +8.6% | 397.0 → 213.9 |

小批量的大文件受固定缓冲区开销影响，内存会略增。不同形状的负载不能套用同一个加速比。[查看每轮原始读数、程序指纹和两版回执](benchmarks/native-delivery-0.44.7.json)。[真实文件上的漏报案例](DELIVERY-REPLAY.md)另行记录。

在 macOS 或 Linux 上，将两版解压后的可执行程序放在不同目录。在 0.44.7 源码根目录执行下列命令，按实际位置替换路径。程序在临时目录中生成数据，每轮校验两版输出，并用 Python 独立计算树根、回执、清单字节、读取量和复核范围。可先改为 `--files 1024 --rounds 2` 快速试跑。

```sh
python3 scripts/benchmark_native_delivery.py --before /path/0.44.6/moonfriction --after /path/0.44.7/moonfriction --files 100000 --size 22 --rounds 6
```

## 同一批输入的实测

macOS arm64、MoonBit v1.0.0-rc1+3c0520448、Node.js 24.24.0，各 5 次，每次新进程，交替执行顺序。数值为耗时及进程峰值 RSS 各自的中位数。计时包含进程启动、计算和结果输出，未清空系统文件缓存。只代表这一台机器的这一组输入。[每次测量与结果指纹](benchmarks/native-csv-0.44.6.json)

| 任务 | 原生毫秒 | Node 毫秒 | 原生 MiB | Node MiB |
| --- | ---: | ---: | ---: | ---: |
| 10 万行跨期比较 | 106.7 | 291.7 | 88.8 | 290.8 |
| 10 万行订单的字段影响 | 137.8 | 445.2 | 76.5 | 323.5 |
| 建立 2,048 个分片的清单 | 577.3 | 150.8 | 6.9 | 77.6 |
| 更新 4 个文件 | 12.6 | 51.3 | 6.4 | 67.3 |
| 全量复核 64 MiB | 595.0 | 137.0 | 6.6 | 75.2 |

同一份跨行 CSV 只改第一条记录的一项报价。字段任务对照 SQLite 的 8 张旧报价订单和 1 张待核发票。分片每份 32 KiB，更新读取 128 KiB。两个程序必须输出相同的 CSV 报告，并与 Python 独立计算的内容根和回执匹配。两套状态存储和文件检查流程不同。原生程序在这次完整扫描中明显慢于 Node。频繁全量读取时建议先比较两者的实际耗时。

## 从源码复验

编译需要可用的 MoonBit 原生工具链、C 编译器、Python 3.9+ 及依赖下载。Windows 使用 Visual Studio 的 x64 开发者终端。交叉验证另外需要 Node 24。以下命令在源码根目录运行，`--registry` 可选，用于从 Mooncakes 安装同版核心库再编译宿主。

```sh
moon update
moon build src/api --release --target js
python3 scripts/build_native.py work/native
python3 scripts/build_native.py work/installed --registry
python3 scripts/test_native.py --version 0.44.7 --archive work/native/*.zip
```

PowerShell 中将最后一个参数替换成具体压缩包路径。解压后，设置 `BIN` 指向可执行文件的绝对路径。下面的计时脚本适用于 macOS / Linux。两项真实数据复验需要联网获取固定版本，足球复验另需 DuckDB 1.3.2。

```sh
python3 scripts/benchmark_native.py --binary "$BIN" --rows 100000 --shards 2048 --rounds 5
python3 scripts/replay_lineage.py --native "$BIN" --download
python3 scripts/pair_audit.py --native "$BIN" --download --duckdb --output work/native-calendar.json
cmp work/native-calendar.json docs/benchmarks/event-calendar-2024-2026.json
```

[机场原表](benchmarks/native-airports-0.44.6.json)在 49,909 条当前关联中发现 3 个机场类型发生变化，沿引用追出 5 条跑道路径，与 SQLite 的物理行及值一致。[足球月末快照](EVENT-AUDIT.md)覆盖 33 个月，1,008,250 个状态与 DuckDB 一致。两者都是公开历史数据复验，不能据此推断数据维护者已采用本工具。
