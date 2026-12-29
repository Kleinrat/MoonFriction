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

Native 的 `validate`、`validate-schema`（含 `--external`）和 Node 的 `validate`、`validate-external` 支持上述正则选项。Node 的 `validate-stream` 默认采用严格的 XML Schema 读法，也能显式选择正则。模式由调用方决定，文件不能自行切换。Python 读法只用于校验，导出前需确认规则可按标准重新读取。

在 MoonBit 中导入 `Kleinrat/frictionless/src/core`，示例保留严格字段检查。

```moonbit
let policy = @core.FieldPolicy::StrictV1.with_patterns(@core.PatternMode::Python)
let schema = policy.parse_table_schema(schema_text)
```

提取默认模式的告警时，使用 `@core.FieldPolicy::Frictionless5.parse_table_schema` 并向 `validate` 传入 `warnings=@core.ImportWarnings::new()` 创建的收集器。总数独立于错误上限，最多保留 100 个样例。缺失值按 `required` 处理。

## 迁移边界

- XML Schema 全值匹配，普通位置的 `^` 和 `$` 是字面字符。Python 模式对应 Frictionless 5.21.0 的 `re.compile("^" + pattern + "$").match(value)`，末尾单个换行、顶层分支都会影响结果。写 `(AB|CD)` 可避免 `AB|CD` 意外匹配 `AB1`。
- XML Schema 的 `\s` 只包含空格、制表符、回车和换行。Python 模式的 `\w`、`\d`、`\s` 及其反集使用 CPython 3.12 的 Unicode 15.0 语义。金额前缀可写 `[$]`。显式 Python 模式还支持 `\$`、常用转义、非捕获组和惰性量词。
- 仍接受 XML 字符类减法与 Unicode 属性等原有扩展。Python 模式的已知区块名允许大小写与常见分隔符变化。未知区块拒绝。XML Schema 读法对可辨认的非标准拼写给出规范名建议。这些扩展不能当成 Python 工具的支持证据。
- 未支持的前后瞻、反向引用、词边界、内联标志、占有式量词等会在解析规则时报告错误。分组与字符类各限 64 层，展开预算 65,536 单元。语法错误、越界和不匹配不会触发自动放宽。两种模式都不承诺完整模拟其他引擎的所有版本。

## 独立验证

构建 JS，使用 Python 3.12 安装 `scripts/requirements-reference.txt`，把命令中的路径替换为已解压的程序。

```sh
python3.12 scripts/test_pattern_interop.py --binary ./moonfriction --output patterns.json
python3.12 scripts/conformance.py --check
```

第一项用真实 Frictionless 读取 CSV 包，逐项比较值通过、值不匹配与描述符错误，参考端正则异常单列。第二项需要 xmllint，检查 XML 读法及引擎差异。详见[对照记录](CONFORMANCE.md)。
