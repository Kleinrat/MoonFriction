# 订单号为什么被拒绝

上游用 Python 检查订单号，字段规则是 `\w+`。编号 `A_01` 含有下划线。在 [Table Schema v1](https://specs.frictionlessdata.io/table-schema/#constraints) 指定的 [XML Schema 正则](https://www.w3.org/TR/xmlschema-2/#regexs) 中，下划线属于标点，不能通过这条规则。[Python 的字符串规则](https://docs.python.org/3.12/library/re.html) 允许下划线。两边对 `A😀` 的结论恰好相反。

## 用两行 CSV 复现

从仓库根目录运行。样例中第 2 行是 `A_01`，第 3 行是 `订单02`。第一条校验命令预期退出 1，第二条预期退出 0。

```sh
sh scripts/build.sh
node scripts/cli.mjs validate examples/pattern-mode/datapackage.json
node scripts/cli.mjs validate examples/pattern-mode/datapackage.json --pattern-mode python
```

第一条报告 `pattern` 和 `pattern-dialect`，指向字段 `code`、数据行 1、文件第 2 行。第二条通过两行。也可用解压后的原生可执行文件替换 `node scripts/cli.mjs`，样例取自[仓库目录](../examples/pattern-mode)。若合同只允许 ASCII 字母、数字和下划线，直接写 `[A-Za-z0-9_]+` 可消除歧义，但这会拒绝中文编号。

| 需要 | 选择 | 判定方式 |
| --- | --- | --- |
| 检查未知来源的数据包 | 默认 `validate` | XML Schema 决定结果。两种读法均可编译且对该值判定相反时告警，原始值不会进入告警 |
| 使用标准的正则语义 | `--pattern-mode xsd` | 只用 XML Schema。原有 `--strict` 也默认用它 |
| 只切换上游的正则语义 | `--pattern-mode python` | 使用 Frictionless 5.21.0 风格匹配，保持所选年份、日期和 CSV 策略 |
| 同时对齐年份和损坏引号恢复 | `--reference-frictionless` | 默认使用 Python 风格正则，可另加 `--pattern-mode xsd` 覆盖 |

Native 的 `validate`、`validate-schema`（含 `--external`）和 Node 的 `validate`、`validate-external` 支持上述正则选项。Node 的 `validate-stream` 默认采用严格的 XML Schema 读法，也能显式选择正则。模式由调用方决定，文件不能自行切换。选择 Python 读法只影响校验。生成下游副本时，源规则始终按 XML Schema 解释。

在 MoonBit 中导入 `Kleinrat/frictionless/src/core`，示例保留严格字段检查。

```moonbit
let policy = @core.FieldPolicy::StrictV1.with_patterns(@core.PatternMode::Python)
let schema = policy.parse_table_schema(schema_text)
```

提取默认模式的告警时，使用 `@core.FieldPolicy::Frictionless5.parse_table_schema` 并向 `validate` 传入 `warnings=@core.ImportWarnings::new()` 创建的收集器。总数独立于错误上限，最多保留 100 个样例。缺失值按 `required` 处理。

## 把规则交给其他工具

例如用 Unicode 字母校验城市名。以下命令在仓库根目录运行，需要 Node.js 22+ 和 MoonBit。目标目录必须尚不存在。

```sh
sh scripts/build.sh
node scripts/cli.mjs inspect examples/pattern-export/datapackage.json
node scripts/cli.mjs export examples/pattern-export/datapackage.json work/cities-shared --portable-patterns
node scripts/cli.mjs export examples/pattern-export/datapackage.json work/cities-python --python-patterns
node scripts/cli.mjs validate work/cities-python/datapackage.json --pattern-mode python
python3.12 -c 'import frictionless as f; assert f.validate("work/cities-python/datapackage.json").valid'
```

最后一条需要安装下方的 Python 参考依赖。`inspect` 只读描述符和本地引用，`patternChecks` 列出字段能否转写。导出还会校验源数据和转换副本。不合格时按资源、字段及数据行报告，目标目录不写入。

| 接收工具 | Node 的 `export` 选项 | 副本的读法 |
| --- | --- | --- |
| 遵循 Table Schema 的工具 | 无 | 保留原规则。存在正则时提示 Python 兼容风险 |
| 支持整值匹配、缺少属性或差集语法的工具 | `--portable-patterns` | 把字符集合写成显式区间，顶层分支加括号。按 XSD 整值匹配。Frictionless 5 仍可能放过末尾的单个 LF |
| Python Frictionless 5.21.0 | `--python-patterns` | 在转换后的规则末尾加 `\Z`，严格到达字符串末尾。副本只能交给支持 Python 语法的工具。MoonFriction 回读加 `--pattern-mode python` |

两个转换选项互斥。仅针对采用内置 profile 的本地包，可以合用 `--portable-dates`。区块名 `\p{IsBASIC-LATIN}` 默认拒绝，确认含义后可在转换时追加 `--normalize-pattern-blocks`。仅规范化区间完全相同的已知别名，记录在 `patternExport.normalizedBlocks`。未知区块、重复量词及倒置区间继续拒绝。命令不会修改源文件或覆盖目标。原生程序可校验副本，生成副本使用 Node CLI 或 MoonBit 库。

对 JSON 中的 Unicode 标量文本，MoonBit 的 `@core.portable_pattern` 返回整值匹配主体，`@core.python_export_pattern` 返回 Python 专用规则，`@core.canonical_pattern` 只处理区块名。转换以库内的 Unicode 表为准。每条规则的输入、输出各限 65,536 个 UTF-16 单元，转义展开累计最多 65,536 个区间。转换后的描述符最多 16 MiB。结果可能含 JSON 转义的控制符，不可直接嵌入 XML 文本。下游 Python 引擎使用回溯，长输入遇到复杂嵌套量词时可能很慢。

## 迁移边界

- XML Schema 全值匹配，普通位置的 `^` 和 `$` 是字面字符。Python 模式对应 Frictionless 5.21.0 的 `re.compile("^" + pattern + "$").match(value)`，末尾单个换行、顶层分支都会影响结果。写 `(AB|CD)` 可避免 `AB|CD` 意外匹配 `AB1`。
- XML Schema 的 `\s` 只包含空格、制表符、回车和换行。Python 模式的 `\w`、`\d`、`\s` 及其反集使用 CPython 3.12 的 Unicode 15.0 语义。金额前缀可写 `[$]`。显式 Python 模式还支持 `\$`、常用转义、非捕获组和惰性量词。
- Python 模式优先使用 Python 的字符类边界。对 Python 无法编译的部分 XML 差集和 Unicode 属性，仍保留旧版扩展。已知区块名允许大小写与常见分隔符变化。未知区块拒绝。标准模式对可辨认的非标准拼写给出规范名建议。参考端抛出异常时没有可比较的通过或拒绝结论。

## 商品编号为什么在下游变了

编号规则是 `[A-Z-[IO]]{2}\d{2}`。XML Schema 从 A 到 Z 中排除 I 和 O，取两个字母和两位数字。Python 3.12 在第一个 `]` 结束字符类，把第二个 `]` 当成要重复两次的字符。两边都能编译原文。

| 编号 | 默认及 XSD | Python 读原文 | Python 读转换副本 |
| --- | --- | --- | --- |
| `AB05` | 通过 | 拒绝 | 通过 |
| `IO05` | 拒绝 | 拒绝 | 拒绝 |
| `A]]05` | 拒绝 | 通过 | 拒绝 |

默认导入只在实际值结论相反时报告 `pattern-dialect`，附资源名、字段、数据行与可用的 CSV 物理行。只看描述符时，`inspect` 对含 `-[` 的规则提示人工复核。这个字符序列也可能是字面文本。要传递原合同请用 `--python-patterns` 导出新副本。若合同原本就按 Python 写，校验时选 `--pattern-mode python`。两种操作的目的不同。

## 大计数和深层分组

订单号规则 `[0-9]{1,100000}` 允许 `1234`，拒绝 `12B` 和 100,001 位数字。旧版把上限当作要展开的份数，连很短的合法值也可能在读取描述符时被拒绝。现在常规规则仍走原生 MoonBit 正则。展开超过预算或分组深度超过 64 的常规表达式改由显式栈解释，同一模式重新解析整条规则，语法错误依然报错。嵌套字符类减法也用显式栈。

单字符重复按实际输入扫描，连续可达的位置合并为区间。组合表达式的必选部分按次数推进，进入可选部分后只传播新增位置。长度按 Unicode 标量计算，一个表情符号可占两个 UTF-16 单元。`(x{256}){257}` 必须恰好匹配 65,792 个 x，少一个或多一个都不行。

- 计数路径的次数上限为 2,147,483,647，规则最多 65,536 个 UTF-16 单元和累计 65,536 个字符区间。单个输入限 1,048,576 个 UTF-16 单元，每次匹配有 200 万工作量预算。复杂嵌套仍可能达到预算。编译结果请调用 `matches`，旧字段 `matcher` 无法表示计数解释器和有序解释器的规则。
- 默认导入对三个 Unicode 代理区块名采用[兼容投影](W3C-PATTERNS.md#为什么会有不同结果)。正集不匹配任何标量，补集可匹配任一标量。严格和显式 XSD 拒绝这三个名称。`Cs` 类别仍拒绝。
- 转换规则仍受输出预算限制。导入深层规则成功也不能保证其他工具能编译转换副本。

## Python 模式的执行边界

| 应用 | 规则 | 通过 | 拒绝 |
| --- | --- | --- | --- |
| 限定三位 | `(?=.{3}$)[A-Z0-9]+` | `A12` | `A123` |
| 排除占位符 | `(?!000)[0-9]{3}` | `012` | `000` |
| 重复部门代码 | `([A-Z]{2})-\1` | `AB-AB` | `AB-AC` |
| 只忽略前缀大小写 | `(?i:ab)-X` | `aB-X` | `AB-x` |
| Unicode 词边界 | `ABC\b.` | `ABC!` | `ABC中` |
| 占有式量词 | `a++b` | `aab` | `aa` |

常规规则沿用 MoonBit 正则。需要捕获或匹配顺序时，MoonBit 解释器用显式栈记录备选位置、捕获撤销点和前瞻边界。`a+a` 在 `aaa` 上能回退一个字符，`a++a` 会直接失败。编号反向引用为 1 到 99，三位八进制转义优先。支持局部 `(?i:...)` 和 `(?-i:...)`、`\b` 和 `\B`。按 CPython 3.12 的语义，`\B` 不匹配空串。0.46.1 增加以下写法。

| 规则 | 作用 |
| --- | --- |
| `(?P<id>[A-Z]{2})-(?P=id)` | 接受 `AB-AB`，拒绝 `AB-CD`。组名也可用中文 |
| `[A-Z]{2}(?<!AB)[0-9]` | 定宽负后顾拒绝 `AB1`，允许 `AC2`。正后顾写成 `(?<=AB)` |
| `(?P<a>A)?(?(a)B\|C)` | 取决于捕获是否参与，接受 `AB` 或 `C`，条件也可用组号 |
| `(?>A\|AB)C` | 一旦原子组选择 A 就不回到另一分支，接受 `AC`，拒绝 `ABC` |

支持局部 `i/s/m/a/u/x` 标志和允许的组合。可变宽度后顾、全局标志、字符串上的 `L` 不支持。Python 特有语法需显式选择对应模式。

- 导入阶段的语法错误、未支持语法、展开超限均为 `descriptor`，第 0 行，消息说明原因。需要有序执行的 Python 规则仍限嵌套 64 层和展开预算 65,536。这类规则另限 65,536 个 UTF-16 单元和累计 65,536 个字符区间。
- 每次解释执行限 1,048,576 个 UTF-16 单元、200 万步、65,536 个备选位置和 65,536 条捕获撤销记录。超限返回 `pattern-limit`，包含字段和行号。该行没有匹配结论，校验失败。正常不匹配返回 `pattern`。不会因出错而换用另一种模式重试。
- 对直接编译的规则，使用 `compiled.matches(value)` 获取 `Result[Bool, String]`。旧版 `.matcher` 只能表达常规规则，对需要解释器的新规则一律不匹配。表和数据包入口自动使用完整的判定方法。

## 独立验证

构建 JS，使用 Python 3.12 安装 `scripts/requirements-reference.txt`，把命令中的路径替换为已解压的程序。

```sh
python3.12 scripts/test_pattern_interop.py --binary ./moonfriction --output patterns.json
python3.12 scripts/test_portable_patterns.py --binary ./moonfriction --output portable-patterns.json
python3.12 scripts/conformance.py --check
python3.12 scripts/check_python_case.py
python3.12 scripts/test_business_patterns.py --binary ./moonfriction --output business-patterns.json
```

第一项用真实 Frictionless 读取 CSV 包，逐项比较值通过、值不匹配与描述符错误，参考端正则异常单列。第二项逐一重放 21 个会在原始 Python 规则上报错的输入。确认区块名后，9 个有效包能导出并读回，6 个数据值不匹配，6 个描述符无效。再向已导出的七字段样例分别注入 14 个错误。Python 专用副本应拒绝全部错误，保留共享副本的两条 LF 差异作为对照。第三项需要 xmllint，检查 XML 读法及引擎差异。详见[对照记录](CONFORMANCE.md)。

第四项验证 Unicode 大小写等价类。第五项逐行比对 14 个包的 55 个值、告警与退出码，再独立检查 8 个导出值。使用真实 Frictionless 5.21.0、解压后的原生程序和 Node CLI。上述测试只代表这些输入及固定参考版本。

附加复验先安装 `python3.12 -m pip install xmlschema==4.2.0 elementpath==5.1.4`，再运行 `python3.12 scripts/test_pattern_limits.py --binary ./moonfriction --output pattern-limits.json`。两种命令行入口在五种读法下核对 28 包、97 个单元格的错误、告警、行号和文件不变性。另见[W3C 选集与排除清单](W3C-PATTERNS.md)。
