# CSV 多表依赖影响追踪

`csv impact` 比较一对关联表；`csv trace` 在同一个声明式计划中比较多张表的前后快照，追踪删除导致的直接断链，以及在新快照中仍可沿关系到达的潜在下游记录。

## 从示例开始

```sh
moon build --target js --release
node scripts/cli.mjs csv trace examples/csv-trace/plan.json
python3 scripts/test_csv_trace.py
```

示例使用虚构产品、订单、发运、事件及审计记录。删除北区商品 `north,001` 后，订单 A 原有的商品引用断开；发运 S1、事件 E1/E3、审计 T1 属于潜在下游记录。订单 C 已改为引用南区商品，不受这次删除的直接影响。声明中既有循环又有菱形关系，仍只会报告每个删除根节点下的唯一受影响记录。

## 配置

在一个 JSON 文件中声明：

```json
{
  "tables": [
    {"name":"products","before":"old/products.csv","after":"new/products.csv","keys":["region","sku"]},
    {"name":"orders","before":"old/orders.csv","after":"new/orders.csv","keys":["order_id"]}
  ],
  "relationships": [
    {"parent":"products","child":"orders","references":["ship_region","product_sku"]}
  ]
}
```

- 每张表声明唯一名称、前后两个本地 CSV 路径及稳定唯一键；单列或复合键均可。`references` 按顺序对应父表 `keys`，列数必须一致且不能重复。
- 关系方向为被引用父表 → 引用子表。允许多条不同关系、自引用、循环和菱形路径。也允许空的关系数组（只比较键存在性与冲突）。
- 配置仅接受示例中的字段。相对路径基于 JSON 文件所在目录；允许 `./before//products.csv` 等包内路径。拒绝绝对路径、远程 URL、`..`、隐藏子目录和逃逸目录的符号链接。JSON 文件最多 1 MiB，单个 CSV 最多 16 MiB，所有输入 CSV 合计最多 64 MiB。
- 解析标准逗号分隔、双引号转义的 UTF-8 CSV，支持 BOM、引号内换行与 CRLF。两个版本中声明的键列、引用列都必须存在。比较保留字符原值，不修剪、不转换类型、不忽略前导零或大小写。

## 如何阅读结果

JSON 的 `report` 包含三个主要部分：

- `tables`：每张表的行数、唯一键新增、删除、保留数量及空键、重复键冲突。保留仅表示唯一键在两版本均出现，不表示其他字段未修改。冲突行不计入新增/删除/保留；冲突中列出实际物理行范围。
- `relationships`：每条声明关系中的前后引用状态和原因（如 `target_removed`、`already_missing`、`reference_changed`、`source_added`、`ambiguous_target`、`restored` 等）。`current_matched_links` 是纳入图的当前唯一匹配链接数；`excluded_conflicted_links` 是因子记录身份冲突或目标键冲突而未纳入图的当前记录数，无论其引用是否为空或有效（对子记录冲突不进行配对）。父子文件路径可由 `tables` 查找。
- `roots`：每个旧版本中唯一、当前已不存在的键（即使其没有任何已验证受影响记录）。每个根下列出 `affected`，其中 `direct_broken` 只表示同一稳定子键在两版本仍存在、仍持有相同引用，而旧父键曾唯一存在且新父键不存在。其他原因导致的缺失不冒充该删除的后果。
- `potential_downstream` 表示从直接断链记录出发，通过新快照中的唯一匹配引用可以到达的其他记录。它们的引用本身未必失效；这是需要人工检查的依赖范围，不是已验证的业务故障或级联删除。新增的下游记录如果当前唯一匹配，也可能被纳入。
- `path` 是从删除根到目标的一个最短见证路径，首项是根，其余项的 `relationship_index` 为配置中关系数组的零基编号；每个记录包含表名、复合键分量，以及前后文件路径与物理行范围（不存在的版本省略行范围）。路径不枚举所有可能的替代路线。一个根内同一目标去重；不同根可能到达同一目标。`direct_affected_rows`、`potential_affected_rows` 统计每类在表内去重的目标数；两类可能因不同根而重叠，不应直接相加当作总数。

关系图仅采用身份无冲突且在新版本唯一匹配的边；若某个身份在任一版本的键为空或重复，则记录冲突并不沿其传播。空引用（复合键中任一分量为空）按无引用处理，不属于已确认的断链。任何冲突都会导致不干净结果，不能把无路径误读成没有风险。

退出码：`0` 已完成，未发现缺失/歧义引用或身份冲突（允许删除未被引用的记录）；`1` 已完成，存在当前缺失、歧义引用或身份冲突；`2` 输入错误、配置无效、文件不可读或 CSV 不合法，结果不完整。

## 范围与限制

