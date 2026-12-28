# 编号还在，指向的对象却变了

本例使用 OpenFlights 贡献者与 Airline Route Mapper 的数据。派生数据库遵循 ODbL 1.0，单项内容适用 DbCL 1.0。[署名、源表与许可](../examples/openflights/DATA-LICENSE)

机场代码、门店简称、设备标签都可能重新分配。只查新字典里是否存在这个代码，会漏掉一类问题。以历史航线为例，机场编号 1701 和代码 IST 在新版目录里都能找到，但它们分属两个机场。

## 先跑一个离线案例

源码先运行 `moon update` 和 `sh scripts/build.sh`。用已打包的离线工具可直接从第二步开始。需要 Node.js 24，复验脚本还需 Python 3.9 或更新版本。

```sh
node scripts/cli.mjs csv code-drift examples/openflights/before.csv examples/openflights/after.csv examples/openflights/ends.csv --code code --owner id --ref code --expected id
```

这条命令应退出 1。旧目录中的 IST 属于 1701，新目录改为 13696。切片里 719 个历史航线端点全部保留旧编号。再运行下面的命令用 SQLite 复核，它核对成功时退出 0。

```sh
python3 examples/openflights/replay.py
```

[原始数据、许可和重建步骤](../examples/openflights/README.md) · [完整读回记录](benchmarks/openflights-0.40.0.json) · [MoonBit 示例](../examples/code-audit/main.mbt)

加 `--full` 下载按提交和 SHA-256 锁定的目录和航线文件。全量 135,326 个端点中，134,121 个代码归属稳定，468 个无法跨期比对，737 个引用了改归其他编号的代码。IST 占 719 个，JGS 占 18 个。历史数据与较新目录组合说明关联风险。未据此认定上游录入错误、实际航班改道或用户受损。

## 换成自己的表

前两张字典须共用 `--code` 与 `--owner` 指定的列名。每期代码非空且唯一，多个代码可以指向同一个所有者。第三张是需要评估的历史引用，`--ref` 为代码列，`--expected` 为当时保存的编号列。若没有历史编号，仍需提供该列，值可空。按原文精确匹配，保留前导零、空白和 Unicode 差异。

| 输出 | 读法 |
| --- | --- |
| `stable` | 两期都存在且归属不变。尚未检查引用表自身的编号是否正确。 |
| `unresolved` | 至少一期查不到代码。请另用 `reconcile` 检查缺失。 |
| `changed_references` | 两期均找到代码且归属变化的引用条数，按出现次数统计。 |
| `previous / current / other / unknown` | 引用里的编号分别等于旧值、新值、其他值、空值。 |
| `before_lines / after_lines / examples[].lines` | 各文件从 1 开始的物理起止行，含表头和字段内换行。 |

退出 1 仅表示有引用触及重新分配的代码，包括已经使用新编号的引用。退出 0 表示没有此类引用，仍须单独检查 `unresolved`。无效输入退出 2。没有引用的变更也会出现在 `changes`。每个变更默认最多保留五个样本，`--max-examples 0` 可关闭样本。

逐块读取本地 UTF-8 CSV，单条记录（含表头）最多 262,144 个 Unicode 标量，分隔符和结尾的首个换行符也计入。略过未选列的内容时仍检查语法与行宽。内存主要取决于字典的不同代码数、变更数、输出样本和单条记录长度。参考表流式处理，报告中的全部变更在结束时一次输出。若各期使用不同编号体系或同码可同时对应多个对象，应先明确业务映射。
