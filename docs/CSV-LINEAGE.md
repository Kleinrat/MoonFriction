# 两期 CSV 的字段血缘与副本异常

目录调价后，哪些订单仍沿用旧报价？哪些发票和复核记录值得追查？`csv lineage` 先按稳定键对齐两期记录，再沿显式字段映射查找下游单元格。每条路径都能回到原 CSV 的物理行。它适合核对数据同步约定和确定复查范围。

## 用报价示例复验

在仓库根目录构建并运行[四张虚构业务表](../examples/csv-lineage/plan.json)。示例故意保留三个报价差异，命令写出完整 JSON 后返回 **1**。

```sh
moon build --target js --release
node scripts/cli.mjs csv lineage examples/csv-lineage/plan.json
```

在这个例子中，`orders.quote` 是随目录同步的当前报价。历史成交价通常需要保留当时的值，不能套用这一约定。北区商品 `001` 从 `10.00` 调到 `12.00`。查 `report.mappings[0].mismatches` 可以逐笔核对。

| 订单 | 前后报价 | 结果 | 核对依据 |
| --- | --- | --- | --- |
| A | 10.00 → 10.00 | `introduced` | 两期指向同一商品。旧报价等于旧目录价，本期首次不一致。 |
| B | 10.00 → 12.00 | 无差异 | 报价已同步。它仍在价格的依赖路径上。 |
| C | 8.00 → 8.00 | `preexisting` | 两期均指向同一商品，旧报价已与旧目录价不一致。 |
| D | 10.00 → 10.00 | `unpaired` | 从南区改引北区。当前副本不一致，缺少同一对记录连续匹配的依据。 |

只看 A 的路径，先找到目录价格变化，再核对订单，最后决定是否复查发票和复核单。

| 单元格 | 旧文件行 → 新文件行 | 从目录价格出发的结论 |
| --- | --- | --- |
| `catalog[north,001].price` | 2–3 → 4–5 | 起点，目录中的跨行商品说明占了两行 |
| `orders[A].quote` | 2 → 3 | 1 跳，`direct_mismatch`，确认本期新增复制差异 |
| `invoices[I1].total` | 2 → 2 | 2 跳，`potential_downstream`，总额需结合数量及计价规则复核 |
| `reviews[R1].amount` | 2 → 2 | 3 跳，`potential_downstream`，金额仍与发票一致 |

例中发票与复核单互相引用，路径到达 R1 后不会重复报告 I1。相同订单的品牌和发票标签使用另一条映射，价格变化不会越过字段边界传播到标签。

## 声明关系和字段映射

最小的两表计划如下，可在示例目录另存为 JSON 运行。

```json
{
  "tables": [
    {"name":"catalog","before":"old-catalog.csv","after":"new-catalog.csv","keys":["region","sku"]},
    {"name":"orders","before":"old-orders.csv","after":"new-orders.csv","keys":["id"]}
  ],
  "relationships": [
    {"parent":"catalog","child":"orders","references":["region","sku"]}
  ],
  "mappings": [
    {"relationship_index":0,"source":"price","target":"quote","mode":"copy"}
  ]
}
```

- `tables` 和 `relationships` 与 [csv trace](CSV-TRACE.md) 相同。每张表必须有稳定、唯一、非空的键。子表的 `references` 按顺序对应父表 `keys`。复合键逐个分量精确匹配，`001` 和 `1` 不同。
- `relationship_index` 是 `relationships` 从 0 开始的序号。`source` 是父表字段，`target` 是子表字段。两侧各自的字段在对应表的两期都必须存在，允许重排列和记录。相同关系的同一对字段只能声明一次。只有映射涉及的字段参与值变化检查。
- `copy` 要求当前两端文本完全相等，适合逐字复制的字段。空字符串也是字段值，空格、大小写、换行及前导零均保留。`10` 与 `10.00` 会报差异。
- `dependency` 只表示下游使用上游字段。计算、汇总、单位转换等应使用此模式。程序不执行公式，也不会把两个值不相等当作错误。未声明字段映射的关系仍检查引用完整性，不传播字段影响。

## 从报告定位原始记录

