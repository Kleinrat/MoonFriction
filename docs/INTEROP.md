# 导入失败时，先找出哪一步不同

同一份 CSV 可能在本地被拒绝，在另一个工具里可以打开。下表区分格式规则、特定实现行为和本地读取策略。[逐例记录](benchmarks/interop-v1.json)可直接查看原值、对应日期、缩减后的反例和参考版本。更完整的[支持范围](COMPATIBILITY.md)、[已有对照](CONFORMANCE.md)与本页互补。

## 离线复验

在源码根目录运行。需要 Python 3 和 Node.js 24，首次构建需要 MoonBit 和依赖。使用预编译的 `transit-replay.zip` 时可跳过第一行。

```sh
sh scripts/build.sh
python3 scripts/interop_matrix.py
```

默认用 Python 标准库生成日历结果，调用 Node CLI 的 `validate` 和 `validate-external` 检查导入、关联、路径和约束。输出中的 `reference: false` 表示未启用外部包。只有带 `--reference` 的运行会执行两代参考工具读写。单独运行默认命令不会构建或重放旧版。原生程序与 Node 的对照见[五条校验路径](NATIVE-VALIDATION.md#复核一致性与历史失败)。

| 反例 | 旧版 | 现在的结果 |
| --- | --- | --- |
| `%Y年%m月%d日` 和 `2024年02月29日` | 11 月快照在读行前拒绝格式 | 导入后只匹配 2024-02-29 |
| `数据/./观测 A.csv`、`d//data.csv` | 11 月快照拒绝路径 | 读取包目录内原文件 |
| `%Y-%j` 和 `2023-366` | 0.44.4 报类型错误 | Python 的显式年内序号规则得到 2024-01-01 |
| `%f` 和 `4` | 0.44.4 拒绝格式 | 时钟为 00:00:00.400000，差一微秒时外键匹配失败 |

11 月对照取自 [2026-11-30 截止前的最后提交](https://github.com/Kleinrat/MoonFriction/commit/b2f5e1534883ca317d0a9ec5519853f921a5d31a)。根据已知失败类别独立构造输入，没有获得评审原始文件。另用 [0.44.4](https://github.com/Kleinrat/MoonFriction/tree/v0.44.4) 检验本次修复。新旧工具使用同一个描述符及 CSV。

## 一列同时写了月日和年内序号

旧版 0.45.0 的两个 Node 校验入口在读取首行前就拒绝 `%Y-%m-%d (%j)`。现在 `date` 与 `datetime` 按 Python 3.12 的 `strptime` 和 Frictionless 5.21.0 的实测行为解析这些组合。只对显式格式采用以下规则。上面的 16 组历史对照保持原样。

| 格式 | 输入 | 用于约束和外键的值 |
| --- | --- | --- |
| `%Y-%m-%d (%j)` | `2024-02-29 (060)` 或 `2024-03-01 (060)` | 都是 2024-02-29。两个值作为同一列的唯一键会冲突 |
| `%Y-%m-%d (%j)` | `2023-02-29 (060)` | 2023-03-01。月和日分别在取值范围内，最终由年内序号确定日期 |
| `%Y-%m-%d (%j) %H:%M%z` | `2023-12-31 (366) 00:15+0100` | 先得到当地 2024-01-01，再换算成 2023-12-31T23:15:00Z |
| `%j %y年%m月` | `060 24年02月` | 2024-02-29，允许只写部分日历分量 |
| `%Y-%m-%d %U %w` | `2024-02-29 11 5` | 2024-03-22。有星期时按周推算，缺少星期时保留月日 |

显式 `%j` 优先于月日和 `%U`、`%W`。月份 13、日 32、序号 000 或 367，以及计算后超出 0001 至 9999 年的日期仍然报错。没有序号或完整周信息时，`2023-02-29` 仍是无效日期。需要检查月日与序号是否一致时，请分成两列分别解析后再比较。缺少年份时默认使用 1900。遇到无年份的 2 月 29 日时，Python 3.12 先用 1904 计算再恢复 1900，因此 `%m-%d (%j)` 的 `02-29 (060)` 无效，`02-29 (061)` 对应 1900-03-01。建议写明年份。

单独的 ISO 周日期仍要求 `%G`、`%V` 和星期齐全，不能与 `%j` 混用。下表说明兼容导入对两种歧义周格式的处理。

按下文准备 Python 3.12 环境并构建 Node 入口。将 `BIN` 设为原生程序路径，运行[日期组合对照](../scripts/test_calendar_combinations.py)。

```sh
work/interop-env/bin/python scripts/test_calendar_combinations.py --binary "$BIN"
```

## 英文日期和独立时钟

`format: "any"` 的 `date` 允许英文月份、带序数后缀的日期和四位年份一起使用。例如 `10th Jan 1969` 和 `January 10th, 1969` 都匹配 1969-01-10。月份可用全称或三字母缩写。后缀必须与日期相符，11、12、13 都用 `th`。仍按日历检查闰日。

`format: "any"` 的 `time` 允许 1 至 12 点加 `am` 或 `pm`，忽略标记的大小写。可指定分钟、秒和 1 至 6 位小数秒。例子包括 `3:00 am`、`3PM` 和 `12:01:02.5 pm`。这些时间没有时区，`3:00 am` 匹配 `03:00:00`，不会匹配 `03:00:00Z`。带偏移的 ISO 时钟仍用原有规则比较。

这两项只扩展各自的 `any` 入口。Frictionless 5.21.0 也会读取 `11st May 2024` 和 `0 am`，这里保留后缀与小时的检查。0.45.2 的 `datetime any` 同样会将 `10th Jan 1969 9 am` 读成无时区的日期时间。0.45.8 的校验命令在默认 `datetime` 格式下也可保留无时区的 ISO 值，并附上告警。用 `--strict` 可恢复原来的时区要求。参见[字段读值对照](UPSTREAM-V1.md)。

## 按条款查证据

| 官方范围 | 实验与判定依据 | 观察边界 |
| --- | --- | --- |
| [Table Schema 字段及缺失值](https://specs.frictionlessdata.io/table-schema/#field-descriptors) | [数值与缺失值对照](../scripts/test_numeric_exchange.py)和[字段及键](COMPATIBILITY.md#table-schema-v1) | 原始文本、逻辑数值与空字符串各有不同含义 |
| [日期、时间及自定义格式](https://specs.frictionlessdata.io/table-schema/#date-time-datetime) | [Python strptime](https://docs.python.org/3.12/library/datetime.html#strftime-and-strptime-format-codes) 与 Frictionless 的值逐一比较。每个有效值再分别匹配正确键与偏移一天或一微秒的错误键 | 16 组输入，42 对正确与错误引用。显式格式下允许平年第 366 天跨年。默认日期和越界日仍受日历约束 |
| [类型与约束](https://specs.frictionlessdata.io/table-schema/#constraints) | [逐行对照](../scripts/interop_matrix.py)对 Unicode 码点长度、逻辑唯一、枚举、范围、布尔字面量、集合、模式、时长及多行 CSV 确认错误行。另有 [XSD 词法边界](CONFORMANCE.md) | 比较逻辑数据行号，含表头的工具先减一。地理类型见[单独实验](../scripts/test_geo_exchange.py) |
| [主键和外键](https://specs.frictionlessdata.io/table-schema/#foreign-keys) | 跨表时间键各运行一次内存和外存校验。[分片、复合键及多表验证](../scripts/test_reference.py) | 单表不能证明跨表引用存在 |
| [Data Resource 路径](https://specs.frictionlessdata.io/data-resource/#path) | 在临时目录实际创建有中文、空格、点段和连续斜杠的文件。检查 11 种路径，与历史 CLI 逐项比较包内合法文件 | 含父级、绝对路径、盘符的四项仅检查描述符拒绝，不让外部读取器去打开 |
| [Data Package 资源](https://specs.frictionlessdata.io/data-package/#resources)及 [CSV Dialect](https://specs.frictionlessdata.io/csv-dialect/) | [三个写入端](../scripts/exchange_writers.py)各写四列四行，校验原文件和 Node `export` 副本中的前导零、换行、组合字符、闰日和整数，再给每个原文件注入无效日期 | CSV 由 Python 严格解析，类型值由两代读入端核对。副本的 CSV 字节必须与原文件相同。扩展分隔符另见 [CSV 方言](DIALECT-TOKENS.md) |
| [Data Package profile](https://specs.frictionlessdata.io/data-package/#profile) | [内置与注册规则](COMPATIBILITY.md#data-package-v1)和 [JSON Schema 对照](CONFORMANCE.md) | 自定义规则由调用方提供，不自动下载任意 URL |

## 七个历史反例

0.46.0 的原生与 Node 校验命令提供三种读法。默认读法也可写成 `--compat-frictionless`。`--strict` 收紧日期和几何检查。`--reference-frictionless` 用于与 Frictionless 5.21.0 交换数据时复核，改变年份和损坏引号的读法，并选用 Python 风格正则。三个选项互斥。另可用 [`--pattern-mode xsd|python`](PATTERNS.md) 单独覆盖正则读法。

| 输入 | 严格 | 默认 | 参考模式 | Frictionless 5.21.0 |
| --- | --- | --- | --- | --- |
| 包内 `.hidden/data.csv` | 通过 | 通过 | 通过 | 通过 |
| 默认日期 `2024-1-1` | 拒绝 | 告警通过 | 告警通过 | 通过 |
| `date/any` 的 `01/02/2024` | 拒绝 | 告警，1 月 2 日 | 同默认 | 1 月 2 日 |
| 无时区 `2024-01-01T12:00:00` | 拒绝 | 告警，保留原值 | 同默认 | 通过 |
| `year` 值 `20241` | 通过 | 通过 | 拒绝 | 拒绝 |
| CSV 引号未闭合 | 拒绝 | 拒绝 | 告警，读取到文件尾 | 通过 |
| 闭引号后紧跟普通字母 | 拒绝 | 拒绝 | 告警，文字并入字段 | 通过 |

[53 个包](NATIVE-VALIDATION.md#复核一致性与历史失败)中，严格、默认、参考模式与参考端分别有 6、3、0 个接受或拒绝差异。另用 [94 个合成包](../scripts/test_import_holdout.py)检查 6 个历史反例与 88 个新组合。在原生、Node 的内存和外存四条路径上，每条路径分别有 33、19、0 个差异。默认的 19 个涉及 8 个年份与 11 个损坏 CSV。参考模式接受 43 个，拒绝 51 个。此处对照接受结果，另核查关键值、约束、位置与告警。有限样本不能证明所有输入都兼容。[214 条上游字段输入](UPSTREAM-V1.md)单独统计。

## 处理这七种输入

- [v1 包内相对路径](https://specs.frictionlessdata.io/data-resource/#url-or-path)可含普通点目录，包括资源、schema 和 dialect。只在可信的本地数据包上运行。拒绝父目录穿越、包外链接和受保护的路径（如 `.git`、`.ssh`、`.env`）。若只允许指定的隐藏目录文件，对每个文件传一次 `--bind-hidden EXACT_PATH`。提供清单后必须精确匹配，不能与远程、profile 映射或导出组合。直接使用 MoonBit 时，文件读取方需验证实际解析后的路径。
- `date-unpadded` 表示日或月未补零，仍检查闰年和实际天数。`date-ambiguous` 表示月日顺序影响结果，请向数据提供方确认。可用 `%d/%m/%Y` 或[字段约定](TEMPORAL-POLICY.md)指定顺序。无时区值不会自动补 UTC。
- [v1 字段](https://specs.frictionlessdata.io/table-schema/)的年份默认保留 [XSD gYear](https://www.w3.org/TR/xmlschema-2/#gYear) 范围。参考模式接受四位十进制年份文本（含 `0000`）以及 0 至 9999 的原生整数，拒绝带符号、扩展位数和时区后缀的年份文本。它不模拟 Python 对布尔值等输入的隐式整数转换。显式 `four-digits` 约定仍为 0001 至 9999 的 ASCII 数字。
- 恢复引号时核对 `csv-unclosed-quote` 或 `csv-trailing-text` 的物理行。JSON 的 `csvRecovery` 汇总受影响分片，`inputPhysicalLines` 包含表头，`outputDataRows` 只计数据行。先看 `complete`，再查 `possibleRowLoss` 和 `possibleAbsorbedLines`。未闭合字段可能把下一条记录吞进当前行，跨行跨度只能提示风险，不能证明丢了几条。校验不会改写输入。若要生成新文件，可用 `node scripts/cli.mjs csv normalize raw.csv clean.csv --recover-quotes`（默认方言），核实 `needsReview`、`repairCount`、前 20 处 `repairs` 和原始行数。未加引号字段中间的引号、列宽和约束错误依然需要处理。

构建后运行 `python3 scripts/test_import_policy.py` 可离线检查导入。安装下节依赖后，用 `work/interop-env/bin/python scripts/test_import_policy.py --reference` 逐值比较两类修复前后内容并读取隐藏路径，再运行 `work/interop-env/bin/python scripts/test_temporal_policy.py` 检查日期时间约定。

## 复跑独立工具和旧版

在已构建的源码根目录执行。完整模式使用 Python 3.12、xmllint、Node.js 24、MoonBit、Git 和网络。可在 [CI](https://github.com/Kleinrat/MoonFriction/blob/v0.46.0/.github/workflows/ci.yml) 的 `import-replay` 任务中下载结果。若只需当前读写对照，执行前两行后运行 `work/interop-env/bin/python scripts/interop_matrix.py --reference`。

```sh
python3.12 -m venv work/interop-env
work/interop-env/bin/python -m pip install -r scripts/requirements-exchange.txt
git worktree add --detach work/baseline-018 b2f5e1534883ca317d0a9ec5519853f921a5d31a
git worktree add --detach work/baseline-0444 3a301c39e782d920e654608dd2ce4771e4187e00
(cd work/baseline-018 && sh scripts/build.sh)
(cd work/baseline-0444 && sh scripts/build.sh)
work/interop-env/bin/python scripts/interop_matrix.py --reference --check \
  --baseline-cli work/baseline-018/scripts/cli.mjs \
  --previous-cli work/baseline-0444/scripts/cli.mjs \
  --output work/interop-v1.json
```

再次执行时可沿用两个已构建的工作树。各版本的日历诊断如有差异，程序依次删除成组的数据行、单行和单个字符，保留判定方向与错误种类，再用参考工具和修复版重放缩减值。这里只保证单步删除无法继续缩小，不保证全局最短。程序异常、超时或缺少诊断直接失败。

本次在两个历史版本中得到 17 条可重放的日期时间差异，包含跨版本重复项。另有五个包内路径被 11 月版本误拒。可把 `--cli work/baseline-0444/scripts/cli.mjs` 作为待测程序并去掉 `--check` 和两个历史参数，保留 `--reference --output work/old-failure.json`。预期退出非零，两个模式合计拦下 16 条日历差异。CI 对照单独保存的记录，发现变化后需检查原始输入、参考值和缩减值再决定是否接受。

## 读回 Frictionless 重导出的数据包

Frictionless 5.21.0 用 `Package.to_json()` 重写描述文件时，可能把分隔符放进 `"dialect":{"header":true,"csv":{"delimiter":"；"}}`。MoonFriction 按 v1 规则校验，兼容这种重导出写法和编码名 `utf-8-sig`、`utf-16-le`、`utf-16-be`。包、资源、表结构或方言通过官方 `$schema` 显式声明 v2 时仍会拒绝。

`dialect.csv` 只接受 `delimiter`、`lineTerminator`、`quoteChar`、`doubleQuote`、`escapeChar`、`nullSequence`、`skipInitialSpace`。`header` 和 `commentChar` 留在外层。方言的 `name`、`title` 和 `description` 也保留在外层，不参与分列。同一选项在内外层同时出现时，即使值相同也会报错。[方言边界用例](../src/core/reexport_wbtest.mbt)

注意 `skipInitialSpace` 只忽略分隔符后的 ASCII 空格。第一列开头的空格仍是数据，带前导空格的首列引号可能被拒绝。与 Python 交换文件时，请让首列引号紧贴行首。

设置 `commentChar` 为 `#` 时，首列带引号的 `"#1"` 在本库是普通字段，Frictionless 5.21.0 会跳过该行。设置 `nullSequence` 为 `NA` 时，本库把 `NA` 视为缺失，Frictionless 5.21.0 在字符串列中保留原文。引号和转义符的组合限制见[输入契约](CSV-EXCHANGE.md#输入契约)。

UTF-16 按每个物理文件开头的字节序标记分别解码，无标记时默认小端。显式 LE 或 BE 与起始标记相反时，原生与 Node 校验均拒绝读取。此处采用更严格的导入策略，避免无表头单列文件把两行读成一行。Frictionless 5.21.0 在这组反例上按声明顺序读取，仍报告有效。未带标记的错误字节序无法可靠识别。旧版 UTF-16 目标表的 [SQLite 索引需重建](INDEX-SNAPSHOTS.md)。

校验时读取的包描述文件、schema、dialect 和 profile 映射中，同一 JSON 对象内的成员名必须唯一。例如 `type` 和 `t\u0079pe` 解码后重名。Node 的 `inspect-package` 仅读取包描述和所需的 profile，引用文件中的重名要在读取它们时才能发现。[重复成员用例](../scripts/test_descriptor_members.mjs)

在已构建的源码根目录，将 `BIN` 设为原生程序路径。下面的[独立脚本](../scripts/test_frictionless_reexport.py)沿用上节的 Python 3.12 环境，只需其中的 Frictionless 5.21.0。它用原生和 Node 各自的内存、外存模式分别检查 10 个包重导出前后的行数（包括分号和全角分号，分别带或不带 UTF-8 BOM），再破坏一条跨行记录的组合外键，核对错误字段、记录号和物理行范围。

```sh
python3 scripts/test_frictionless_reexport.py --binary "$BIN" --reference-python work/interop-env/bin/python
```

若要用 MoonFriction 写出数据包，请使用 [Node CLI](COMPATIBILITY.md#data-package-v1)。`export` 先逐行校验表格，再复制本地数据文件。`export-package` 按通用资源复制文件和本地引用，核对声明的字节数及摘要，不逐行校验。两者都需要新目标目录。原生程序可校验这些本地表格包，不提供数据包导出命令。`shards export-index` 仅导出分片清单。

## 日期交接

[Table Schema v1](https://specs.frictionlessdata.io/table-schema/#date-time-datetime) 允许显式日期模式。这里用 [Python 3.12 的 strptime](https://docs.python.org/3.12/library/datetime.html#strftime-and-strptime-format-codes) 和 Frictionless 5.21.0 作为具体接收端。表内日期是这组输入的读值，两个缺省到 1900 年的结果尤其需要人工确认。

| 显式格式 | 输入 | 0.45.8 导入及读回 |
| --- | --- | --- |
| `%Y-Été-%m-%d` | `2024-été-02-29` | 2024-02-29 |
| `%Y ГОД %m %d` | `2024 год 02 29` | 2024-02-29 |
| `%Y.ß.%m.%d` | `2024.ẞ.02.29` | 2024-02-29，拒绝把 ß 展开为 SS |
| `%d Ö %Y %m` | `29 ö 2024 02` | 2024-02-29，重音必须匹配 |
| `%U` | `05` | 1900-01-01，周数缺少星期，使用缺省日期 |
| `%G-W%V-%u %W` | `2024-W09-4 11` | 1900-03-15，参考端优先使用公历周数与星期，未指定公历年 |
| `%Y-%m-%e` | `2024-02- 9` | 2024-02-09，Python 原样拒绝 `%e`，兼容导出后可读 |

默认、`--compat-frictionless` 和 `--reference-frictionless` 对表中两类周数给出 `date-week-ambiguous`。可按告警定位原行。若无权选择缺省解释，请用 `--strict`，这两类描述符会返回 `unsupported`。单独的 ISO 周和有完整星期的公历周沿用各自校验规则。

### 导出给 Python

普通 `export` 继续严格校验并保留 C 风格 `%e`。确认周数解释后，需要与 Python 交换时可在仓库根目录执行以下命令，输出目录应当尚不存在。

```sh
sh scripts/build.sh
node scripts/cli.mjs validate input/datapackage.json
node scripts/cli.mjs export input/datapackage.json portable --portable-dates
node scripts/cli.mjs validate portable/datapackage.json --strict
```

- 若只需处理 `%e`，改写描述符中的日指令为 `%d`，保留字面 `%%e` 和 CSV 字节。
- 对上述两种歧义周日期，按兼容读值重写本地 CSV 的日期列及相关上下限和枚举。输出用 UTF-8、逗号、双引号和每个分片的表头，保留其他列的值。原有资源长度和哈希会重算。报告的 `portableDates` 列出变更，告警位置指向输入文件。
- 该选项仅供本地内置配置使用。周数转换限 CSV 中的 `date`。远程读取、自定义 profile、路径重用、转换结果与缺失标记冲突，或输出未通过严格复验时停止。它只处理这里的日期差异，不能使任意方言或扩展都被 Python 接受。输入文件保持原样。

### 独立复验

使用 Node.js 24、Python 3.12 和对应平台的原生程序，令 `BIN` 指向该可执行文件。下列命令按七组有效、非法和外键错日输入核对四条 CLI 路径，检查警告和错误位置，再用 Frictionless 读回有效包。单独的 [MoonBit 消费者](../examples/date-consumer)在临时副本中破坏大小写匹配，必须能检测到首个反例，恢复后再次验证。

```sh
python3.12 -m pip install -r scripts/requirements-reference.txt
sh scripts/build.sh
python3.12 scripts/test_date_interop.py --binary "$BIN" --output dates.json
node scripts/test_portable_guards.mjs
python3.12 scripts/test_date_consumer.py --prove-regression
```
