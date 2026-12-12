# 生产端 CSV 交付清单（Delivery manifest）

当生产端知道某批次本应交付哪些记录，而接收端只能检查收到的文件、没有历史正确文件或未来修正版时，可以利用独立传递的清单检查交付完整性。字段约束请另用 Schema 校验。下列现象只提供排查线索，业务原因仍需查原始凭据。

## 最小使用示例

在生产机器上，对**完整且经过确认的**原始文件创建清单：

```sh
node scripts/cli.mjs csv manifest create examples/csv-manifest/producer.csv delivery.json \
  --batch-id BATCH-2026-12-01 --key tenant --key order --group date --group store
```

在接收机器上，只需要生产方的清单和收到的 CSV：

```sh
node scripts/cli.mjs csv manifest verify delivery.json examples/csv-manifest/received.csv
```

`--key` 是有业务意义且跨分区稳定的复合身份，`--group` 是分区字段（如日期、批次、门店），可以重复指定以组成有序数组。对于名称以 `--` 开头的列，使用 `--key=列名`。创建端不接受重复身份、空身份或空分区值；已经存在的清单不会被覆盖。批次 ID 作为交付元数据写入，不会自动从 CSV 猜测。

可从可信独立渠道取得创建端返回的 `manifest_sha256`，在接收端固定预期摘要：

```sh
node scripts/cli.mjs csv manifest verify delivery.json received.csv --manifest-sha256 <生产方摘要>
```

## 清单格式与信任边界

单文件 JSON，`format` 为 `moonfriction.csv-delivery-manifest.v1`；`payload` 包含批次 ID、来源名称、原始字节数量、原始文件 SHA-256，以及记录快照。快照包括表头、身份与分区字段、行数、分区计数、每行复合键与分区值、原始物理行范围、非身份/非分区字段的 SHA-256。字段值顺序为 `value_columns`（MoonBit 字符串字典序），哈希输入是 JSON 字符串数组的紧凑 UTF-8 表示。清单中不复制这些普通字段的原始值，但键和分区值为明文，低熵字段的散列仍可能泄露信息；不应作为脱敏方案，亦应保护清单本身。

`manifest_sha256` 是生产时按 JSON 成员原顺序、紧凑 JSON UTF-8 序列化的 `payload` 的 SHA-256。MoonBit 不仅使用摘要，还校验清单结构、身份唯一性、分区统计及物理行范围一致性。重新编排 JSON 对象成员可能改变这一摘要；请直接传递生产端文件。内部摘要可以发现意外修改，**它不是数字签名，也不验证生产者身份**。攻击者可同时修改清单及其摘要，故应通过可信渠道传递清单或固定可信摘要。如果清单是在错误生产数据上创建，系统无法知道真实的业务应交付集合；接收端不要自行用残缺 CSV 重建清单。

## 报告怎样读

| 报告字段 | 证据与解释 |
|---|---|
| `file_match` | 收到文件长度与完整 SHA-256 是否与源文件一致。即使键和数据相同，不同排序或编码字节也不算完全相同交付。 |
| `missing` / `added` | 相较于清单缺失的身份、新出现的唯一身份，附源端或接收端物理行范围。 |
| `group_balances` | 每个复合分区的两端计数、缺少、新增、移入移出及未能配对的冲突数。可独立核对每个分区的计数差。 |
| `disappeared` | 生产端有数据而接收端该分区为零。可能是分区内全部身份缺失，也可能为这些身份跨分区迁移。 |
| `count_offset` | 有缺失身份，但分区接收计数不小于生产计数，因此仅比较行数会遗漏身份缺失。 |
| `missing_ranges` | 在生产端记录顺序中连续缺失的范围；列出首尾键、预期物理行号和相邻仍能在接收端发现的记录行号。不是根据数字 ID 猜测应连续。 |
| `moved` | 同一唯一身份的分区值发生变化。 |
| `value_changed` | 同一唯一身份的普通字段指纹不同；如普通字段集合变了，不跨不同字段集合对比（`value_comparison_available=false`）。不提供原始值或具体变化列。 |
| `ambiguous` | 接收端重复身份或空身份，保留所有物理定位，禁止自动配对其中任一条。 |
| `missing_sequences` | 同一分区、相同复合键前缀下，末项为等宽十进制编号且连续缺失至少两个。保留前导零，按编号排序，不依赖 CSV 行顺序。只统计生产清单中实际存在的编号。 |
| `rekey_suspicions` | **候选原因**：同一分区里缺失记录与新增记录的非身份/非分区指纹一致，可能改了身份，也可能是不同记录刚好有相同值。多对一、一对多等保留候选集合，不做自动归因。 |
| `prefix_truncation_candidate` | **候选原因**：接收端至少有一条且记录数更少，保留记录按序与生产端前缀身份、分区和普通字段指纹完全一致，符合尾部截断，但不能排除有意删除或筛选。若只有尾部缺失范围而保留记录不是一致前缀，则不能声称截断。 |

