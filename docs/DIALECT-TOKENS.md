# 读取多字符分隔符和自定义记录终止符

一份仪器导出文件用 `||` 分列、`<E>` 分隔记录。备注里也可能出现这两段文字，甚至包含真实换行。下例在同一份源文件上先检查字段，再输出可交给普通 CSV 工具的副本。从仓库根目录执行。

```sh
sh scripts/build.sh
d=$(mktemp -d)
printf '%s' '{"delimiter":"||","lineTerminator":"<E>","doubleQuote":true}' > "$d/dialect.json"
printf '%s' '{"fields":[{"name":"id","type":"integer"},{"name":"note"}]}' > "$d/schema.json"
printf '%s' 'id||note<E>1||"A||B<E>""茶"""<E>2||two
lines<E>' > "$d/raw.csv"
node scripts/cli.mjs validate-stream "$d/schema.json" "$d/raw.csv" --dialect "$d/dialect.json"
node scripts/cli.mjs csv normalize "$d/raw.csv" "$d/standard.csv" --dialect "$d/dialect.json"
cat "$d/standard.csv"
```

校验通过时有 2 行数据。第一条备注的值是 `A||B<E>"茶"`。第二条备注在 `two` 和 `lines` 之间保留换行，跨原文件物理第 1–2 行。规范化副本使用逗号、成对双引号和 CRLF。若需原样移交文件，把方言对象放入资源的 `dialect`，或用包内相对路径引用方言文件，再运行 `export`。

## 规范、参考实现与限制

[Frictionless v1 CSV Dialect 1.2 正文](https://specs.frictionlessdata.io/csv-dialect/#specification)将 `delimiter` 和 `lineTerminator` 都定义为字符序列，默认值分别为逗号和 CRLF。[配套 JSON Schema](https://specs.frictionlessdata.io/schemas/csv-dialect.json)中两项类型均为字符串。正文给出缺省读法，Schema 的 required 还列出 `delimiter` 和 `doubleQuote`。上例同时写明这两项。

| 输入 | MoonFriction 的读取行为 |
|---|---|
| 未声明终止符，或显式 LF、CRLF | 延续旧版宽松读法，CR、LF、CRLF 均可分行。这项兼容策略允许混用换行，不检查文件是否严格统一为所声明的换行格式。 |
| 显式 CR、`<E>`、两个连续 LF 等其他终止符 | 仅完整序列结束记录。单独出现的其他换行保留为字段内容。最后一条记录可省略终止符。 |
| 引号、转义和注释 | 引号内的分隔符和终止符都是内容。转义符只保护后一个字符。注释从记录首字符匹配到完整终止符。未闭合引号、末尾孤立转义、闭引号后的无效内容都报错。 |
| 物理位置 | CR、LF 各计一次，CRLF 合计一次。多个记录可以位于同一物理行。跨行终止符所占物理行计入前一条记录。 |
| 分块和索引 | 匹配到一半的序列跨块保留。索引允许增量追加还需满足原有的文件指纹、编码和末字节 LF 等要求。末尾 LF 若仍在字段或未结束的注释内，更新会重读该分片。 |

下列限制由本项目设置，规范没有规定这些长度和冲突策略。

- 分隔符和终止符必须非空，各最多 256 个 UTF-16 码元，以限制跨块预读和逐位置匹配的成本。两者不得相同或互为前缀，可以共享部分前缀，如 `<c>` 与 `<r>`。
- 分隔符不能包含 CR 或 LF。两种序列均不能含 BOM、当前引号或转义符。使用新方言时，两者也不能以注释符开头，启用 `skipInitialSpace` 后不能以空格开头。引号、注释符、转义符各占一个 UTF-16 码元。
- 支持解析方言的入口包括包校验和导出、外存校验、索引、流式校验、`schema impact`、`csv normalize` 和校验 Action。仅改分隔符时，`validate-stream` 也可传 `--delimiter '||'`。只接收默认 CSV 的命令可先使用规范化副本。
- MoonBit 使用 `parse_tabular_csv_settings` 或 `descriptor.csv_settings`，再调用 `settings.decode(name, text)`。查看完整分隔符请用 `settings.delimiter`。通用换行模式下 `settings.line_terminator` 为 `None`。当原有的 `CsvDialect` 无法表示分隔序列时，`settings.dialect.supported()` 返回 `false`，`descriptor.csv_dialect` 返回错误。
- MoonBit 分块读取可创建 `CsvRecordReader::new(settings)`。每次调用 `reader.read(text, emit)`，最后调用 `reader.read("", emit, eof=true)`。宿主先解码并去除一次文件签名。回调接收完整的字段数组与物理起止行，表头也会送入回调。回调返回 `false` 会终止读取。出错时查看 `reader.first_line` 和 `reader.line`。

## 独立复验

```sh
node scripts/test_csv_parity.mjs
python3 scripts/test_dialect_tokens.py
```

第二个命令需要安装 Ruby 和 csv 库。[复验程序](../scripts/test_dialect_tokens.py)用 [Ruby CSV](https://ruby-doc.org/stdlib-2.6.10/libdoc/csv/rdoc/CSV.html) 写出并重新读回七种组合。为保护字段中的自定义终止符，写出时一律加引号。每种组合分别检查正常文件和尾部未闭合引号，按 1、2、7、65,536 字节分块，共 56 次。MoonFriction 规范化后由 Python csv 逐格核对。包测试还用组合外键对照另一份独立写出的表，将一个字符改错，普通和外存校验都应报告逻辑第 4 行、物理第 1–4 行。

安装 `scripts/requirements-reference.txt` 后加 `--reference` 可复查参考工具差异。本地用 Ruby CSV 3.0.9 通过上述交换。Python Frictionless 5.21.0 的 [CsvControl](https://framework.frictionlessdata.io/docs/formats/csv.html) 配置 `||` 时读取报错，配置 `<E>` 时把它当作字段内容。[Python csv 读取规则](https://docs.python.org/3/library/csv.html#csv.Dialect.lineterminator)也说明读取器忽略自定义行终止符。跨工具交付时建议同时提供规范化副本。

另加 `--baseline-cli /path/to/v0.44.0/scripts/cli.mjs` 可复验已编译的旧版。旧版对单独使用 `||` 或单独使用 `<E>` 的两个包均报告方言不支持。新版读取相同文件通过。旧版用省略终止符、显式 LF、显式 CRLF 三种设置创建的索引均可复用，未改动时重新解析 0 行。更改目标方言仍须重建索引。