1. 先看 `report.tables[].conflicts` 和 `report.relationships[].findings`。任一期主键为空或重复，该身份都不参与配对或传播。复合引用任一分量为空按无引用处理。缺失、歧义和已删除的父记录不产生当前字段边。要追踪删除导致的断链，请使用 [csv trace](CSV-TRACE.md)。
2. 在 `report.mappings[i]` 中，`current_links` 统计当前可用的唯一匹配，`stable_links` 进一步要求父子记录在两期均唯一存在且引用分量完全相同。`mismatches` 列出全部当前 `copy` 差异。新记录、换号、旧父键不存在等无法连续配对的情形归入 `unpaired`。
3. 用差异的 `source`、`target` 到 `report.cells` 中按零基下标取值。每项给出 `field`、`before`、`after` 及 `record`。例如第一个差异的 `source` 指向价格 `10.00 → 12.00`，`target` 指向报价 `10.00 → 10.00`。从 `record.table`、`key`、`before_file`、`after_file` 和 `old_lines`、`new_lines` 可回查两期原文。行号从 1 开始，含表头和范围两端。新增行省略旧值及旧行号，空字符串保留。单元格索引仅在本次报告内有效。
4. `report.roots` 包含每个同键变动的映射单元格，以及每个当前复制差异的目标单元格。两者重合时只建一个起点。`cell` 指向证据，`changed` 指示有可比较的前后值且值不同，`mismatch_mappings` 列出指向该单元格的失败映射序号。即使源值未变、仅副本被改错，也能从副本继续追踪。
5. 每个起点的 `affected` 以表、键、字段去重，`target` 指向目标证据，`hops` 是最短跳数。`path` 每一步的 `cell` 都可回查证据，除起点外还给出 `mapping_index` 及 `stable_reference`。后者为假表示只依照当前匹配传播。多条等长路径只展示一条，首跳优先保留已确认的新增复制差异。

**区分已证实的差异和复查范围。** `direct_mismatch` 同时要求起点值变化、仅一跳、稳定引用、`copy`、旧值相等且当前不等。若仅目标端改错，`mismatches` 仍记为 `introduced`，不会宣称源端发生变化。其余可达目标均归入 `potential_downstream`，包括已同步副本、旧差异、换号、一般依赖和所有多跳路径。即使存在直接差异，也无法仅凭两期快照判断哪一方写错、业务计算是否失败或真实因果关系。

`direct_affected_rows` 与 `potential_affected_rows` 分别统计各表在全部起点下去重的目标行。不同字段或不同起点可让同一行进入两类，不能相加作为总行数。若身份本身被业务系统重复使用，仅靠同键配对也无法辨别，需要额外的稳定标识。

## 退出码与资源限制

| 退出码 | 判断 |
| --- | --- |
| 0 | 完成，允许普通值变化和潜在影响。 |
| 1 | 完成，存在当前复制差异、身份冲突或当前缺失及歧义引用。完整报告写到标准输出。 |
| 2 | 配置或文件错误，或超过工作预算。标准错误给出原因，不返回截断的成功报告。 |

默认使用内存模式。加 `--external` 会使用 Node.js 24 的 SQLite，按块解析原文件，在磁盘存储投影和图。两种模式的退出码相同。[查看千万行实测、原始机场文件与独立核对](LINEAGE-SCALE.md)。

```sh
node scripts/cli.mjs csv lineage examples/csv-lineage/plan.json --external --memory-mib 4 --events trace.jsonl
```

磁盘模式的 `roots_count`、`affected_count`、`direct_count`、`potential_count` 是完整计数。影响数量按起点与目标单元格对统计，表内行数另按目标去重。每条映射有 `mismatch_count` 和按类别计数的 `mismatch_counts`。每个集合默认展示 50 项，可用 `--max-examples 0` 到 `5000` 调整。样例共享 4 MiB 内容预算，每一冲突的每期取前 20 个行号范围，终端路径最多 128 跳。`examples_truncated` 为真时仍然计算全量统计，未展示的记录需查事件文件。样例顺序、单元格索引及等长见证的选择可能与内存模式不同。

