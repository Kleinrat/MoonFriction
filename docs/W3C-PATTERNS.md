# 用 W3C 测试资料复验字符串规则

[Table Schema v1](https://specs.frictionlessdata.io/table-schema/#constraints) 的 `pattern` 指向 [XSD 1.0 第二版附录 F](https://www.w3.org/TR/2004/REC-xmlschema-2-20041028/#regexs)。这里检查 CSV 字符串能否通过字段规则，同时区分规则本身无效和数据值不匹配。对照 [XSD 1.1 附录 G](https://www.w3.org/TR/2012/REC-xmlschema11-2-20120405/#regexs) 时保留版本差异。这项测试只覆盖正则子集，不验证通用 XML 处理能力或 [Python 模式](PATTERNS.md)。

## 复验命令

在源码根目录用 Python 3.12 和解压后的原生 CLI 运行。Windows 将 `python3.12` 换成 `py -3.12`，将 `./moonfriction` 换成 `.\moonfriction.exe`。依赖只供测试。建议将 ZIP 和报告保存在仓库外。

```sh
python3.12 -m pip install xmlschema==4.2.0 elementpath==5.1.4
python3.12 scripts/test_w3c_patterns.py --binary ./moonfriction --offline --output ../local.json
python3.12 scripts/test_w3c_patterns.py --binary ./moonfriction --archive ../xsdtests.zip --download --output ../w3c.json
python3.12 scripts/test_w3c_patterns.py --binary ./moonfriction --archive ../xsdtests.zip --output ../replay.json
```

- `--offline` 只跑项目自行构造的 11 组、26 个值，可在没有 W3C 文件的三平台环境运行。每组同时检查默认、`--strict` 和 `--pattern-mode xsd`。报告中 `1` 表示匹配，`0` 表示行错误，`E` 表示规则被拒。
- `--archive` 运行上游组。首次加 `--download` 获取缺失的 ZIP，已有缓存仍核验哈希。最后一条在断网环境重放同一组。没有缓存时明确失败，不会改跑本地组。
- JSON 包含二进制 SHA-256、平台、独立工具版本、各组预期和实测、排除项与差异。`failures` 为空且脚本退出 0 才算符合下述预期。参考引擎与元数据之间已确认的差异单列，方向或集合有变也会失败。

## 测试来源与投影

固定 [W3C xsdtests 的 7bc3365c652a322f3d762021b3879eb92dae7e30](https://github.com/w3c/xsdtests/tree/7bc3365c652a322f3d762021b3879eb92dae7e30)，按 [suite.xml](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/suite.xml) 选取两个专门的正则集合。每个测试组保留上游标识。预期直接读取 `schemaTest` 和 `instanceTest` 的 `expected`，不从文件名、注释或本项目输出推断。

| 来源 | 原有组 | 纳入 | 规则 |
| --- | ---: | ---: | --- |
| [Microsoft Regex](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/msMeta/Regex_w3c.xml) | 2,590 | 2,470 | 主判据用 1.0，另用 1.1 比对 |
| [IBM regularExpression](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/ibmMeta/regularExpression.testSet) | 8 | 8 | 上游只标 1.1，核对两版共有的范围、差集和首尾连字符 |

排除 22 组有争议的记录、9 组 `reZ` 批量字符清单、89 组非字符串基类型或多重规则。逐项理由保存在 `excluded`。另有 7 组同时列出 Unicode 4.0 与 6.0 结果，统一按较新的 6.0 标签比较，两个标签都写入 `unicode`。其中 `reS17` 的实例仍带旧版属性，采用其显式列出的 6.0 预期。这里没有重建这两版 Unicode 的运行环境。

1. Python `xmlschema` 分别用 `XMLSchema10`、`XMLSchema11` 编译原始 XSD 和验证所附 XML。IBM 组按元数据只跑 1.1。禁用外部位置提示、回退及外部资源访问。
2. 从解析后的 XSD 读取单个字符串 `pattern`，按 XML 属性值或元素文本读取实例，保留空串、字符引用和补充平面字符。将每个值作为一个有引号的 CSV 字段写进临时数据包，显式设 `missingValues: []`。未附实例的组用只有表头的 CSV 检查描述符。
3. 独立进程调用 `moonfriction validate datapackage.json`，检查退出码、结果完整性、字段与错误行。对 IBM 多行实例，还用原始 XSD 中的简单类型逐行核对错误位置。描述符错误必须位于第 0 行，数据错误必须是 `pattern`，超限、进程崩溃或无效报告都会失败。

2,478 组共涉及 1,071 条不同规则、1,342 个输入值。下表按组计数。规则无效时不会对值给出匹配结论。

| 默认入口分类 | 预期组数 | 0.46.0 实测 | 0.46.1 实测 |
| --- | ---: | ---: | ---: |
| 匹配 | 530 | 530 | 530 |
| 值不匹配 | 778 | 775 | 778 |
| 规则无效 | 617 | 620 | 617 |
| 仅编译通过，无实例 | 553 | 553 | 553 |

## 为什么会有不同结果

- **代理区块。** [reM77](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/msMeta/Regex_w3c.xml#L10980)、[reN75](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/msMeta/Regex_w3c.xml#L12501) 和 [HighSurrogates](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/msMeta/Regex_w3c.xml#L37855) 都标成规则有效、实例无效。两个独立工具入口与该标签一致。XSD 1.0 F.1 则明确把三种代理区块从区块表排除，也从类别表排除了 `Cs`。0.46.0 默认直接拒绝规则，三例均报 `descriptor`。0.46.1 默认按兼容扩展接收这三个区块名称，正集在 Unicode 标量域为空，补集覆盖所有标量。它不会将代理码元变成可输入字符。脚本对三例额外要求 `--strict` 和 `--pattern-mode xsd` 仍返回 `descriptor`。
- **版本分歧。** `reF20–23`、`reG26–33`、`reH19–21` 涉及范围后的连字符，`reK88` 涉及未知区块。16 组在 1.0 下规则无效，按 1.1 元数据则有 10 组匹配、6 组不匹配。参见附录 G.4.1 和 G.4.2.4。测试分别保留两版结果，默认只用 1.0 的这 16 项预期。
- **独立工具分歧。** `xmlschema 4.2.0` 配合 `elementpath 5.1.4` 在两版中都接受了 `reV16–24` 和 `reV33–43` 的 20 个反例。按 F.1 和 G.4.2.5，`\W` 仅包含标点、分隔符和其他类，样本中的组合标记及符号不属于该集合。另有 `reK86–87` 的空区块名仅在 1.1 工具入口编译通过，与 G.4.2.3 产生式 [96] 及测试标签有差异。报告的 `reference_differences` 因而记录 42 次差异，涉及 22 个不同组。它们不豁免对 CLI 的核验。
- **长量词。** 自建样例包括正好 65,537 次及相邻长度、`(m{257}){257}`、带字符类差集的 65,537 次重复。两个独立工具入口都能区分合格值与反例。0.46.0 在三种模式下都于读取规则时拒绝这三组。其余自建样例检查空集合、整值边界、换行、错误语法和代理区块。它们不计入 W3C 组数，也不能证明任意规则都能在执行预算内完成。

## 获取和许可

上游资料版权归 World Wide Web Consortium 2006、2007，详见 [00COPYRIGHT](https://github.com/w3c/xsdtests/blob/7bc3365c652a322f3d762021b3879eb92dae7e30/00COPYRIGHT) 和 [W3C Document Notice and License](https://www.w3.org/Consortium/Legal/copyright-documents-19990405.html)。本仓库只提供独立编写的复验工具与自建边界。上游 XML、XSD、元数据和转换出的 CSV 不随产品再分发。

下载仅访问[该提交的 ZIP](https://codeload.github.com/w3c/xsdtests/zip/7bc3365c652a322f3d762021b3879eb92dae7e30)，拒绝重定向，限制为 32 MiB。实测 30,357,201 字节，SHA-256 为 `18716b830d4a1ddda36d0d8aa60c2de463bcf793b12109010aaa0678f244ef06`。校验通过后从内存读取两个固定元数据文件和限定目录下对应的 XML、XSD，不解包到文件系统，不执行上游代码。如果托管方重新压缩产生不同哈希，脚本将停止。请保留原始缓存与其中的版权说明。
