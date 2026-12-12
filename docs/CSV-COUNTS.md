# 哪些班次可能漏了一批停靠记录？

一份公交时刻表每行代表一次停靠。上周的 T1 有三条记录，本周样例删去了中间那条。两份文件里出现的车站都能在站点表找到，外键检查均通过。以班次编号 `trip_id` 分组比较，新命令会提醒 T1 从 3 条降至 2 条。排查时可以再按 `trip_id` 和 `stop_sequence` 查明细，找到少了哪一站。[按主键比较](CSV-VERSIONS.md)

## 总数没变，怎么查出少了哪一组？

在[两期条数](https://kleinrat.github.io/MoonFriction/#counts)点「运行门店样例」。这两份演示文件各有 6 条，故意调换了表头顺序。按商品比较，`001` 两期都是 4 条。加上门店后，北店从 3 条变成 1 条，南店从 1 条变成 3 条。编号 `1` 和 `001` 分开计数。减少 2 条可能源于漏导或业务变化，需再检查原始流水。

在构建好的仓库或离线复验包中运行以下命令。第一条返回 0，第二条返回 1，第三条用 SQLite 独立核对每个组合的变化及 66%、67% 的提醒边界。

```sh
node scripts/cli.mjs csv counts examples/store-counts/before.csv examples/store-counts/after.csv --group 商品
node scripts/cli.mjs csv counts examples/store-counts/before.csv examples/store-counts/after.csv --group 商品 --group 门店
python3 scripts/test_csv_counts.py
```

想查看北店少的是哪两条流水、哪些订单需要复核，可直接用[跨版本异常诊断](CSV-DIAGNOSIS.md)。

## 用自己的文件检查

在试验台选择上期和本期 CSV，再选择或填写业务编号列。也可以先点「运行公交缺站样例」。网页支持每份最多 1 MiB 的文件，表格预览前 20 个提醒，「下载完整结果 JSON」保留所有变化。同一份文件按相同列组合检查时，调整提醒阈值会复用已经统计好的条数。换文件或改用其他列时会重新统计对应输入。[打开浏览器试验台](https://kleinrat.github.io/MoonFriction/#counts)

在构建好的源码目录或解压后的公交复验包运行以下命令。默认对每个减少至少一条记录的编号给出提醒。

```sh
node scripts/cli.mjs csv counts examples/transit-replay/week-1/stop_times.txt examples/transit-replay/missing-stop/stop_times.txt --group trip_id
```

报告中 T1 的 `old_count` 为 3、`new_count` 为 2、`delta` 为 −1、`alert` 为 true。整组消失时 `kind` 为 `disappeared`。新出现、增长和低于提醒阈值的下降也列在 `changes` 中。未变的组只计入 `unchanged_groups`。例如想同时比较每家门店每个订单的行数，只关心少了至少 5 行且下降至少 20% 的组，可运行：

```sh
node scripts/cli.mjs csv counts old.csv new.csv --group store_id --group order_id --min-drop 5 --min-drop-percent 20
```

- 两条阈值同时生效，百分比以上期条数为分母，按整数交叉相乘比较，等于边界也提醒。3 条降到 2 条达到 33%，未达到 34%。默认最低减少 1 条、最低降幅 0%。
- 两期按同名表头各自定位列，允许调换列和行顺序。编号按原文匹配，前导零和空白有意义。复合编号各分量独立，报告中用数组表示。列名以双连字符开头时，用等号指定原文，例如 `--group=--id`。
- 命令行按块读取 UTF-8 逗号 CSV，内存随不同编号数量、单条记录和报告大小增长。数据值中的引号、跨行文本均由 CSV 解析器处理。单期最多支持 2,147,483,647 条数据记录。缺列、空编号、读取或格式错误会报告检查未完成。
- 退出码 0 表示比较完成且无提醒，1 表示有待复核的编号，两者均在标准输出给出 JSON。退出码 2 表示无法完成，在标准错误给出原因。
- 数量下降也可能源于正常改班、撤班或编号调整。两期都缺少的组、同一组内等量替换的记录无法靠计数发现。同组内具体哪一行有变化，可继续用 `csv diff` 按业务主键核对。

## 复验公交数据

```sh
python3 scripts/test_csv_counts.py
python3 scripts/fetch_transit_replay.py --cache work/transit-replay
python3 scripts/test_csv_counts.py --archives work/transit-replay
```

第一条命令验证人工删站、整组消失、总数持平但一个班次减少、仅重排行列、百分比边界和无效输入。后两条用固定 SHA-256 的 MBTA 公开档案，独立用 Python 解析 CSV、用 SQLite 计数，再逐组对比编号、前后条数、变化分类和提醒。档案日期为 2025-01-10 和 2025-01-17，阈值为至少 2 条且至少 20%。[原始档案及校验和](benchmarks/transit-replay-manifest.json) · [复验程序](../scripts/test_csv_counts.py)

| 指标 | 上期 | 本期 |
|---|---:|---:|
| 停靠记录 | 1,646,031 | 1,676,839 |
| 班次编号 | 63,501 | 67,444 |

其中 63,443 个编号条数持平，4,001 个编号新出现，58 个上期编号在本期消失。这 58 个编号都触发阈值，需结合调度业务判断原因。人为漏一站的 T1 样例与这两期公开档案分别提供了已知原因的回归用例和实际数据的交叉验证。[完整复验摘要](https://github.com/Kleinrat/MoonFriction/releases/download/v0.30.2/MoonFriction-0.30.2-csv-counts-evidence.json)

其他 MoonBit 项目可按行向 `GroupCountAccumulator` 传入记录，再调用 `compare_group_counts` 获取结构化结果。[独立调用程序](../examples/counts-consumer/main.mbt)

## 带引号和跨行备注的实测（0.30.2）

复用 0.30.1 已测的两份合成文件，上期 140,000 条、本期 139,999 条。五列全部带引号，每条备注都含中文、一个换行和一对字面双引号，另一列含逗号。先后选班次编号和备注本身分组，可以分别测出跳过复杂文本和读取复杂文本的成本。

Apple M5（arm64），Node.js 24.22.3。每个版本先预热一次，两版交替启动独立进程。下表是整条命令的中位耗时，含启动、文件读取、解析、分组、比较和输出。引号数据测九对，普通公交表测五对。每次都核对完整 JSON 及退出码。

| 数据与分组方式 | 0.30.1 | 0.30.2 | 耗时变化 |
|---|---:|---:|---:|
| 带引号的班次编号 | 245.73 ms | 118.74 ms | -51.68% |
| 含转义双引号及换行的备注 | 227.42 ms | 146.31 ms | -35.67% |
| 普通公交表的班次编号（332 万条） | 621.39 ms | 635.99 ms | +2.35% |

Python 单独解析两期引号数据，SQLite 逐组统计。按班次分组时，两期各有 17,500 组，只有 `T17499` 从 8 条变成 7 条。阈值设为减少至少 2 条且降幅达到 20%，提醒数为 0。按备注分组时，将阈值设为减少至少 1 条，31 种备注中只有第一行是 `换乘 "3"`、第二行是 `继续前行` 的那一组从 4,517 条降到 4,516 条，触发 1 个提醒。

0.30.2 对读取块内的完整记录识别每列边界、成对双引号和字段内部换行，仅复制分组用到的值。选中备注时会还原其中的字面引号、保留换行。跨读取块的记录继续交给原有流式解析器，错误报告仍给出物理行号。单条超长记录可能占用与该记录长度相关的内存。这些计时适用于 `csv counts`。

在 **v0.30.2 源码目录**运行以下命令。合成文件由标准库确定性生成，运行时自动核对两版完整输出并用 SQLite 复验结果。两份文件的 SHA-256 和逐轮时间见原始记录。

```sh
git clone --depth 1 --branch v0.30.1 https://github.com/Kleinrat/MoonFriction.git ../MoonFriction-0.30.1
(cd ../MoonFriction-0.30.1 && moon update && sh scripts/build.sh)
moon update && sh scripts/build.sh
python3 scripts/benchmark_csv_counts.py --quoted-control --baseline ../MoonFriction-0.30.1/scripts/cli.mjs --pairs 9 --profile
python3 scripts/benchmark_csv_counts.py --quoted-control --baseline ../MoonFriction-0.30.1/scripts/cli.mjs --group notes --min-drop 1 --min-drop-percent 0 --pairs 9
```

[班次编号逐轮记录](benchmarks/csv-counts-quoted-0.30.2.json) · [按备注分组逐轮记录](benchmarks/csv-counts-notes-0.30.2.json) · [普通公交表对照](benchmarks/csv-counts-plain-0.30.2.json) · [Linux 独立计时](https://github.com/Kleinrat/MoonFriction/releases/download/v0.30.2/MoonFriction-0.30.2-csv-counts-performance-linux.json)

## 比较 0.30.0 和 0.30.1 的耗时

对同一份 CSV，计数只需要业务编号和每行的列数。0.30.1 会扫描普通行所有分隔符与引号，只给选中列创建字符串；有引号、跨块未读完或宽度异常的记录交给通用解析器处理。相邻行的相同编号可以复用。新编号按实际内容复制，以免长期持有整块输入及其中的长备注。

在 Apple M5（arm64）、Node.js 24.22.3 上，按班次比较两期 MBTA 的 3,322,870 条记录。以下是五对独立进程的中位数，文件已预热。

| 完整命令行检查 | 0.30.0 | 0.30.1 |
|---|---:|---:|
| 耗时 | 2.252 秒 | 0.739 秒 |
| 最快至最慢 | 2.215–2.276 秒 | 0.718–0.757 秒 |
| 进程峰值常驻内存 | 225.03 MiB | 215.59 MiB |

这组数据的耗时减少 **67.18%**。两个版本的完整 JSON 和退出码一致，共有 4,059 个变化编号，58 个达到提醒阈值。分段测量另起进程，解析与计数从 2.006 秒降至 0.529 秒。[逐轮原始记录](benchmarks/csv-counts-0.30.1.json) · [Linux 独立复测](https://github.com/Kleinrat/MoonFriction/releases/download/v0.30.1/MoonFriction-0.30.1-csv-counts-performance-linux.json)

数据形态会影响收益。将耗时测试切换到 `--quoted-control`，可复验一对全字段带引号、含中文与跨行备注的合成表。上期 140,000 条，本期 139,999 条，两版都走通用解析逻辑。这台机器测得中位数约 0.288 秒和 0.293 秒，差值小于本机计时器的 20 毫秒轮询间隔。

宽行内存回归使用 1,250 个唯一短编号，将每行由 80 字节扩到 60,000 字节。早期优化会让这些编号一直引用整个输入块，在 V8 垃圾回收后仍多保留约 75 MB。复制选中编号并复用相邻重复值后，同一测试只多保留约 32 KB。这里测量的是回收后仍在使用的 JavaScript 堆，与上表的整进程峰值口径不同。构建完成后可用 `node scripts/test_group_counts_retention.mjs` 单独复验。

在 v0.30.1 的仓库根目录运行以下命令，用同一 MoonBit 工具链构建这两个历史版本。先下载固定校验和的公开样本，再进行交替计时。每个版本各预热一次，每轮启动独立的 Node.js 进程。计时包括启动、读取、解析、计数、比较和输出完整 JSON；下载和解压在计时之外。

```sh
git clone --depth 1 --branch v0.30.0 https://github.com/Kleinrat/MoonFriction.git ../MoonFriction-0.30.0
(cd ../MoonFriction-0.30.0 && moon update && sh scripts/build.sh)
moon update && sh scripts/build.sh
python3 scripts/fetch_transit_replay.py --cache work/transit-replay
python3 scripts/benchmark_csv_counts.py --archives work/transit-replay --baseline ../MoonFriction-0.30.0/scripts/cli.mjs --pairs 5 --profile
```

用自己的文件可将 `--archives work/transit-replay` 换成 `--files 上期.csv 本期.csv --group 业务编号`。每次计时都会核对完整 JSON 及退出码。报告保留编译产物和输入文件的校验和、每轮耗时、进程峰值常驻内存及中位数；`--profile` 另做一次分段测量。
