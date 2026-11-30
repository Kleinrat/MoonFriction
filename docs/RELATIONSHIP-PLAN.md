# 多表外键校验计划

订单、发货和退货表都可能引用商品目录。团队表与成员表还可能互相引用，例如团队记录负责人，成员记录所属团队。MoonFriction 能在读入记录之前列出这些关系、识别循环，并决定哪些规则可以共用一次索引构建和一次来源表遍历。

## 从仓库例子开始

在仓库根目录构建 JS 版本后，可直接使用固定版本的 IANA 时区数据。第一条命令只读取数据包和引用的规则文件，第二条命令读取记录，并报告实际完成的工作。

```sh
moon update
sh scripts/build.sh
node scripts/cli.mjs plan examples/iana-tzdb/relations.json
node scripts/cli.mjs plan examples/iana-tzdb/relations.json --analyze
```

输出中的 `memberships` 有两条外键，分别引用 `countries.country` 和 `zones.zone`。249 个国家或地区、312 个时区需要两份不同索引。423 条归属记录分别探测两份索引，共检查 846 次。这里没有循环，也没有可合并的索引。

已知各表行数时，用下面的方式估算工作量。每张表都要给出非负整数行数。命令不需要打开任何行数据文件。

```sh
counts=$(mktemp)
printf '%s\n' '{"countries":249,"zones":312,"memberships":423}' > "$counts"
node scripts/cli.mjs plan examples/iana-tzdb/relations.json --counts "$counts"
```

`plan.stages` 按依赖顺序列出表组，`cyclic` 标识自引用或多表循环。`plan.indexes` 列出每份索引服务的规则，并保留两端声明的列顺序。`--analyze` 在正常包校验报告中附加 `relationships.plan` 和 `relationships.actual`。原有的 `validate` 输出和错误顺序保持兼容。两种规划模式均可沿用包校验支持的外部 schema、方言及 profile 选项。

| 工作量字段 | 含义 |
|---|---|
| `indexes_built` | 构建的数据索引数 |
| `index_rows` | 构建这些索引需要访问的目标行总数 |
| `source_rows` | 来源表各次遍历访问的行数之和 |
| `probe_rows` | 每条外键覆盖的来源行数之和，含遇到缺失值而跳过的记录 |
| `checked_rules`、`skipped_rules` | 执行的规则数，以及因来源表或目标表字段校验失败而跳过的规则数 |

行访问计数使用 64 位整数，在 JSON 中输出为十进制字符串。估算假定所有表通过字段校验；存在字段错误时，实际执行仍会检查独立的关系。

## 为什么反序的键也可以共用索引

假设 `(a,b) → (x,y)` 和 `(c,d) → (y,x)` 都指向同一张表。规划器按目标列位置建立一份 `(x,y)` 索引，第一条规则用 `(a,b)` 查询，第二条用 `(d,c)` 查询。两条规则各自的字段配对始终保留。若两条规则来自同一张表，执行器每读一行即可同时完成两次检查。缺失分量、精确数值和逻辑键相等性沿用已有 MoonBit 校验器。

规划器在目标表到来源表的有向图上，用显式栈求强连通分量。相互可达的表进入同一组，组之间按拓扑顺序执行。批量校验先得到字段有效的逻辑表，再检查外键，因此一张表自身的一条外键报错时，其他表仍可查询它的数据。每个执行任务只保留当前目标键集合，完成所有来源批次后即可释放；诊断按原始规则顺序及来源行号输出。

MoonBit 下游可一次编译 `ValidationPlan::new(descriptor)`，调用 `explain()`、`estimate(counts)`，再对多批已经通过字段校验的逻辑表调用 `validate(tables)`。每批数据重新建所需索引。中途更改已编译的资源名、列顺序或类型会在表与计划不匹配时报告错误。修改外键声明时需要重新编译计划。[双向引用的独立使用范例](../examples/relationship-consumer/main.mbt)

## 复验

50 张合成表声明 142 条外键，包含 16 个三表循环、1 个自引用和 1 张孤立表。SQLite 的递归查询独立核对所有表组和顺序，反连接查询独立定位 7,104 条错误。普通校验、执行计划和 0.16.0 的错误细目及顺序一致。另有一条 12,000 表的链和闭环用于检验迭代算法的深度边界。

| 同一批输入 | 0.16.0 | 0.17.0 |
|---|---:|---:|
| 目标索引数 | 142 | 94 |
| 构建索引访问的行数 | 142,279 | 94,186 |
| 遍历来源表访问的行数 | 142,279 | 94,186 |
| 实际端到端耗时中位数 | 369.91 ms | 361.57 ms |

旧版工作量按其「目标表与有序目标列」缓存策略和输入行数推算。新版数字取自执行报告，并与独立统计核对。两版耗时均在同一台 arm64 Mac 上直接测量，每版预热一次、交替运行五次。索引构建次数在此例中减少约 34%，整包耗时减少约 2%；整包耗时还包括进程启动、读取 CSV、类型转换和输出诊断。数据分布和运行环境会影响结果。[环境与逐次原始结果](benchmarks/relationship-plan-0.17.0.json)

```sh
moon test --target js
python3 scripts/test_relationship_plan.py
python3 scripts/test_embedding.py
```

精确复现上表时，可另行构建 v0.16.0，再执行 `python3 scripts/test_relationship_plan.py --clusters 16 --rows 1000 --timing-runs 5 --baseline /path/to/built-v0.16.0`。

**适用范围。** 这是内存批量包的精确等值外键计划；成本单位是行访问次数，所有已转换的逻辑表仍驻留内存。需要跨进程复用商品目录时可使用持久化索引，超大 CSV 可使用外存验证。这两个入口分别按各自的存储策略执行。[持久化索引](INDEX-SNAPSHOTS.md) · [外存验证](EXTERNAL-VALIDATION.md)
