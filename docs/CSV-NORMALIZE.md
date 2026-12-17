# 一份 CSV 换了导入工具，曲名还对吗？

Chinook 曲库的第 56 首歌叫 `Love, Hate, Love`，专辑编号是 `7`。把曲目表导出为反斜杠转义的 CSV，再交给 SQLite 自带的 CSV 导入器，行数仍是 3,503。曲名里的逗号却被当成了分列符。下面的任务先用三条可手工核对的记录演示，再用 SQL 检查整份曲库。[数据来源](https://github.com/lerocha/chinook-database/releases/tag/v1.4.5)

## 从一条备注开始

在仓库根目录运行，需要 MoonBit、Node.js 22 或更新版本和 Python 3。打开原文件，找到 `S02`。它的备注占两行，既有竖线，也有一对字面双引号。[原始测站文件](../examples/escaped-csv/readings.csv) · [输入方言](../examples/escaped-csv/dialect.json)

```sh
sh scripts/build.sh
python3 examples/escaped-csv/readback.py
```

程序先用 Python 按来源方言读原始文件，然后调用 MoonFriction 写出新文件，再用 Python 默认 CSV 设置读回。它比较含表头的全部 12 个字段，并打印北站记录。第二行备注应保留实际换行和双引号。想查看交给同事的文件，可指定一个新的文件名。

```sh
node scripts/cli.mjs csv normalize examples/escaped-csv/readings.csv portable.csv --dialect examples/escaped-csv/dialect.json
sqlite3 :memory: '.import --csv portable.csv readings' "SELECT station, COUNT(*) FROM readings GROUP BY station;"
```

SQLite 应报告东站 1 条、北站 2 条。命令输出中的 `records` 包含原有表头，`rows` 只数数据行，`columns` 是每条记录的字段数。本例分别为 4、3、3。

## 用公开原始数据库判定对错

安装 SQLite 命令行工具，下载下面固定提交中的数据库，再运行对照。程序校验源库的 SHA-256，以只读方式打开，在临时目录制作两份 CSV，并用同一个 `.import --csv` 命令分别导入。SQL 按源库顺序逐行比较编号、曲名和专辑三个文本值，同时检查缺行和多行。[Python 与 SQL 复验程序](../scripts/test_chinook_normalize.py) · [SQLite 的 CSV 导入说明](https://www.sqlite.org/cli.html#importing_files_as_csv_or_other_formats)

```sh
curl -fL https://raw.githubusercontent.com/lerocha/chinook-database/4a944a942426e1f3263fe539155fb7ef92b04b4a/ChinookDatabase/DataSources/Chinook_Sqlite.sqlite -o Chinook.sqlite
python3 scripts/test_chinook_normalize.py Chinook.sqlite
```

| SQLite 导入的文件 | 导入行数 | 错误曲名 | 错误专辑编号 | 缺行或多行 |
|---|---:|---:|---:|---:|
| 原始反斜杠转义 CSV | 3,503 | 133 | 124 | 0 |
| MoonFriction 转换后的 CSV | 3,503 | 0 | 0 | 0 |

同一条记录可能有两列错误。转换后的 10,509 个文本单元均与源库相符，SQLite 导入时没有警告。用默认方言再次转换，文件逐字节相同。发布附件含原始数据指纹、两次导入结果和转换后的文件指纹。[本版复验附件](https://github.com/Kleinrat/MoonFriction/releases/download/v0.26.0/MoonFriction-0.26.0-csv-evidence.zip)

## 一个能让旧版失败的十字节文件

输入的十六进制是 `EF BB BF EF BB BF 30 30 31 0A`。第一组是 UTF-8 文件签名，第二组是编号的第一个字符 U+FEFF。表格无表头，唯一一列只允许这个字符加 `001`。Python 按 `utf-8-sig` 读取后保留它。0.25.0 的批量校验在第 1 行误报 `enum`，同版流式校验通过。原因是宿主解码和批量 CSV 解析各去掉了一次签名。

0.26.0 的两种入口都通过。新写出器给首字符为 U+FEFF 的首字段加引号，接收方再次解码也能保留它。CI 从固定的 0.25.0 源码编译旧版，要求同一输入确实触发旧错误，再要求新版通过。本地运行以下命令可检查新版；提供编译好的旧 CLI 可同时重放两版。[回归程序](../scripts/test_csv_signature.py) · [旧版源码](https://github.com/Kleinrat/MoonFriction/tree/c2f640916f31ca87d3c07f0f266eaea86bbab12e)

```sh
python3 scripts/test_csv_signature.py
# 可选
python3 scripts/test_csv_signature.py --baseline-cli /path/to/v0.25.0/scripts/cli.mjs
```

固定种子差分检查覆盖了 4,000 个合法输入和 800 个错误输入。Python 生成并独立读回字段，MoonBit 在多种字节分块下转换；错误用例还核对已经写出的有效前缀及出错行。可执行 `python3 scripts/test_normalize_oracle.py --full` 重跑。[独立测试](../scripts/test_normalize_oracle.py)

## 这条命令的交换约定

| 项目 | 约定 |
|---|---|
| 输入 | 一个 UTF-8 本地文件，可附文件签名。可选 `--dialect` 指定源方言，支持的字符和选项见兼容性清单。 |
| 输出 | UTF-8，逗号分隔，记录以 CRLF 结束。字段内的逗号、双引号、CR 或 LF 触发引用；双引号成对写出。 |
| 值与形状 | 逐条保留解码后的文本、顺序和原有表头。前导零、空字段及字面缺失标记均保留。注释和分隔符后空格按输入方言处理。空输入写出零字节；单个空字段写为 `""` 加 CRLF。各条记录必须等宽。 |
| 失败与资源 | 语法或列数错误返回 1，并标出物理起止行。参数、编码或文件错误返回 2。CLI 在同一目录暂存，成功后用硬链接创建目标，已有文件受到保护。目标目录须支持硬链接。所需内存随最长逻辑记录增长。 |
| 适用范围 | 这是单张表的文本交换。字段类型、主外键和其他业务约束由 `validate` 检查。包级 `export` 继续按描述符复制资源。 |

输出采用 RFC 4180 §2 所描述的记录分隔和引用约定，并明确使用 UTF-8。实测覆盖上面的输入方言和消费工具。输入的多字符分隔符及自定义记录终止符见[方言示例与限制](DIALECT-TOKENS.md)。[RFC 4180 §2](https://www.rfc-editor.org/rfc/rfc4180#section-2) · [Frictionless CSV Dialect](https://specs.frictionlessdata.io/csv-dialect/) · [兼容性清单](COMPATIBILITY.md)
