# MoonFriction 0.46.0 符合性实测报告

[跨宿主对照与复验命令](NATIVE-VALIDATION.md#复核一致性与历史失败) · [逐项判定和缩减样例](benchmarks/native-exchange.json)。这组对照覆盖本地 UTF-8 CSV、内联 schema 与方言。外部 JSON、远程获取、自定义 profile 不在这组差分的覆盖范围内。

[数据包导入实验](INTEROP.md)分别记录兼容和严格读取结果。[时间约定](TEMPORAL-POLICY.md)单独验证键值与诊断。

[上游字段样本](UPSTREAM-V1.md)另有 214 个对照。命令行默认读法与 Frictionless 5.21.0 一致的有 214 个，其中 2 个附有告警。严格读取有 212 个一致，2 个额外拒绝。此组与导入实验各自统计。用[发布版本复验脚本](VERIFY-DISTRIBUTION.md)检查下载的原生程序、离线工具与注册表源码。

下表列出实际运行的用例。结果只适用于列出的输入。完整范围及待验证条款见[兼容性记录](COMPATIBILITY.md)。

| 条款 | 复验数据 | 对照工具 | 结果 |
|---|---|---|---|
| Table Schema / Data Resource · format、path | 紧凑日期、Unicode 日期文字、包内点段与连续斜杠、外置描述符及导出读回 | Frictionless | 通过 |
| Table Schema · foreignKeys | IANA 423 条时区与国家关系，以及追加的无效代码 | Frictionless | 通过 |
| Table Schema · types / constraints | 发货记录及非法日期、数量和外键 | Frictionless | 通过 |
| Table Schema · primaryKey | 复合主键调换字段顺序、合法及重复元组 | Frictionless | 通过 |
| Table Schema · foreignKeys | JSON 外键指向第二片 CSV，再注入重复键 | Frictionless | 通过 |
| Table Schema · enum | paid 与 void | Frictionless | 通过 |
| Table Schema · maxLength | IANA tzdb 的 312 行和 34 个超长值 | Frictionless | 通过 |
| Table Schema · datetime | 时区偏移含秒、小数秒及非法输入 | Python strptime / Frictionless | 通过 |
| Table Schema · date constraints | 自定义日期格式 + ISO 上下限（相等/越界/无效） | Python datetime / MoonFriction（Frictionless 5.21.0 抛 TypeError） | 通过 |
| Table Schema · pattern | XML 字符类、Unicode 字母等五组正反例 | xmllint | 通过 |
| Data Resource · path safety | 隐藏目录、隐藏文件、./、POSIX 冒号、URI/盘符 | Data Resource v1 / Frictionless 5.21.0 与本地路径保护 | 通过 |
| Data Package · resources | 本地分片、内嵌数据、远程位置导出读回 | Frictionless | 通过 |
| Data Package · profile | 内置表格 profile、缺 schema 和非法行 | Frictionless | 通过 |
| Data Package · custom profiles | 包和资源的扩展字段及导出 | jsonschema | 通过 |
| CSV Dialect / Data Package · sources | 测站多行备注和来源邮箱正反例 | Frictionless / jsonschema | 通过 |

## 单值和边界对照

| 类型 | 原始值 | 限制 | MoonFriction | xmllint |
|---|---|---|---|---|
| number | `.5` | `类型` | 接受 | 接受 |
| number | `5.` | `类型` | 接受 | 接受 |
| number | `+.5` | `类型` | 接受 | 接受 |
| number | `-.5` | `类型` | 接受 | 接受 |
| number | `.` | `类型` | 拒绝 | 拒绝 |
| number | `+.` | `类型` | 拒绝 | 拒绝 |
| number | `-.` | `类型` | 拒绝 | 拒绝 |
| number | `5..` | `类型` | 拒绝 | 拒绝 |
| year | `2024Z` | `类型` | 接受 | 接受 |
| year | `2024+14:00` | `类型` | 接受 | 接受 |
| year | `2024-14:00` | `类型` | 接受 | 接受 |
| year | `2024+14:01` | `类型` | 拒绝 | 拒绝 |
| year | `2024-00:00` | `minimum 2024Z` | 接受 | 接受 |
| year | `2024+02:00` | `minimum 2024Z` | 拒绝 | 接受 |
| year | `2024-02:00` | `maximum 2024Z` | 拒绝 | 接受 |
| year | `2024` | `minimum 2024Z` | 拒绝 | 拒绝 |
| year | `2025` | `minimum 2024Z` | 接受 | 接受 |
| yearmonth | `2024-06Z` | `类型` | 接受 | 接受 |
| yearmonth | `2024-06+14:00` | `类型` | 接受 | 接受 |
| yearmonth | `2024-06-14:00` | `类型` | 接受 | 接受 |
| yearmonth | `2024-06+14:01` | `类型` | 拒绝 | 拒绝 |
| yearmonth | `2024-06-00:00` | `minimum 2024-06Z` | 接受 | 接受 |
| yearmonth | `2024-06+02:00` | `minimum 2024-06Z` | 拒绝 | 接受 |
| yearmonth | `2024-06-02:00` | `maximum 2024-06Z` | 拒绝 | 接受 |
| yearmonth | `2024-06` | `minimum 2024-06Z` | 拒绝 | 拒绝 |
| yearmonth | `2024-07` | `minimum 2024-06Z` | 接受 | 接受 |

带时区年月按周期起点比较。对同一周期的 +02:00 下限及 -02:00 上限，MoonFriction 与 Python UTC 起点计算一致，xmllint 的原生年月 facet 在 `year` 和 `yearmonth` 上共返回四个不同结果。

## 字符串 pattern 的整值匹配

[Table Schema v1](https://specs.frictionlessdata.io/table-schema/#constraints) 要求 `pattern` 遵循 [XML Schema 1.0 附录 F](https://www.w3.org/TR/xmlschema-2/#regexs)。整值匹配隐含首尾边界。字符类外的 `^` 和 `$` 表示字符本身。`[^$]` 排除美元符。规则 [24] 允许 `\^`，不允许 `\$`。

以下 41 例逐项对照 xmllint、Node CLI 和 Python Frictionless 5.21.0。XSD 列要求 `validate` 默认、`--strict`、`validate-stream` 以及 `validate --reference-frictionless --pattern-mode xsd` 均符合规范预期。模式无效时 CLI 报 `descriptor`（`row=0`），值不匹配时报 `pattern`（数据行 `row=1`）。

另用正例、反例和 `\q` 探测 xmllint 的 `\$` 扩展。libxml2 2.9.13 将含 `\$` 的四例判为模式无效，2.15.2 按字面美元符匹配这四例。脚本分别校验模式无效（退出 5）、不匹配（退出 3）和匹配（退出 0）。其余用例要求 xmllint 与 XSD 列一致。

Python 列记录 Frictionless 对同一数据包的实测结果，脚本逐项核对预期值和错误行号。每例都要求 `validate --reference-frictionless` 和 `validate --pattern-mode python` 与这一列一致。例如 `A^B` 和 `A$B` 中的锚点不能匹配内部字符，`a+?` 是合法的惰性量词，`\w` 包含下划线。本表仅比较列出的通用模式。XML 字符类减法与 Unicode 区块（如 `\p{IsGreek}`）采用 XSD 语义，上表的五组正反例以 xmllint 作对照。

| pattern | 输入 | XSD / 默认 / strict / 流式 | --reference-frictionless / python 模式 | Python Frictionless |
|---|---|---|---|---|
| `AB` | `AB` | 接受 | 接受 | 接受 |
| `AB` | `AB1` | 不匹配 | 不匹配 | 不匹配 |
| `^AB$` | `AB` | 不匹配 | 接受 | 接受 |
| `^AB$` | `^AB$` | 接受 | 不匹配 | 不匹配 |
| `^AB` | `^AB` | 接受 | 不匹配 | 不匹配 |
| `AB$` | `AB$` | 接受 | 不匹配 | 不匹配 |
| `^[0-9]{2}$` | `^32$` | 接受 | 不匹配 | 不匹配 |
| `^[0-9]{2}$` | `32` | 不匹配 | 接受 | 接受 |
| `A^B` | `A^B` | 接受 | 不匹配 | 不匹配 |
| `A$B` | `A$B` | 接受 | 不匹配 | 不匹配 |
| `^AB` | `AB` | 不匹配 | 接受 | 接受 |
| `AB$` | `AB` | 不匹配 | 接受 | 接受 |
| `^ABC$` | `ABC` | 不匹配 | 接受 | 接受 |
| `^ABC$` | `^ABC$` | 接受 | 不匹配 | 不匹配 |
| `^` | `^` | 接受 | 不匹配 | 不匹配 |
| `$` | `$` | 接受 | 不匹配 | 不匹配 |
| `\^AB$` | `^AB$` | 接受 | 不匹配 | 不匹配 |
| `\^AB$` | `^AB` | 不匹配 | 接受 | 接受 |
| `\\$` | `\$` | 接受 | 不匹配 | 不匹配 |
| `\\$` | `\` | 不匹配 | 接受 | 接受 |
| `^(AB\|CD)$` | `^CD$` | 接受 | 不匹配 | 不匹配 |
| `^(AB\|CD)$` | `CD` | 不匹配 | 接受 | 接受 |
| `\(\^$\)` | `(^$)` | 接受 | 不匹配 | 不匹配 |
| `\(\^$\)` | `()` | 不匹配 | 不匹配 | 不匹配 |
| `[\^$]+` | `^$` | 接受 | 接受 | 接受 |
| `[$^]+` | `$^` | 接受 | 接受 | 接受 |
| `[$^]+` | `AB` | 不匹配 | 不匹配 | 不匹配 |
| `[^$]+` | `^AB` | 接受 | 接受 | 接受 |
| `[^$]+` | `AB$` | 不匹配 | 不匹配 | 不匹配 |
| `\$` | `$` | 模式无效 | 接受 | 接受 |
| `\$` | `X` | 模式无效 | 不匹配 | 不匹配 |
| `\^AB\$` | `^AB$` | 模式无效 | 接受 | 接受 |
| `[\$]` | `$` | 模式无效 | 接受 | 接受 |
| `a+?` | `a` | 模式无效 | 接受 | 接受 |
| `a{1,2}?` | `a` | 模式无效 | 接受 | 接受 |
| `(ab\|c){1,257}` | `abc` | 接受 | 接受 | 接受 |
| `(ab\|c){1,257}` | `abcd` | 不匹配 | 不匹配 | 不匹配 |
| `[-ab]+` | `a-b` | 接受 | 接受 | 接受 |
| `[ab-]+` | `-c` | 不匹配 | 不匹配 | 不匹配 |
| `\w+` | `_` | 不匹配 | 接受 | 接受 |
| `\w+` | `$` | 接受 | 不匹配 | 不匹配 |

## 复验说明

Frictionless 5.21.0 在自定义日期格式配 ISO 约束值时抛 `TypeError`（`datetime.date` 与 `None` 比较）。该组合以 Python `datetime.date` 和 MoonFriction 自身的上/下界断言为独立判据。[v1 路径](https://specs.frictionlessdata.io/data-resource/#url-or-path)允许包内普通隐藏目录。实测 .hidden/data.csv 与 Frictionless 5.21.0 一致。保留敏感路径及包外链接保护。

在仓库根目录执行 `bash scripts/build.sh` 后运行 `python scripts/conformance.py` 可重新生成；`--check` 校验仓库中的报告。运行需要 xmllint 和参考测试的 Python 依赖。 [用例生成器](../scripts/conformance.py) · [交换测试](../scripts/test_reference.py)

[Table Schema v1](https://specs.frictionlessdata.io/table-schema/) · [Data Package v1](https://specs.frictionlessdata.io/data-package/) · [XML Schema 1.0](https://www.w3.org/TR/xmlschema-2/)