行号从 1 开始，包含表头与引号字段跨行的范围。退出码 `0` 表示精确匹配或创建成功；`1` 表示核查完成但交付不一致；`2` 表示清单不合法、输入无法读取或 CSV 无法解析、缺失身份/分区列等核查未完成。截断发生在未闭合引号或列数错误的中途记录时可能返回 2，不会对不完整解析假报成功。

支持 UTF-8 默认逗号 CSV、标准双引号转义、多行字段、复合键；键值按文本精确比较，不进行类型转换、归一化或模糊匹配。默认（不带 `--external`）使用 v1 内存模式，清单及诊断报告与记录数近似线性增长；每份 CSV 上限为 16 MiB、100,000 条数据记录，每份 JSON 清单上限 64 MiB，超过限制会明确拒绝。超大文件可切换下述磁盘模式；两种模式均不提供数字签名制度。

## 独立测试

仓库内包含 `examples/csv-manifest/` 的三份样本：生产端 CSV、生产时生成的清单、存在缺失/迁移/重复等情况的接收端 CSV。对已保存且未修改的示例，也可以不创建清单、不提供生产端文件而直接验证：

```sh
node scripts/cli.mjs csv manifest verify examples/csv-manifest/manifest.json examples/csv-manifest/received.csv
python3 scripts/test_csv_manifest.py
```

测试脚本用 Python 标准库 `csv` 与 `hashlib` 独立计算记录计数、复合键、分区计数、物理行号和 SHA-256，验证创建端清单以及核验结果，并检查误报、冲突和非法输入。


## 大规模交付（磁盘模式，v2）

生产端与接收端均指定 `--external`，清单文件建议使用 `.jsonl` 后缀。
需要 Node.js 24（使用内置 `node:sqlite`，无需安装其他数据库）。

```sh
node scripts/cli.mjs csv manifest create producer.csv delivery.jsonl \
  --batch-id BATCH-2026-12-01 --key tenant --key order --group date --group store \
  --external --memory-mib 16 --temp-dir /已有的临时目录

node scripts/cli.mjs csv manifest verify delivery.jsonl received.csv \
  --manifest-sha256 <生产端独立提供的摘要> \
  --external --memory-mib 16 --temp-dir /已有的临时目录
```

该模式采用与 v1 **不同的、独立版本化的** 单文件格式，文件内容为严格 UTF-8 JSON Lines（LF 换行，每行是生产者生成的紧凑 JSON，无额外空白）：

1. 首行是元数据对象：`format: "moonfriction.csv-delivery-manifest.v2.ndjson"`、`batch_id`、`source_name`、`header`、`keys`、`groups`、`value_columns`。
2. 接下来每条生产记录占一行，依生产端 CSV 顺序写入数组 `[key, group, first_line, last_line, value_sha256]`。
   复合身份和分区是有序字符串数组；哈希仍是 v1 的普通字段紧凑 JSON 数组 SHA-256。
