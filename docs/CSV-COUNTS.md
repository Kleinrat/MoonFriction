# 哪些班次可能漏了一批停靠记录？

一份公交时刻表每行代表一次停靠。上周的 T1 有三条记录，本周样例删去了中间那条。两份文件里出现的车站都能在站点表找到，外键检查均通过。以班次编号 `trip_id` 分组比较，新命令会提醒 T1 从 3 条降至 2 条。排查时可以再按 `trip_id` 和 `stop_sequence` 查明细，找到少了哪一站。[按主键比较](CSV-VERSIONS.md)

## 用自己的文件检查

在试验台选择上期和本期 CSV，再选择或填写业务编号列。也可以先点「运行公交缺站样例」。网页支持每份最多 1 MiB 的文件，表格预览前 20 个提醒，「下载完整结果 JSON」保留所有变化。[打开浏览器试验台](https://kleinrat.github.io/MoonFriction/#counts)

在构建好的源码目录或解压后的公交复验包运行以下命令。默认对每个减少至少一条记录的编号给出提醒。

```sh
node scripts/cli.mjs csv counts examples/transit-replay/week-1/stop_times.txt examples/transit-replay/missing-stop/stop_times.txt --group trip_id
```

报告中 T1 的 `old_count` 为 3、`new_count` 为 2、`delta` 为 −1、`alert` 为 true。整组消失时 `kind` 为 `disappeared`。新出现、增长和低于提醒阈值的下降也列在 `changes` 中。未变的组只计入 `unchanged_groups`。例如想同时比较每家门店每个订单的行数，只关心少了至少 5 行且下降至少 20% 的组，可运行：

```sh
node scripts/cli.mjs csv counts old.csv new.csv --group store_id --group order_id --min-drop 5 --min-drop-percent 20
```

- 两条阈值同时生效，百分比以上期条数为分母，按整数交叉相乘比较，等于边界也提醒。3 条降到 2 条达到 33%，未达到 34%。默认最低减少 1 条、最低降幅 0%。
- 两期按同名表头各自定位列，允许调换列和行顺序。编号按原文匹配，前导零和空白有意义。复合编号各分量独立，报告中用数组表示。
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

其中 63,443 个编号条数持平，4,001 个编号新出现，58 个上期编号在本期消失。这 58 个编号都触发阈值，需结合调度业务判断原因。人为漏一站的 T1 样例与这两期公开档案分别提供了已知原因的回归用例和实际数据的交叉验证。[完整复验摘要](https://github.com/Kleinrat/MoonFriction/releases/download/v0.30.0/MoonFriction-0.30.0-csv-counts-evidence.json)

其他 MoonBit 项目可按行向 `GroupCountAccumulator` 传入记录，再调用 `compare_group_counts` 获取结构化结果。[独立调用程序](../examples/counts-consumer/main.mbt)
