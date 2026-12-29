# MoonFriction 单文件工具

从压缩包解压后打开终端，进入含有 `moonfriction` 和 `examples` 的目录。运行示例无需安装 MoonBit、Node.js、Python 或联网。Windows 在 PowerShell 中将下面的 `./moonfriction` 换成 `.\moonfriction.exe`。Linux 和 macOS 如果解压工具没有保留执行权限，可运行 `chmod +x ./moonfriction`。

## 先跑一次完整回放

```sh
./moonfriction replay
```

`replay` 默认读取当前工作目录下的 `examples`。从其他目录运行时，请同时指定程序和示例目录的路径，例如 `../MoonFriction/moonfriction replay ../MoonFriction/examples`。

程序只改动临时目录中的副本。顶层的 `"ok":true` 和 `"complete":true` 表示整次演示符合预期，其中包括两次故意触发的外键错误。展开 `shop.stages`，每个阶段都对三份文件做全量核验，并重新校验同一个商店数据包。

| 阶段 | 订单 102 的商品编号 | 回执版本 | 文件完整性 `integrity.ok` | 业务校验 `validation.ok` |
| --- | --- | --- | --- | --- |
| `original` | 2 | 1 | 通过 | 通过 |
| `unapproved` | 改成 999 | 1 | 失败 | 失败 |
| `approved` | 保持 999 | 2 | 通过 | 失败 |
| `restored` | 改回 2 | 3 | 通过 | 通过 |

中间两次校验都在 `validation.errors` 中报告 `foreign-key`，指向 `orders.csv` 第 3 行的 `product_id`。批准文件变更后，商品表中仍然没有编号 999。修复订单后，`restored` 阶段的 `previousVerification` 记录了第 2 版回执发现该文件再次变化。两个更新阶段都从文件重新构建清单，`freshRoot` 应等于当次的 `integrity.root`。恢复原始内容时，根值与第 1 版相同，回执随版本变化。

原有的 `shop.fullVerification` 仍对应第 2 版回执。确认订单恢复请看 `shop.stages` 最后一项的两份报告。站点表校验结果在 `stations.validation`，`football.incident.phase` 中的 `restored` 只表示下文的历史比分更正。

```sh
./moonfriction validate examples/shop/datapackage.json --format text
./moonfriction validate-schema examples/producer/stations.schema.json examples/producer/stations.csv
./moonfriction infer examples/producer/stations.csv
./moonfriction validate examples/shop/datapackage.json --external --memory-mib 4 --partitions 4
```

试一下同一份文件的两种校验结果。

```sh
./moonfriction validate examples/frictionless-import/datapackage.json
./moonfriction validate examples/frictionless-import/datapackage.json --strict
```

第一条命令退出 0，`warning_count` 为 2。查看 `warnings` 可定位到 `events.csv` 第 2 行。程序保留 `observed` 的无时区时间，不补 UTC。对 `route` 只检查独立几何对象的结构，缺少弧表时无法确认编号 42 指向哪条弧。第二条命令恢复严格校验，报告两个类型错误，退出 1。两种模式都会拒绝无效日期和损坏的完整拓扑。

