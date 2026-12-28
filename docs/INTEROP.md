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

下列限制保留。ISO 周日期要求 `%G`、`%V` 和星期齐全，不能与 `%j` 混用。单独的 `%U` 或 `%W` 缺少星期和日历分量时，两个参考工具都返回 1900-01-01。混用两套周数时，`%G-W%V-%u %W` 的 `2024-W09-4 11` 在两者中都得到 1900-03-15。为避免无意采用缺省日期或忽略 ISO 周年，本库拒绝这两类格式。

按下文准备 Python 3.12 环境并构建 Node 入口。将 `BIN` 设为原生程序路径，运行[日期组合对照](../scripts/test_calendar_combinations.py)。

```sh
work/interop-env/bin/python scripts/test_calendar_combinations.py --binary "$BIN"
```

## 英文日期和独立时钟

`format: "any"` 的 `date` 允许英文月份、带序数后缀的日期和四位年份一起使用。例如 `10th Jan 1969` 和 `January 10th, 1969` 都匹配 1969-01-10。月份可用全称或三字母缩写。后缀必须与日期相符，11、12、13 都用 `th`。仍按日历检查闰日。

`format: "any"` 的 `time` 允许 1 至 12 点加 `am` 或 `pm`，忽略标记的大小写。可指定分钟、秒和 1 至 6 位小数秒。例子包括 `3:00 am`、`3PM` 和 `12:01:02.5 pm`。这些时间没有时区，`3:00 am` 匹配 `03:00:00`，不会匹配 `03:00:00Z`。带偏移的 ISO 时钟仍用原有规则比较。

这两项只扩展各自的 `any` 入口。Frictionless 5.21.0 也会读取 `11st May 2024` 和 `0 am`，这里保留后缀与小时的检查。0.45.2 的 `datetime any` 同样会将 `10th Jan 1969 9 am` 读成无时区的日期时间。0.45.3 的校验命令在默认 `datetime` 格式下也可保留无时区的 ISO 值，并附上告警。用 `--strict` 可恢复原来的时区要求。参见[字段读值对照](UPSTREAM-V1.md)。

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

## 七个保留差异

这里保留严格读取时的七个差异样本。0.45.3 的原生和 Node 校验命令默认接受下表第二项并给出告警，与参考端仍有六项接受或拒绝的差异。[两种读法的对照](NATIVE-VALIDATION.md#复核一致性与历史失败)覆盖这一组数据包，与[214 条上游字段输入](UPSTREAM-V1.md)分开统计。其余限制包括日期推断、数值扩展、远程加载和自定义 profile，见[兼容性记录](COMPATIBILITY.md)。这些实验没有覆盖 v1 的所有输入。

| 输入 | Frictionless 5.21.0 | MoonFriction 严格读取 | 依据 |
| --- | --- | --- | --- |
| 默认日期 `2024-1-1` | 接受 | 拒绝 | v1 要求默认日期为 `YYYY-MM-DD` |
| 默认日期时间 `2024-01-01T12:00:00` | 接受 | 拒绝 | v1 默认格式要求 UTC，示例没有时区 |
| 推断日期 `01/02/2024` | 接受 | 拒绝 | 项目选择避免月日歧义，可显式指定格式 |
| `year` 字段 `20241` | 拒绝 | 接受 | 对照 xmllint 的 XSD gYear 扩展年份 |
| 引号未闭合 | 接受 | 拒绝 | 采用严格 CSV 读取策略，与 Python strict 一致 |
| 结束引号后紧跟普通字母 | 接受 | 拒绝 | 同上 |
| `.hidden/data.csv` | 接受 | 拒绝 | 路径包含隐藏目录。包内的隐藏文件 `data/.hidden.csv` 可读取 |

## 处理这七种输入

先按默认设置检查，查看告警和错误。若仅允许带时区的默认格式日期时间，可用 `--strict` 核对。只有确定数据提供方的意图后，再选择对应的操作。

- 前四项按列选择[日期时间约定](TEMPORAL-POLICY.md)。只有明确约定 UTC 时才能为无时区值补上 UTC，月日顺序须由数据提供方确认。
- 两类引号问题可用 `node scripts/cli.mjs csv normalize raw.csv clean.csv --recover-quotes`。只适用于默认方言。闭引号后的文字并入当前字段，未闭合字段一直读到文件尾，可能把多行合成一条记录。输出保存在新文件，核对 `needsReview`、总数 `repairCount` 和 `repairs` 中前 20 处记录的起止物理行、字段序号与原因，编号从 1 开始。逐条核实并复核行数后再导入。列宽错误或未加引号字段中间的引号仍会失败。
- [v1 相对路径](https://specs.frictionlessdata.io/data-resource/#url-or-path)与[新版路径限制](https://datapackage.org/standard/glossary/)有别。只在信任该本地文件时用 `node scripts/cli.mjs validate datapackage.json --bind-hidden .hidden/data.csv`。每个隐藏目录中的文件分别授权一次，包括外部 schema 和 dialect。仅限本地校验，拒绝未匹配的授权、目录穿越和指向包外的符号链接。不能与远程、profile 映射或导出组合。MoonBit 的 `bind_hidden_files` 生成临时映射，调用方仍须检查真实文件路径，不能持久化虚拟描述符。

构建后运行 `python3 scripts/test_import_policy.py` 可离线检查导入。安装下节依赖后，用 `work/interop-env/bin/python scripts/test_import_policy.py --reference` 逐值比较两类修复前后内容并读取隐藏路径，再运行 `work/interop-env/bin/python scripts/test_temporal_policy.py` 检查日期时间约定。

## 复跑独立工具和旧版

在已构建的源码根目录执行。完整模式使用 Python 3.12、xmllint、Node.js 24、MoonBit、Git 和网络。可在 [CI](https://github.com/Kleinrat/MoonFriction/blob/v0.45.3/.github/workflows/ci.yml) 的 `import-replay` 任务中下载结果。若只需当前读写对照，执行前两行后运行 `work/interop-env/bin/python scripts/interop_matrix.py --reference`。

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