不自动猜测键或关系，不验证底层业务逻辑、不模拟级联删除、不提供 SQL 外键约束的完整语义；根只包括唯一键删除，不把普通字段改变推断为故障。采用内存索引与逐根广度优先遍历：循环不会无限传播，但根数、可达目标数和路径长度较多时，完整 JSON 报告可能较大。为防止输入/路径报告过大，限定最多 256 张表、1024 条关系、100 万累计行访问预算（快照行数加上逐关系子表前后行数）、200 万图边访问、10 万路径记录计数（含根，以及每个见证路径中重复出现的中间记录）。达到上限时返回退出码 2 而非截断报告。结果仅适用于声明的表、关系和两份快照。

独立 Python 测试使用标准 CSV 读取器获取物理行位置，并按元组键连接前后快照与构建广度优先的可达集合；覆盖三跳路径、复合键、循环、菱形、重定向、重复/空键、缺失/歧义引用、真正的物理行范围，以及路径逃逸和输入错误。

## 外存模式（大文件与高扇出）

使用 Node.js 24（含内置 `node:sqlite` 模块）调用：

```sh
node scripts/cli.mjs csv trace examples/csv-trace/plan.json --external --memory-mib 16
node scripts/cli.mjs csv trace PLAN.json --external --memory-mib 32 --temp-dir /path/to/scratch
python3 scripts/test_trace_external.py
```

外存模式继续使用同一份计划、路径检查、MoonBit CSV 流式解析及身份、引用归因规则。MoonBit 先为所有可能的身份和引用状态组合计算分类，SQLite 按索引查表，无需给每一行调用一次 JavaScript 函数。广度优先遍历交替使用两张磁盘表保存相邻两层的记录，已访问表以（删除根、目标）为唯一键，循环和菱形不会重复计数。每个根的第一层必须是已验证的删除断链，后续只走无冲突的当前唯一引用。

- 取消内存模式的单个 CSV 16 MiB、总 CSV 64 MiB、100 万累计行访问、200 万图边访问和 10 万路径记录限制；配置文件仍限 1 MiB、256 张表和 1024 条关系。物理行号最大为 2,147,483,647。限制超出时命令报错退出，不会跳行。
- `--memory-mib` 可设为 1–256，默认 4。它用于设置外存数据库页缓存和 CSV 记录缓冲预算；不是 Node.js 或 SQLite 进程的硬 RSS 上限。工作数据库、索引、图、访问去重及临时排序均可能使用额外磁盘空间。`--temp-dir` 必须是存在的目录；每次运行创建独立的 `mf-trace-*` 工作目录，正常完成或抛出错误后自动清理。进程被强行终止、操作系统崩溃等情况下可能遗留该工作目录。
- 设 `M` 为 `--memory-mib` 的数值。单条 CSV 记录（含表头）的长度上限是 `65536 × max(1, floor(M/4))` 个 Unicode 码点，包括 CSV 引号、分隔符和终止换行的首个字符。单条数据记录的主键和所有引用编码后合计最多 `M` MiB。每个键按一字节空值标记加紧凑 JSON 数组的 UTF-8 字节数计算。同一长字段参与多条关系时会重复计入，超限可提高 `--memory-mib`。
- `report.mode` 为 `external`。与内存模式相同，`old_rows`、`new_rows`、`added`、`removed`、`retained`、`direct_affected_rows`、`potential_affected_rows`、`current_matched_links`、`excluded_conflicted_links` 都是对声明关系的完整精确计数。
- `tables[*].conflict_count` 为冲突身份数，而非物理行数；每个冲突示例附 `old_count`、`new_count`。冲突物理行范围最多展示每版本 20 条，截断时示例含 `lines_truncated`。
- `relationships[*].finding_count` 及 `finding_counts` 为全部发现数和按原因归类的精确计数。`roots_count` 为全部删除根数；`affected_count` 为全部根与可达目标的不同配对数（同一目标可由多个根抵达）。展示出的各根附完整的 `affected_count`、`direct_count`、`potential_count`。
- `conflicts`、`findings`、`roots`、各根的 `affected` 均为有界示例数组，最多 50 条；见证路径最多展示 20 跳，所有示例合计再受约 2 MiB 紧凑 JSON 大小预算限制。示例并非随机抽样，不适用于统计推断。示例的键排序和最短路径并列选择不承诺与内存模式一致。`examples_truncated` 标示任何示例或物理行列表被省略；这不会减少精确计数或隐藏导致退出码 1 的问题。
- 外存 BFS 仍需访问每个根可达的记录集合；多根共享大范围下游时，完整配对数量可能达到根数与目标数的乘积，磁盘空间和运行时间都可能显著增长。该模式不保证所有图在固定时间或固定磁盘空间内完成。发生读写、磁盘空间、解析等错误时返回退出码 2，而不是把部分结果标记为通过。
