# 两期大文件逐条对账

适用于有稳定记录编号、无法把两期数据一次读进内存的场景。CSV 行顺序和列顺序可以改变。只比较键和分组，其他字段的内容变化由 `csv diff` 处理。网页不处理这类大文件。

## 一次交付的完整复验

下载 [0.33.0 离线包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.33.0/MoonFriction-0.33.0-transit-replay.zip)，解压后使用 Node.js 24 和 Python 3.9+。从源码运行时先执行 `moon update` 和 `sh scripts/build.sh`。

```sh
python3 scripts/replay_delivery.py
```

这个受控例子使用五张表。上期北区商品 `001` 在物理第 2–3 行，本期消失。此时只能确认文件差异。生产端另外生成当批清单，接收端用独立保存的摘要核对，发现这件商品仍在应交付清单中。沿依赖关系追踪，订单 A 的引用直接断开，发运 S1、事件 E1/E3、审计 T1 需要进一步核对。用正确文件替换临时目录中的收件，再检查三次，结果都通过。脚本不改动原始样例。

## 只比较两期大表

```sh
node scripts/cli.mjs csv diagnose examples/store-counts/before.csv examples/store-counts/after.csv --key 流水号 --group 商品 --external --memory-mib 4 --cache-dir work/diagnosis-cache > changes.jsonl
```

这个例子预期返回 1。按商品统计有 0 个减少提醒，但旧编号 B02、B03 消失，新编号 S03、S04 补足了数量。使用 `--group 商品 --group 门店` 能进一步看到北店减少两条。重复 `--key` 或 `--group` 可声明有序复合键。文本精确匹配，保留前导零和空白。拒绝缺列、空分组、非法 UTF-8、错误引号或列数。空键与任一期重号按冲突计数，不猜测一一对应关系。

每个输出行都是一个 JSON 对象。`missing`、`added`、`moved` 附带相应物理行范围，表头计入行号。`conflict` 包含冲突键、原因及两期行数，不无限展开重复行。`balance` 含逐组收支和告警。`summary` 必须出现在末尾且 `complete=true` 才能使用报告。退出 0 表示无须核对，1 表示有缺失、冲突或达到阈值的数量减少。输入、磁盘、缓存校验或写入失败退出 2，应丢弃可能已写出的部分报告。`--min-drop` 和 `--min-drop-percent` 只控制数量提醒。

## 算法与边界

1. MoonBit 按块解析 UTF-8 CSV，投影出键、分组和原始行号。各分量以 JSON 数组编码，字段里的换行、制表符和分隔符不会拼成另一个键。按内存预算形成有序磁盘段，最多八路归并。
2. MoonBit 的 `CsvMergeCursor` 在两条有序输入上只保留当前键的两条候选和计数。任何一侧重号，整个键进入冲突。一个热门键重复数万次也无需保存其所有行。
3. 第二轮按分组归并部分计数和待解释的缺失记录。先完成分组收支，再判断整组消失、组内减少或被其他变化抵消。分组基数增长时，未完成的汇总也可写入临时文件。
4. 可选 `--cache-dir` 存储每份完整快照的磁盘索引。键包括文件 SHA-256、所选列顺序和索引格式版本。下次重读源文件核对摘要，归并结束核对索引摘要。上期新表可直接作为下期旧表。失败后重新执行同一命令即可复用已完成的快照，尚未完成的文件和输出需要重跑。缓存损坏时使用另一个空目录重建。缓存含真实键和分组，须使用可信的私有目录，手动管理保留期限。
5. `--memory-mib` 为排序缓冲预算（1–256，默认 4 MiB）。进程还需要运行时、归并读缓冲和分组汇总空间。单条原始记录最多为预算字节数除以 16 个字符，投影或分组记录也必须能装入单个缓冲。单快照计数和行号使用 32 位整数。`--temp-dir` 可指定已有可写目录。纯磁盘模式支持两张主表。多表追踪和交付清单各有独立内存限制，见[多表追踪](CSV-TRACE.md)与[交付清单](CSV-MANIFEST.md)。

## 复验数据

```sh
python3 scripts/test_diagnose_external.py
python3 scripts/benchmark_diagnose_external.py --sizes 1000000 5000000 10000000 --cache
```

在 macOS arm64、Node.js 24.22.3、4 MiB 排序缓冲、256 MiB V8 老生代上限下实测。两期使用相反行序、复合键与复合分组。每组人为设置 3 个消失、3 个新增和 1 个移组，Python CSV 和磁盘 SQLite 独立核对事件、行号和每组收支。每档各测一次，未清空操作系统缓存。运行时间不含数据生成与 SQLite 验证。复用列表示两份输入均未变化。临时占用不含持久索引、输入、输出和 SQLite 参考库，运行全套实验建议留出至少 6 GiB 可用空间。[逐轮原始数据](benchmarks/diagnosis-0.32.0.jsonl)

| 每期行数 | 首次耗时 | 双索引复用 | 首次峰值 RSS | 首次临时占用峰值 |
|---:|---:|---:|---:|---:|
| 100 万 | 9.481 s | 0.977 s | 251.8 MiB | 176.7 MiB |
| 500 万 | 52.348 s | 5.628 s | 293.5 MiB | 909.2 MiB |
| 1,000 万 | 109.329 s | 14.866 s | 281.5 MiB | 1,824.6 MiB |

### 真实数据中站点总量未减少，哪些停靠组合消失了？

```sh
python3 scripts/fetch_transit_replay.py --cache work/transit-replay
python3 scripts/test_diagnosis_transit.py --archives work/transit-replay
```

[固定来源和 SHA-256](benchmarks/transit-replay-manifest.json)的 MBTA 2025-01-10 与 2025-01-17 两期 `stop_times.txt` 合计 3,322,870 行。以 `trip_id + stop_sequence` 为键、`stop_id` 分组，0 个站点数量减少。逐条比较有 429 个旧组合消失、31,237 个新组合出现。例如旧表物理第 1,612,844 行的组合在新表找不到。SQLite 对所有变化和行号的独立核对通过。[实测摘要](benchmarks/diagnosis-mbta-0.32.0.json)

这些变化可以来自正常的班次调整或重编号。仅凭两个时刻表无法证明漏导。旧版按班次分组统计的 58 个提醒使用不同分组和阈值，两项数字不可直接比较。
