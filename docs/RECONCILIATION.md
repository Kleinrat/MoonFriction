# 两表编号对账

设备管理员收到一张借用记录时，通常希望每条记录都能对应台账里的一台设备。对账同时检查台账和明细，返回需要复核的位置。订单与商品目录、时区与国家代码表也可以按同样方法核对。[浏览器试用](https://kleinrat.github.io/MoonFriction/#reconcile)

## 复现一个借用错误

打开网页后点「试用设备借用样例」。四条借用中，编号 001 唯一匹配，002 在台账出现两次，009 查不到，还有一条未填编号。展开 002 的结果可以定位到明细第 3 行、台账第 3–4 行及第 5 行。第一处设备名称包含换行。台账还有一个暂时未借出的编号 003，单独显示，供维护者判断。可换用自己的两张表，选两边对应的列；修正源 CSV 后只需重新选择改过的文件，再点「开始对账」。下载的 JSON 包含键列名、样本编号和行号。处理发生在本机。

[下载四张练习表](https://github.com/Kleinrat/MoonFriction/releases/download/v0.44.1/MoonFriction-0.44.1-equipment-demo.zip)。`master.csv` 和 `loans.csv` 是网页内置的数据。带 `corrected-` 的两份文件演示一种经业务确认后的更正：第二台测量仪改用 004，两条有误的借用记录分别填 004 和 003。换入这两份文件后，4 条明细全部唯一匹配。使用真实数据时需核对借用凭据来决定应填哪个编号。

## 导入、选列和导出

1. 选择台账和明细，顺序不限。工具优先配对同名列，或只有一个明确共同名称的编号列，如“设备编号”和“设备号”。预览显示每边前三条原始编号。两边都有可比较的编号时，如果在台账找到的明细行占已填编号明细行的三分之一或更少，结果区会显示找到的条数和分母，并区分零匹配和少量匹配。能对应多条台账的明细也算找到，漏填编号的明细不计入分母。可重新选列，或保留选列继续处理结果。文件读取失败时，页面会保留该侧文件名和失败原因，直到重新选择该侧文件。相同表头重新载入时保留手动选列。
2. 默认严格匹配。勾选「忽略编号首尾空白」后重新对账，会去除各组成列两端的空格、制表符、换行和全角空格等空白，同时保留前导零、内部空格和大小写。界面显示受影响的台账与明细记录数，每行只计一次；导出的编号保留原文。若两条台账因此合为同一编号，会报告重号和明细歧义。
3. 「下载全部问题 CSV」为带 UTF-8 BOM 的逗号分隔文件，每个问题占一条，可用 Excel 打开。CSV 包含分类、所属表、起止行、原始编号、关联台账行号及比较方式。原始编号放在 JSON 数组内，例如 `["001","A"]`，以保留前导零和组合顺序。完全干净时只有表头；未引用的台账编号也会列出供核对。「下载 JSON 摘要」及网页明细每类最多显示 5 条，CSV 覆盖全量。

命令行同样支持严格匹配和可选清理。以 UTF-8 保存标准输出即可取得完整问题清单。

```sh
node scripts/cli.mjs reconcile master.csv loans.csv --key 设备编号 设备号 --trim-keys --format csv > issues.csv
```

要在审阅工具中直接定位源 CSV，可以用 `--format sarif`。含跨行字段的重复登记会同时保留源记录和关联台账记录的起止行。[SARIF 与 MoonFrame 复现示例](RECONCILIATION-EXCHANGE.md)

## 用公开数据复验

仓库附带 IANA tzdb 2025b 的国家代码表与时区归属表。以下命令从仓库根目录运行，Windows 便携包内也附有相同输入。包内用 `.\moonfriction.cmd` 替换 `node scripts/cli.mjs`。

```sh
sh scripts/build.sh
node scripts/cli.mjs reconcile examples/iana-tzdb/countries.csv examples/iana-tzdb/memberships.csv --key country country
python3 scripts/test_reconcile.py
```

249 条台账记录中，247 个编号在明细出现过。423 条归属记录全部唯一匹配。编号 BV 和 HM 未被这份明细引用，出现在台账第 35 和 97 行。独立验证使用 Python CSV 读取物理行号，使用 SQLite 的分组和连接计算所有分类、每条样本和对应的台账位置。另用固定种子生成 75 条台账和 135 条明细，以不同的列名、相反的列顺序和三个样本上限测试组合键。[公开数据来源与生成方法](../examples/iana-tzdb/README.md) · [独立对照脚本](../scripts/test_reconcile.py)

## 接口与结果

`--key 台账列 明细列` 可以重复，按给定顺序组成元组。例如，两个仓库重复使用相同商品编号时，可以分别指定仓库和商品两对列。网页支持一对或两对列，库和命令行支持任意正数对。默认按原文比较，空格、大小写、前导零均有意义。任一组成列为空字符串，该记录计入漏填。

| 结果字段 | 计数单位 |
| --- | --- |
| `matched` | 能唯一匹配的明细行 |
| `missing_reference`、`ambiguous_reference`、`empty_reference` | 分别为查不到、指向多个台账行、编号不全的明细行 |
| `duplicate_master`、`empty_master` | 首条之后的重复登记行、编号不全的台账行 |
| `unused_master_keys` | 各组成列均有值、未被明细引用的不同台账编号 |

四种明细结果相加等于明细行数。台账计数独立，同一编号的台账问题和明细问题均可定位。每类按文件顺序默认展示前 5 条，每个重号最多引用两处台账位置。`--max-examples 0` 可只取全量计数。退出码 0 表示对账完成且无需处理缺失或重复，1 表示完成并发现此类问题，2 表示输入或配置有误。仅有未引用台账编号时退出码为 0。

MoonBit 程序导入 `Kleinrat/frictionless/src/core`，调用 `LookupTable::from_csv` 读取每张表，然后调用 `reconcile_tables`。同一张已解析台账可配合不同的明细或键列使用。

```moonbit
let master = @core.LookupTable::from_csv("台账", "id\n001\n002").unwrap()
let loans = @core.LookupTable::from_csv("借用", "asset\n001\n009").unwrap()
let report = @core.reconcile_tables(master, ["id"], loans, ["asset"]).unwrap()
println(report.matched) // 1
println(report.missing_reference.examples[0].lines) // (3, 3)
```

## 逐行接入

运行 `moon run examples/lookup-consumer --target js`。程序先登记东区商品 `001`，然后处理两笔订单。第一笔占两行，第二笔在物理第 4 行写成 `1`。预期输出为 `Matched: 1, missing: 1` 和 `Detail line 4: east/1`。[完整示例](../examples/lookup-consumer/main.mbt)

1. 用 `LookupAccumulator::new(2, max_examples=1)` 创建两列键的对账器。每个类别最多保留一个例子，完整计数不受影响。
2. 对每个主表键调用 `feed`，传入 `master=true` 和从 1 开始、含首尾的物理行范围。调用返回后可以改写同一个数组。
3. 主表读完再以 `master=false` 送入明细。键列数错误、行范围错误或中途又送入主表都会使报告无效。检查每次返回的 `Result`。
4. 调用 `finish()` 收集未被引用的主键并释放索引。重复读取结果不会重复计数，不能继续送入新行。

## 实现与适用范围

Node 对账的 JSON、CSV 和 SARIF 三种模式每次读取 64 KiB，持续解码 UTF-8。解析器跳过无关列的文本存储，仍检查列数、引号、跨行字段和文件尾。遇到跨块记录会从本条记录起点转交给通用解析器，完整读完两表后才输出报告。[CSV 和 SARIF 导出](EXPORT-MEMORY.md)会先暂存报告，网页仍然批量读取。网页每表上限 1 MiB，命令行每表上限 16 MiB。需要 schema 类型转换和更大文件时，可使用[外存校验](EXTERNAL-VALIDATION.md)。

[索引](../src/core/lookup_index.mbt)按插入顺序分页，保存主表不同键的文本和首次位置。有重号的页才分配第二个位置。桶扩容重建链表，不移动键值。哈希相同时逐个比较分量，保留前导零、分量边界和大小写。明细开始后主表固定，可以用首行号的符号记录是否已引用。未引用条目仍按主表顺序输出。

固定键宽和合理哈希分布下，预期时间与输入字节数和输出量成正比。内存包括主表不同键、原始与去空格文本的差异、当前选中字段、表头、分块与样本。超长键、高基数主表和较大的 JSON 样本上限仍会增加内存。CSV 和 SARIF 导出需要能容纳完整报告的临时磁盘空间。详见[逐次峰值与完整性对照](SAME-TASK.md#两版对账对照)。
