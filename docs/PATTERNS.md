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
- 仍接受 XML 字符类减法与 Unicode 属性等原有扩展。Python 模式的已知区块名允许大小写与常见分隔符变化。未知区块拒绝。XML Schema 读法对可辨认的非标准拼写给出规范名建议。这些扩展不能当成 Python 工具的支持证据。
- 未支持的前后瞻、反向引用、词边界、内联标志、占有式量词等会在解析规则时报告错误。分组与字符类各限 64 层，展开预算 65,536 单元。语法错误、越界和不匹配不会触发自动放宽。两种模式都不承诺完整模拟其他引擎的所有版本。

## 独立验证

构建 JS，使用 Python 3.12 安装 `scripts/requirements-reference.txt`，把命令中的路径替换为已解压的程序。

```sh
python3.12 scripts/test_pattern_interop.py --binary ./moonfriction --output patterns.json
python3.12 scripts/test_portable_patterns.py --binary ./moonfriction --output portable-patterns.json
python3.12 scripts/conformance.py --check
```

第一项用真实 Frictionless 读取 CSV 包，逐项比较值通过、值不匹配与描述符错误，参考端正则异常单列。第二项逐一重放 21 个会在原始 Python 规则上报错的输入。确认区块名后，9 个有效包能导出并读回，6 个数据值不匹配，6 个描述符无效。再向已导出的七字段样例分别注入 14 个错误。Python 专用副本应拒绝全部错误，保留共享副本的两条 LF 差异作为对照。第三项需要 xmllint，检查 XML 读法及引擎差异。详见[对照记录](CONFORMANCE.md)。