`validate` 和 `validate-schema` 可加 `--pattern-mode python` 单独使用 Python 风格正则，或加 `--pattern-mode xsd` 显式选择 XML Schema。默认出现 `pattern-dialect` 时按 XML Schema 判定。示例见[正则约束](https://github.com/Kleinrat/MoonFriction/blob/v0.45.7/docs/PATTERNS.md)。

`validate-schema` 和 `--external` 同样支持 `--strict`。`--compat-frictionless` 显式选择默认读法。对照 Frictionless 5.21.0 时可选 `--reference-frictionless`，使用四位年份文本并尝试恢复两种引号损坏。三个选项互斥。若 JSON 含 `csvRecovery`，请核实原文件行数和 `possibleRowLoss`。[样例和读法](../docs/INTEROP.md#七个历史反例)

校验结果中 `resources` 的 `rows` 按数据记录计数，跨行字段仍算一条记录。遇到字段错误时，内存模式可能省略出错的表，外存模式仍可列出已读取的行数。请根据退出码、`ok` 和 `error_count` 判断是否通过。

换为自己的文件时，先看 [格式、限制及诊断](https://github.com/Kleinrat/MoonFriction/blob/v0.45.7/docs/NATIVE-VALIDATION.md)。外存校验可通过 `--errors-jsonl` 将本轮全部有效诊断写入一个新文件，字段错误修复后应重跑关联检查，`--max-errors` 只限制摘要数量。

## 先对照两份赛果

```sh
./moonfriction --version
./moonfriction csv events examples/pair-audit/prior.csv examples/pair-audit/goals.csv examples/pair-audit/goalscorers.json
./moonfriction csv events examples/pair-audit/fixed.csv examples/pair-audit/goals.csv examples/pair-audit/goalscorers.json
```

第一份赛果写了 4 比 0，明细有五个进球，输出中的 `status` 为 `excess`，退出码为 1。第二条核对命令只更换赛果表，结果为 5 比 0，退出码为 0。输入节选自 [Mart Jürisoo 的国际比赛记录](https://github.com/martj42/international_results)，适用 [CC0](https://creativecommons.org/publicdomain/zero/1.0/)。来源、修订和原始行号见 `examples/pair-audit/change.json`。

## 追踪订单

```sh
./moonfriction csv diff examples/csv-versions/old-products.csv examples/csv-versions/new-products.csv --key sku
./moonfriction csv impact examples/csv-versions/old-products.csv examples/csv-versions/new-products.csv examples/csv-versions/old-orders.csv examples/csv-versions/new-orders.csv --parent-key sku --child-key order_id --ref product
./moonfriction csv trace examples/csv-trace/plan.json
./moonfriction csv lineage examples/csv-lineage/plan.json
```

- `diff` 按编号对照两期。商品 `001` 消失，商品 `1` 的名称跨了两行，保留了行号。普通差异退出 0，空键或重复键阻止唯一配对时退出 1。组合键可按顺序重复 `--key`。
- `impact` 解释哪些引用失效。订单 A 引用的商品被删除，B 换了编号，D 是新增订单。
- `trace` 沿多张表追到五条受影响的记录。记录的关联只说明可能受到影响。
- `lineage` 按字段映射检查价格。只有 `copy` 规则要求值相同，`dependency` 用于提示下游复核，不能推断业务公式。修改 `plan.json` 时请用相对于计划所在目录的文件名。
- 后三条演示命令都刻意包含待复核项，退出 1。命令错误、输入无效、超限或无法核验时退出 2，错误 JSON 在标准错误流。禁止把没有读到结果当成通过。

## 只核对一部分文件

在有写权限的目录执行。下列命令会创建 `base.json`，不会覆盖已有文件。先从可信基线保留独立的 `receipt`。将后面命令中的 `RECEIPT` 替换成该值。

```sh
./moonfriction shards build examples/csv-versions base.json
./moonfriction shards verify examples/csv-versions base.json --expect RECEIPT
./moonfriction shards prove examples/csv-versions base.json --expect RECEIPT --path old-products.csv
```

将第三条命令的 JSON 原样保存为 UTF-8 的 `proof.json`，即可在另一台电脑上仅凭文件、证明和独立取得的回执复核。建议先检查命令的退出码再保存输出。

```sh
./moonfriction shards check-proof examples/csv-versions/old-products.csv proof.json --expect RECEIPT --path old-products.csv
```

`verify` 可追加 `--paths paths.json`，例如 `["old-products.csv"]`。更新时，生产者应通过可信渠道提供完整清单，格式为 `{"base":"原回执","files":[["old-products.csv","批准的新文件 SHA-256 小写十六进制"]]}`。先改文件，再执行以下命令。

```sh
./moonfriction shards update examples/csv-versions base.json --trusted-changes changes.json --out next.json
./moonfriction shards verify examples/csv-versions next.json --expect NEW_RECEIPT
```

`NEW_RECEIPT` 指更新成功返回且已独立保存的新回执。更新和抽查只读取指定的文件内容，`coverage=selected` 时不能证明其余文件没有变化。最终交付必须省略 `--paths` 做全量检查。使用 JSON 清单时，文件增删改名后重新审定并建立新基线。磁盘索引可以用 [shards edit-index](https://github.com/Kleinrat/MoonFriction/blob/v0.45.7/docs/DISK-INDEX.md) 应用已审定的增删改名计划。清单、回执和证明应放在交付目录之外。工具不提供身份认证或回执保管。

## 看一次文件大小没变的更新

```sh
./moonfriction csv diff examples/holdout/delivery/before-runways.csv examples/holdout/delivery/after-runways.csv --key id
```

两份跑道表节选都是 876 字节。按 `id` 比较可找到 7 条修改，合计 21 个字段。比如第 2 行的 `308751`，`le_heading_degT` 从 57 变为 43。节选保留了 OurAirports 2026 年 11 月 17 日、18 日的全部跑道改动，原表行号记录在同目录的 `extracts.json`。可在[完整回放](https://github.com/Kleinrat/MoonFriction/blob/v0.45.7/docs/DELIVERY-REPLAY.md)中验证为何按字节数选择文件会漏掉这次变化。上游数据为公共领域，漏报情境由本项目模拟。

## 适用范围

`csv` 系列比较命令使用 UTF-8 和逗号分隔，每文件最多 16 MiB，每次最多 64 MiB，计划最多 1 MiB。大表校验用 `validate --external`。经常更新同一组文件时可用 [分片磁盘索引](https://github.com/Kleinrat/MoonFriction/blob/v0.45.7/docs/DISK-INDEX.md)。更多限制及编译说明见 [原生工具指南](https://github.com/Kleinrat/MoonFriction/blob/v0.45.7/docs/NATIVE-CLI.md)。

## 比较两次交付

在上面的 `fixed.csv` 事件命令末尾追加 `--previous examples/pair-audit/prior.csv examples/pair-audit/goals.csv`。这场比赛会显示 `restored`，表示两表重新对上。若原键消失或证据不足，`unverifiable` 表示仍要核查。候选提示不能用来自动修改来源数据。
