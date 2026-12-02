# 两期 CSV 的变更与跨表影响

商品目录每周更新，订单继续使用商品编号。仓库里的[四张小表](../examples/csv-versions)可以分别回答两个问题：目录里改了什么，以及哪些旧订单因这次下架而找不到商品。先在仓库根目录运行 `moon update` 和 `sh scripts/build.sh`。Windows 便携版可使用同名示例，用 `.\moonfriction.cmd` 代替 `node scripts/cli.mjs`。

## 比较目录

```sh
node scripts/cli.mjs csv diff examples/csv-versions/old-products.csv examples/csv-versions/new-products.csv --key sku
```

旧目录中的 `001` 消失了，`1` 还在。商品 `1` 的名称原为 `Pen`，新名称分两行写成 `Blue` 和 `pen`。输出中的 `changed[].fields` 给出列名、原值和新值，`old_lines` 为 `[3,3]`，`new_lines` 为 `[2,3]`。行号包含表头，范围两端都计入。`added`、`removed` 保留对应记录的各字段。

每列键各写一次 `--key`。键分量按输入文本精确比较，保留前导零、大小写和空白。字段依列名对齐；调整行序或列序不产生数据变更。增删的列分别列在 `columns_added` 和 `columns_removed`；共有行的字段变化针对两期共有列统计。任一键分量为空或任一侧重号，该键进入 `conflicts`，保留两侧所有位置，由数据维护者决定怎样配对。

## 查哪些订单受影响

```sh
node scripts/cli.mjs csv impact examples/csv-versions/old-products.csv examples/csv-versions/new-products.csv examples/csv-versions/old-orders.csv examples/csv-versions/new-orders.csv --parent-key sku --child-key order_id --ref product
```

四份文件的顺序依次是旧目录、新目录、旧订单、新订单。`--parent-key` 用于识别商品，`--child-key` 用于在两期中跟踪同一订单，`--ref` 指定订单用来查找商品的列。复合键需按对应顺序重复选项。历史和当前数据分别检查一次引用关系。

| 订单 | 输出原因 | 核对方法 |
| --- | --- | --- |
| A | `target_removed` | 两期都是这笔订单，商品编号一直是 `001`。旧目录能唯一找到它，新目录已删除它。 |
| B | `reference_changed` | 订单把原来的 `002` 改填为 `009`，新目录没有 `009`。 |
| D | `source_added` | 新增订单填入了已经找不到的 `001`。 |

记录同时给出新旧引用、匹配状态与订单行号。原有缺失、重号引起的歧义、缺失引用分量、恢复匹配和问题订单被移除均可单独辨认。父表和子表主键冲突分列为 `parent_conflicts`、`child_conflicts`。目标有重号时，从父表冲突清单按键读取全部位置。每次命令分析一组引用关系；各期子表需要有能跟踪同一业务记录的键。

## 在 CI 和程序中使用

命令读取 UTF-8、逗号分隔的 CSV，每个文件最大 16 MiB。数据和完整结果在内存中处理。退出码 0 表示比较完成，普通增删改也返回 0。退出码 1 表示需要处理键冲突，或当前存在缺失、歧义引用；这种情况的完整报告写入标准输出。可选外键为空会单列说明。退出码 2 表示文件或列配置错误，标准错误输出包含原因。

MoonBit 调用方导入 `Kleinrat/frictionless/src/core`，使用 `LookupTable::from_csv`、`compare_csv_versions` 和 `compare_reference_impact`。结果包含结构化变动、行号和 `is_clean()`。可直接运行[库使用示例](../examples/version-consumer)。

```sh
python3 scripts/test_csv_versions.py
moon run examples/version-consumer --target js
```

独立测试以 SQLite 连接验证订单归因，同时检查纯重排、跨行字段和重复键。公开数据对照取 MBTA 在 2025 年 1 月 10 日、17 日有效的原档，校验归档 SHA-256 后按 `stop_id` 比较。两期各有 10,211 个站点，3 个站点的 `zone_id` 和 `stop_url` 有变化。CI 再用固定的 `csv-diff 1.2` 比对全部变化的编号、字段及前后值。[归档清单](benchmarks/transit-replay-manifest.json) · [下载本版复验结果](https://github.com/Kleinrat/MoonFriction/releases/download/v0.29.0/MoonFriction-0.29.0-csv-versions-evidence.json)