3. 倒数第二行是 `{"row_count":N,"file_bytes":B,"file_sha256":"..."}`。
4. 最后一行仅含 `{"manifest_sha256":"..."}`；摘要覆盖**之前所有行的原始 UTF-8 字节（包括每行 LF）**，不包括摘要行本身。其值与创建命令返回的 pin 相同。v1 与 v2 的 pin 计算不同，不能混用。

v2 不显式重复存储分区台账，核验时依据完整生产记录重新计数。验证者拒绝未知格式、非整齐 JSON 行、不合法 UTF-8、结构或行数矛盾、重复或空生产身份、空生产分区、身份/分区重合字段不一致、物理行号错误、尾部缺失/额外行、摘要不匹配及可信 pin 不匹配。若接收文件字节哈希与源端一致，则进一步要求元数据、指纹、顺序及物理行范围一致；自行重算摘要不是绕过这些检查的方式，但没有可信 pin 时仍不能证明生产者身份。

清单是普通文本数据，不是 SQLite 数据库；传来的文件绝不会作为数据库打开或执行 SQL。数据库仅作为本地新建的临时索引，扫描、投影校验、身份配对分类及连续编号判断由 MoonBit 执行，Node.js 负责磁盘索引、哈希和输出。创建阶段先在目标目录旁写完整、同步文件，再用非覆盖的硬链接一次性发布，因此失败时不会把半成品清单作为目标文件，也不会替换已有目标。目标所在文件系统需支持硬链接。该保证是普通执行及异常退出下的文件可见性，不等于断电后的持久性保证。完成或正常可捕获错误时清理自有暂存目录；强制杀进程或断电可能遗留临时目录，可手动清理。

`--memory-mib` 默认 4，可选 1–256，控制 CSV 单记录限制、索引缓存、分区缓冲和证据预算；**不是进程 RSS 的硬上限**。超长记录会明确拒绝，清单单行上限为该配置的四分之一（最少 64 KiB），不跨不同配置保证超长单行可读。行数及物理行号均限制在 32 位有符号整数范围内。运行过程需要可写目标目录（仅创建）及可写、足够容量的临时目录；临时磁盘空间随输入规模增长，SQLite 的内部排序也可能使用操作系统临时空间。对随机分布的复合键、异常多的分组或大量差异，耗时和磁盘需求可能上升。不要使用正在修改的 CSV 文件。

退出码沿用 v1。报告沿用上表语义，并增加：

- `external: true`。创建返回准确 `row_count`、`partition_count`，以及最多 100 个分区示例 `partitions`；`partitions_truncated` 表示示例不完整。
- 验证 `report.counts` 包含每种证据的**完整计数**（缺失、新增、移组、普通字段变化、冲突身份、分组数、缺失范围数、连续编号数、疑似改键候选组数），另有冲突涉及的生产/接收行数 `ambiguous_expected`、`ambiguous_received`，发生身份增减/移组/歧义的分组数 `changed_groups`、消失分组数 `disappeared_groups` 及计数抵消分组数 `count_offset_groups`。证据数组各最多 100 项，并各自分得有限字节预算，`report.truncated` 逐项说明是否截减；不要用示例长度代替总数，也不要把空示例当作总数为零。
- 冲突及疑似改键候选组中的记录示例，最多各侧 10 项并受字节预算限制，提供准确的两侧计数及相应截减标记；缺失范围的相邻接收行号也最多各侧 10 个，另提供完整邻接匹配行数。
- 所有分组台账和候选原因计数按全量索引计算，不依赖示例抽样。证据的选取和排序采用磁盘索引顺序，可能与 v1 中生产顺序或 MoonBit 组名顺序不同；这不是数据差异。分组和键以完整 JSON 字符串数组表示，不使用可能产生拼接碰撞的分隔符。与 v1 一样，身份变化、尾部截断等仅为候选原因。

独立测试：

```sh
python3 scripts/test_manifest_external.py
```

测试以 Python `csv`、`hashlib` 和复合键计数独立核对格式、摘要、行号及差异；覆盖超过 v1 行数上限的输入、同分区疑似改键、连续编号、跨分区冲突、特殊字符（含 NUL）、乱序、恶意重哈希、错误 pin、输入错误与临时文件清理。