`--events` 仅在磁盘模式可用。指定不存在的文件名，目标目录要能创建硬链接。每一行是一个 JSON 对象。首行含格式 `moonfriction.lineage.v1`、计划和文件摘要，随后为每个冲突出现位置、引用发现、复制差异、起点和受影响单元格分别输出 `conflict`、`reference`、`mismatch`、`root`、`affected`。冲突的 side 0 表示旧表，1 表示新表。按 (root, id) 查找受影响记录，反向跟随 previous，直到 previous 与起点 id 一致。前驱可能在后面出现。id 仅在本次文件内有效。末尾 `end.records` 不含末行自身。生成失败不覆盖已有文件。事件包含原始值，请妥善保管。

`--temp-dir` 控制工作目录，`--memory-mib` 取 1 至 256，默认 4，控制 SQLite 缓存与扫描缓冲，进程还需运行时、查询和样例内存。每条记录最多为该参数乘 65,536 个字符，键和引用编码合计不超过该参数指定的 MiB。每表映射字段和指入关系数之和最多 1,996，原始列最多 4,096。最多存储 2,500 万个可达对和 10 万跳，超限报错。高扇出和大量起点重叠会占用更多临时空间。文件数量和大小还受文件系统与 SQLite 限制。

两种模式的命令按计划所在目录解析相对路径，拒绝绝对路径、远程 URL、父目录跳转、隐藏子目录和越界符号链接。输入为 UTF-8 逗号分隔 CSV，支持 BOM、双引号转义、跨行字段与 CRLF。计划最多 1 MiB。以下预算适用于默认内存模式，每份 CSV 最多 16 MiB，读取合计最多 64 MiB。同一路径用于两期时读取两次。

最多 256 张表、1024 条关系和 1 至 1024 条映射。为防止小文件因空字段、复合键或重复证据占用过多内存，命令和库分别检查以下预算。

| 范围 | 计入预算的内容 | 上限 |
|---|---|---:|
| CLI 输入 | 单条 CSV 记录的列数 | 4,096 |
| CLI 输入 | 各 CSV 中键、引用和映射字段去重后的单元格合计，含表头和空字段 | 4,194,304 |
| 行图 | 两期总行数，加上每条关系子表的两期行数 | 1,000,000 |
| 行图 | 对每条关系，子表两期行数乘以子表键列数与引用列数之和，再对所有关系求和 | 8,388,608 |
| 字段图 | 每张表当前行数乘以该表不同映射字段数的合计，加各映射当前匹配数 | 1,000,000 |
| 遍历 | 逐起点遍历访问的边数 | 2,000,000 |
| 报告 | 复制差异条数、起点加全部见证路径中的单元格出现次数 | 各 100,000 |

身份冲突、关系检查结果（`findings`）和单元格证据共用 67,108,864 个预算单位。同一个长键在多条关系里重复出现时，每次都计入。每个键分量、引用分量和单元格证据中的文本（表名、文件名、字段名及前后值）按 UTF-16 代码单元数加 8 计入预算。每条身份冲突另计 128，每个冲突行范围计 8。每条关系检查结果或单元格证据另计 192。预算用于限制报告展开，进程内存和 JSON 字节数仍受转义、索引和排版影响。报告保留原值，分享前应检查敏感数据。

## MoonBit 调用及独立核对

导入 `Kleinrat/frictionless/src/core`，用 `LookupTable::from_csv` 构建快照，将 `Array[TraceTableInput]`、`Array[TraceRelationship]`、`Array[LineageMapping]` 传给 `trace_csv_lineage`。返回 `Result[CsvLineageReport, String]`。`Ok(report)` 表示比较完成，再用 `report.is_clean()` 判断是否有需处理的问题。可运行[最小调用示例](../examples/lineage-consumer/main.mbt)。

```sh
moon run examples/lineage-consumer --target native
moon test --target js src/core/csv_lineage_wbtest.mbt
python3 scripts/test_csv_lineage.py
```

独立脚本需先构建 JS。它用 Python 标准库读取 CSV、定位物理行、按元组键连接，再用 SQLite 递归查询核对最短距离。覆盖 1,024 组值和引用组合、冲突与换号、空值、带引号的 CRLF 跨行字段、循环与菱形路径、100 跳链路、空字段密集输入、跨关系复用长键和复合引用超限拒绝。示例和组合测试均为合成数据。

命令行读取本功能的 JSON 配置时拒绝重复属性名、未配对的 Unicode 代理码和超过 64 层的嵌套。转义后相同的属性名也视为重复。
