# 用两种 CSV 写法交换同一份音乐目录

曲名可以包含双引号、分隔符和反斜杠。导入方即使读到了正确的行数，也可能把曲名里的字符读错。本例让一份目录用成对引号表示字面引号，另一份用反斜杠转义。MoonFriction 按曲目编号和完整曲名逐条核对两份目录，再检查曲目所属的专辑。

## 先读三条记录

```sh
sh scripts/build.sh
node scripts/cli.mjs validate examples/escaped-csv/datapackage.json
python3 scripts/test_csv_escape.py
```

第一个命令行示例返回 `ok: true`，共 3 条记录。打开测站文件可看到第二条记录横跨物理第 3–4 行。Python 对照程序逐个字段检查读回值，并用 1、2、7、65,536 字节的块重复读取同一批输入。[示例数据](../examples/escaped-csv/readings.csv) · [独立对照程序](../scripts/test_csv_escape.py)

## 用 SQLite 核对全部曲目

从仓库根目录执行以下命令。数据库约 1 MiB，复验程序先校验 SHA-256，再以只读模式打开源文件。改动发生在临时数据中。[Chinook v1.4.5 原始发布](https://github.com/lerocha/chinook-database/releases/tag/v1.4.5)

```sh
curl -fL https://raw.githubusercontent.com/lerocha/chinook-database/4a944a942426e1f3263fe539155fb7ef92b04b4a/ChinookDatabase/DataSources/Chinook_Sqlite.sqlite -o Chinook.sqlite
python3 scripts/test_chinook_exchange.py Chinook.sqlite
```

1. 导出 347 个专辑编号、3,503 个曲目编号与原始曲名，以及 3,503 行待导入记录。原始曲名中有 20 个含双引号，124 个含逗号，4 个含反斜杠。Python 首先把待导入文件读回，与 SQLite 逐格比较。
2. 对照目录使用普通 CSV。待导入表使用 Python 的 `QUOTE_NONE`、反斜杠转义与 CRLF。数据包的两条外键分别指向曲目目录的组合键和专辑表的编号。批量和外存校验均返回零条错误。
3. 在临时表中去掉 125 号曲名的引号，再给 3435 号曲名追加换行和文本，并把它的专辑编号改为不存在的值。SQLite 用两次反连接独立算出错误，Python 从原始文件确定每条记录的物理行。两个 MoonFriction 入口均须逐条匹配下表。

| 曲目编号 | 错误字段 | 逻辑记录 | CSV 物理行 |
|---|---|---:|---|
| 125 | 曲目编号、曲名 | 125 | 126 |
| 3435 | 曲目编号、曲名 | 3435 | 3436–3437 |
| 3435 | 专辑编号 | 3435 | 3436–3437 |

在同一数据库和描述符上，0.24.0 会在读取曲目前返回 `unsupported`。0.25.0 的 Linux CI 下载指定提交的原始数据库，运行上述对照并保存 `chinook-exchange.json`。Chinook 是公开示例数据库，本实验验证文件交换能力。[复验程序](../scripts/test_chinook_exchange.py)

## 能复现一次真实漏行的回归

同一段 CSV 同时交给批量入口和逐字符喂入的流式入口。固定种子 888 生成 12,000 个短输入，混合引号、转义符、注释、Unicode 和三种行结束形式。两端必须在成功状态、完整性、成功记录数和错误位置上达成一致。

这个检查发现了 11 个不一致的输入。例如，移除位于单独 CR 和空白 LF 记录之间的注释，旧的批量解析会把两端拼成一个 CRLF，漏掉一行。仓库既保留最小复现，也在 Linux CI 重跑完整序列。修复后的差异数为零。

```sh
node scripts/test_csv_framing.mjs --full
```

[差分检查](../scripts/test_csv_framing.mjs) · [最小回归](../src/core/csv_escape_wbtest.mbt)

## 输入契约

- `escapeChar` 消耗后续一个字符。引号、分隔符、转义符本身和换行都能作为字段内容。若文件在转义符处结束，校验报告 CSV 语法错误及所在行。
- `doubleQuote` 默认开启。关闭后，相邻的两个引号不再代表一个字面引号。显式提供 `escapeChar` 时沿用默认双引号，显式同时设置 `quoteChar` 和 `escapeChar` 会返回方言错误。Python 自身允许更宽的选项组合。[CSV Dialect 1.2](https://specs.frictionlessdata.io/csv-dialect/) · [Python CSV 方言](https://docs.python.org/3/library/csv.html#dialects-and-formatting-parameters)
- 关闭 `doubleQuote` 并以反斜杠转义时，字段末尾的一个反斜杠和一个字面引号建议分别转义，最后五个字节为 `5C 5C 5C 22 22`。兼容旧写入器的 `5C 5C 22 22` 结尾，两者都读回同一对字符。这项兼容只在引号包围的字段中生效，要求成对的转义符后恰好有两个引号，再接分隔符、记录结束或文件结束。普通连续引号、闭引号后多余文字仍会报错。安装 `scripts/requirements-reference.txt` 的依赖后，运行 `python3 scripts/test_csv_escape.py --reference` 可用 Frictionless 核对两种编码的主外键关系。
- 引号和转义状态会一直保留到下一块，原文件的物理行范围用于诊断。增量索引还要确认上次文件结束在完整记录边界。若末尾换行属于字段内容，追加时会重新解析受影响的分片。[增量索引](INDEX-SNAPSHOTS.md)
- 此用法适用于 MoonBit 库、支持方言描述符的包校验和命令行。独立库调用可先用 `parse_tabular_csv_settings` 读取设置，再用 `settings.decode(name, text)` 读取物理表头和行。网页试验台仍使用默认 CSV。多字符分隔符和自定义记录终止符见[方言示例与跨工具复验](DIALECT-TOKENS.md)。[完整边界](COMPATIBILITY.md)
