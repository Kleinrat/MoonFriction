# Frictionless v1 兼容范围与验证状态

开发目标是完整实现 **Table Schema v1** 和 **Data Package v1**。本页记录当前源码已验证的行为及后续验收仍需补齐的条目。公开安装版本的范围见相应的 Git 标签。

显式声明官方 v2（或其他尚未支持的数字版本）时，返回字段指向 `$schema` 的 `unsupported` 诊断。例如 v2 的组合唯一规则 `uniqueKeys` 应交给支持 v2 的验证器。

[三个交付场景](SCOPE.md)覆盖修复、导出、读回与规则变更。自 0.45.2 起，整数和数值允许外侧 XML 空白。`datetime any` 可以保留无时区时间，显式格式不含时区指令时也保留无时区语义。

0.46.1 的原生 `validate`、`validate-schema` 和 Node `validate`、`validate-external` 默认对无时区的 ISO 日期时间、独立 TopoJSON 几何对象、未补零日期和可推断的月日歧义给出告警并继续检查。`--strict` 收紧这些字段。另有 `--reference-frictionless` 用于四位年份、两类引号恢复和 Python 风格正则。[三种读法的逐项差异](INTEROP.md#七个历史反例)。MoonBit 原有解析函数继续严格检查字段。

### 交换检查与适用范围

[导入复验表](INTEROP.md)将显式日期格式、数据包路径、约束和双向读写分开验证。显式格式中的 `%f` 可独立表示微秒，或位于时分秒之前。`%Y-%j` 按 Python `strptime` 处理年内序号，平年的 366 对应次年元旦。这条规则不放宽默认日历日期、无效的第 000 或 367 天，以及超过 9999 年的结果。

- [数值交换](../scripts/test_numeric_exchange.py)覆盖 CSV 和内联数据的十进制数字、前后缀、枚举、范围、主键及外键。`bareNumber: false` 时，`￥９5元` 应保留完整数值 95。对照 Frictionless 5.21 时仍有差异，例如带前缀的 `$.5` 在本库按 0.5 比较，参考端读为 5。分组符重复或出现在小数部分时，本库拒绝这些异常输入。有限样例通过不能证明全部格式兼容。
- 明确声明的 `integer` 和 `number` 也接受 Unicode 十进制数字（Nd），包括分组值 `１,２３４.５０`（指定 `groupChar` 为逗号）。不转换上标、圈号、货币符号或普通文本列。编号若需保留全角、半角或前导零的区别，请声明为 `string`。
- [数值边界](../scripts/test_numeric_boundaries.py)按十进制值核对约束及跨表引用。`bareNumber: false` 时，本库把数学负号、全角及小型正负号视作符号，在默认小数点配置下支持全角点。`−９５元` 为 −95，`￥．５元` 为 0.5，Frictionless 5.21.0 分别读成 95 和 5。这里采用保留符号与量级的扩展策略。紧邻英文字母前缀的句点按单位标点处理，如 `Rs.95` 为 95；要表达小于 1 的数，建议写 `0.95`。明确声明的分组符和小数点不能同时充当符号。`bytes`、`minLength`、`maxLength` 在检查非负整数时核对原始 JSON 数值，避免微小负数或小数因浮点舍入被接受。
- [周日期](../scripts/test_date_any.py)按 `strptime` 的周起点解析 `%U` 和 `%W`，第 00 周和第 53 周可以跨公历年。例如 `%Y %W %w` 的 `2024 53 3` 对应 `2025-01-01`。覆盖 31 个年份、两种周起点、第 00、01、52、53 周和七个星期值，共 1,736 个复合外键，逐项与 Python 日历和 Frictionless 5.21 读回结果比对。ISO 周日期 `%G-W%V-%u` 仍按 ISO 周年判断第 53 周是否有效。
- [可变日期格式](../scripts/test_date_any.py)用日历、Frictionless 5.21.0、逐行复合外键及导出读回交叉检查。`date` 的 `format: "any"` 可读 `20240229`、`2024-2-9`、`29 February 2024` 和能唯一确定日月顺序的 `31/12/2024`。默认和参考读法把 `01/02/2024`、`1/ 2/2024` 读成 1 月 2 日并告警。严格模式拒绝歧义。只对明确的数字分量处理空格，`1. 2.2024`、`1/2/ 2024` 和拆开的年份仍拒绝。已知顺序请指定 `%d/%m/%Y` 或 `%m/%d/%Y`。默认格式的 `date` 在严格读取时要求 `YYYY-MM-DD`，兼容读取时允许月或日不补零并告警。
- [CSV 引号与物理行](../scripts/test_csv_escape.py)用 Python csv 核对可接受输入，并检查普通和外存路径的错误位置。未闭合的带引号单元格以换行结尾时，不再多计一条不存在的物理行。[尾部转义兼容范围](CSV-EXCHANGE.md#输入契约)另用 Frictionless 读回字符并检查主外键。

- [Table Schema v1 的 time](https://specs.frictionlessdata.io/table-schema/#time) 把 `hh:mm:ss` 列为 ISO 时间的示例。默认和 `any` 现在接受 `12:00:00Z` 和 `20:00:00+08:00` 这类时间，见 [RFC 3339 §5.6](https://www.rfc-editor.org/rfc/rfc3339#section-5.6)。两者在唯一约束下重复，均有别于本地时间 `12:00:00`。跨午夜不按 24 小时取模。秒后允许小数，超过六位的有效数字保留。默认偏移仅支持大写 Z 和 ±HH:MM，无日期的时间不接收第 60 秒。含秒的偏移和紧凑偏移可使用显式 `%z`。不推断所在地时区。导出保留原 CSV 字节，内部的比较键不能用来替换原始字面量。
- 默认格式调用 `normalize_temporal("time", raw)` 的返回值可以再次按默认格式读取。跨午夜时保留让本地时钟落在当天的最小整分钟偏移。例如 `00:15:00+08:00` 变为 `00:00:00+07:45`，而 `23:45:00-01:00` 变为 `23:59:00-00:46`。给自定义格式和默认格式建立关联时，用 `cast_cell` 等类型转换接口生成比较键。显式 `%z` 保留原有秒级偏移键。[独立调用程序](../scripts/check_clock_exchange.py)逐一覆盖 −23:59 至 +23:59 的 2,879 个整分钟偏移，每个偏移检查七个时刻，使用有理数验证有符号秒差，并重读 API 输出。
- 要求表头时，空分片或只有注释的分片返回 `header` 和 `No CSV header found`。逻辑行号为 0，物理位置指向分片开头，便于打开对应文件。存在但写错的表头指向实际行号。[宿主回归](../scripts/test_host.mjs)对比普通校验和外存校验。
- [Tabular Data Resource](https://specs.frictionlessdata.io/tabular-data-resource/) 引用的本地表结构，在 `export-package` 读取文件后与内嵌表结构执行相同检查。通用资源的 schema 仍可采用其他结构。`inspect-package` 仅检查描述符，不读取外部文件。`export-package` 复制原始资源并保留路径，逐行校验请用 `validate`、`validate-external` 或 `export`。
- [v1 数据资源](https://specs.frictionlessdata.io/data-resource/#path) 使用 path 数组声明分片。另支持 Frictionless Framework 5.21.0 导出的扩展形式 `"scheme":"multipart","path":"a.csv","extrapaths":["b.csv"]`。只有显式 multipart 触发合并，要求首片为字符串，后续片为非空字符串数组，所有片遵守同一类路径限制。原本只支持单文件的 `parse_descriptor` 拒绝这种输入。混合包 API 按声明顺序接收每个路径对应的一份文本，内嵌数据传空数组。会检查份数，无法仅凭文本证明调用方传入的内容或顺序正确。
- [时间交换测试](../scripts/test_temporal_exchange.py)使用 Python、Frictionless 和有理数分别核对普通时间、约束和高精度边界。[分片反向测试](../scripts/test_reference.py)实际读取 Python 重新生成的描述符，并在第二片制造重复主键。[宿主测试](../scripts/test_host.mjs)检查错误定位、缺片和不合格的表结构。

### 0.40.0 的输入与输出路径

描述文件可使用其他文件名。只读校验及关联分析允许包内 CSV 资源取名 `datapackage.json`。导出要写入该名称时仍拒绝覆盖。普通与外存入口及两种导出方式见 [host 回归](../scripts/test_host.mjs)。[代码归属检查](CODE-DRIFT.md)是额外的数据质量检查，不属于 Frictionless 必须实现的约束。

### 0.39.0 的互操作边界

[89 组可重放输入](../examples/exchange-regression/README.md)包含误收、误拒和诊断错误。数字要求小数点两侧合计至少有一位数字。整数 `bareNumber: false` 的字符串界限与数据使用一致的转换规则。

显式日期时间模式使用已支持指令的缺省分量，允许按指令匹配 Unicode 16 十进制数字。日期和时间格式中的文字按 Unicode 单码点忽略大小写，使用与 Python 3.12 对照的[大小写表](../third_party/unicode/README.md)。不删除重音，不将多个码点合成一个，不展开 ß 为 SS。[七组日期交接用例](INTEROP.md#日期交接)时区指令 `%z` 中的 UTC 标志仍须大写。无日期的时刻保留偏移产生的跨日差值，带偏移和不带偏移的时刻没有可比较顺序。默认格式与 `any` 分别按各自的语法解析。

`geopoint` 在有原始数字文本时先用十进制判定范围。通过后仍按 Double 归一化，无法恢复调用方已经舍入的数值。GeoJSON 按 RFC 7946 校验定义成员间的冲突，保留合法的扩展属性。与 Frictionless 5.21.0 行为不同的情形在专项测试中单独列出。

## Table Schema v1

| 规范条目 | 当前行为和验证 |
|---|---|
| 描述符、字段及元数据 | 解析有序字段与缺失标记。字段名比较区分大小写。检查 `title`、`description` 和 `rdfType` 的形状。 |
| 基本类型及数值精度 | 支持 `string`、`integer`、`number`、`boolean` 与 `any`。文本数值和 JSON 数字字面量保留精度。整数超出 Int64 时使用 `BigIntegerValue`。超出 binary64 往返能力的小数使用 `ExactNumberValue`。`NaN`、`INF` 和 `-INF` 表示为 `SpecialNumber`。自定义布尔标记和数值分隔符在类型转换时应用。 |
| 文本格式 | 默认格式、UUID、ASCII 邮箱地址（含引号本地部分和 IP 字面量域名）、RFC 3986 的 URI 组件和 IP 字面量、检查填充位的标准 Base64。电子邮件注释、过时语法和 SMTPUTF8 不在已验证范围内。 |
| 集合与时长 | 支持对象、数组与 XML Schema 时长。对象键换序和等值数值字面量归一化后再比较。时长按月份和秒量归一化，例如 `P1D` 和 `PT24H` 等价。 |
| 日期和时间 | 支持 `date`、`time`、`datetime`、`year`、`yearmonth` 的默认格式。自定义格式接受 Unicode 固定文字（如 `%Y年%m月%d日`）；日期时间支持英文月份、星期、年内日序、周日期、12 小时制与 C locale 简写。自定义格式的上下限同时接受同格式文字和规范 ISO 文字（如 `2024-01-01`）；相等边界、越界和无效日期分别按逻辑值判断。`%z` 支持秒及 1–6 位小数秒偏移，按整数微秒转换到 UTC，再用逻辑值校验范围与唯一性。默认 datetime 支持已公布的历史闰秒，`created` 使用相同的 UTC 校验。`year` 和 `yearmonth` 支持 XML Schema 1.0 负值、扩展年份及可选时区（Z 或不超过 ±14:00 的偏移）。零偏移归为 Z。同一周期仅一侧带时区时无法确定先后；上下限要求确定顺序，schema diff 对无法比较的变更提示复核。Frictionless 5.21.0 对“自定义日期格式 + ISO 约束值”会抛 `TypeError`，此组合以 Python `datetime.date` 为独立判据。 |
| 地理数据 | 支持 `geopoint` 文本、数组和对象。GeoJSON 校验边界框维数、轴顺序、坐标包含关系及跨日期变更线的经度区间。完整的 TopoJSON 拓扑校验 arc 索引、端点衔接及多边形环闭合，并对解码后的坐标检查拓扑和几何对象各自的边界框。独立几何对象只做结构检查，弧下标仍须为精确整数，没有弧表时无法核实弧是否存在或相连。 |
| 约束 | `required`、`unique`、`enum`、数值与日期时间上下限、集合长度，以及 XML Schema 风格的 `pattern`。覆盖全值匹配、字符类减法、XML 名称类和 Unicode 16 类别与区块。默认与严格模式的首尾 `^`、`$` 是字面字符。[正则选择与差异告警](PATTERNS.md)可独立于日期与 CSV 策略使用。[W3C 选集](W3C-PATTERNS.md)列出版本分歧、默认代理区块投影、排除项与工具差异。[计数模式](PATTERNS.md#大计数和深层分组)保留执行上限。 |
| 缺失值及键 | 在类型转换前匹配物理字符串缺失标记，默认 `[""]`。支持单字段与复合主键、自引用与包内外键。单表遇到跨表外键返回 `foreign-key-scope`。外键字段需要相同声明类型，缺失外键按当前策略跳过。 |
| CSV 与 JSON 入口 | 批量校验共享逻辑类型与约束。JSON 表以对象行或数组行输入。逐行接口可限制诊断样本，主键和唯一索引随 distinct 值增加。跨表外键可使用批量入口，或对已验证的目标表创建 ForeignKeyIndex 供多个来源批次使用。[索引边界与复验](FOREIGN-KEY-INDEX.md) |

内存批量包校验按表间依赖调度外键，支持自引用、多表循环及保持列配对的索引共享。[执行计划与验证范围](RELATIONSHIP-PLAN.md)

本地 CSV 可将一组有序引用列保存为持久化索引，按目标分片更新，并对多批来源数据重复执行相同外键检查。[快照格式、校验范围与限制](INDEX-SNAPSHOTS.md)

直接构造 `Field` 的消费者可以使用 `field(name, kind)` 并通过结构体更新设置约束。解析后的整数界限位于 `exact_minimum`、`exact_maximum`，小数界限位于 `decimal_minimum`、`decimal_maximum`，日期时间界限位于 `temporal_minimum`、`temporal_maximum`。原有的 `minimum` 和 `maximum` 仍可用于调用方提供的 Double 界限。

JSON 的原始整数可精确解析。若调用方提供经过浮点解析且没有原始字面量的 JSON 整数，超出安全整数区间时会报错。科学记数法整数的展开限制为一百万个尾零。NaN 在枚举和唯一性中按统一标记比较，在有序范围约束中报告不可比较。

## Data Package v1

| 规范条目 | 当前行为和验证 |
|---|---|
| 描述符与资源 | `parse_data_package` 检查资源数组、唯一资源名、包名、位置和主要元数据的结构。保留原始描述符、扩展字段和精确数值。包贡献者和包或资源的数据来源使用与表格字段相同的 ASCII 邮箱检查。许可证 ID 对照固定的 Open Definition 登记表，也可使用标准的许可证路径。 |
| 内置表格 profile | 声明 `tabular-data-package` 时，每个资源必须声明 `tabular-data-resource`。声明表格资源时检查 Table Schema、外部 CSV 和内嵌 JSON 行结构。外部 Table Schema 的规则在 `validate` 解析引用后校验。 |
| 自定义 profile | `DataPackage::validate_profiles` 接收按注册 ID 或 URL 编址的 JSON Schema 文档，校验原始包和资源描述符。默认采用 draft-04，识别显式声明的受支持版本。缺 schema、无法解析的引用和约束错误提供带资源位置的诊断。 |
| 文件与内嵌数据 | 支持单一本地 POSIX 相对路径或 HTTP(S) URL，同类路径数组，以及内嵌 JSON 对象、数组和带媒体声明的文本。本地路径接受内部重复分隔符（如 `data//events.csv`）以及前置或中间的当前目录段（如 `./data/./events.csv`），最后一段须指向文件。v1 本地数据包可读取普通隐藏文件夹中的文件（如 `.hidden/events.csv`）和末段隐藏文件（如 `.hidden.csv`）。包含受保护目录、凭据文件名或包外目标的路径会被拒绝。合法 POSIX 冒号文件名（如 `data/events:2024.csv`）允许；首段看似 URI scheme（如 `events:2024.csv`、`http://...`、`C:/...`）按 URI/盘符拒绝。Windows 宿主对冒号、`<>:"\|?*`、保留设备名和尾随点/空格给出明确的宿主限制错误，而非把它当作合法跨平台路径。检查位置互斥、有实质路径、路径类型一致与绝对路径、父目录限制。 |
| 内容与 schema 解析 | `DataResource::read` 使用调用方提供的本地或远程读取函数，按描述符顺序拼接文件分片。 `resolve_schema` 通过对应 I/O 函数读取本地或远程 JSON schema，或返回内嵌对象。纯 MoonBit 核心无需网络。 |
| 通用 CLI 导入导出 | `inspect-package` 检查描述符。`export-package` 复制相对路径资源及本地引用的 schema 和方言，校验资源声明的字节数和摘要，保留内嵌数据及绝对远程引用。命令可以显式启用 `--allow-remote` 读取远程描述符。 |
| 表格验证适配 | `validate`、`export` 可在同一包处理多分片 CSV、内嵌 JSON 和远程表格数据。所有分片合并后检查字段、主键和外键。内嵌对象行直接映射字段，内嵌数组行以第一条为表头。CSV 默认每片含相同表头，方言 `header: false` 可声明每片只有数据。`validate-json` 保留外部 JSON 文件显式映射入口。 |

批量读取和导出使用本地目录包含检查，资源单文件读取限制为 16 MiB。大型本地 CSV 也可用 `validate-external` 校验字段、主键、唯一性和跨表关系，其资源文件按块读取。[外存入口支持范围及实测](EXTERNAL-VALIDATION.md)通用资源可以使用任意数据格式。一个通用资源是否具备相应字段格式、编码或 schema 的内容校验，取决于它的消费方。

批量 CSV 与 `validate-stream` 支持[多字符分隔符与自定义记录终止符](DIALECT-TOKENS.md)，两种序列各最多 256 个 UTF-16 码元，不得互为前缀。引号仍占一个 UTF-16 码元。未指定终止符或显式指定 LF、CRLF 时，保留同时接受 CR、LF、CRLF 的兼容读法。批量包和流式 CLI 共享 `commentChar`、分隔符后的 ASCII 空格处理、`nullSequence` 和表头选项（批量逐分片应用）。物理表头默认忽略大小写，流式 CLI 按相同方言比较；旧嵌入入口 open_csv_stream 保留严格表头行为。批量按宿主 TextDecoder 支持的编码解码，流式入口为 UTF-8。行号从 1 开始按逻辑数据记录计数，规则与表头诊断使用 0。

远程读取默认关闭。启用后，CSV、JSON、schema 和方言可通过 HTTP(S) 读取。URL 不带凭据并直接返回内容。响应拒绝重定向，每个文件最大 16 MiB，读取超时为 15 秒。导出时相对路径文件会复制到目标目录，绝对 URL 继续保存在描述符中。

接受的数据包命令为 `inspect-package`、`export-package`、`validate` 和 `export`。使用 `--profile-schemas FILE` 提供 JSON 对象，其键为 profile ID、URL 或引用 URI，其值为 JSON Schema 文档。显式启用 `--allow-remote` 可读取直接声明的 HTTP(S) profile，外部 `$ref` 文档仍由调用方提供。表格入口先校验原始描述符，再展开资源 schema 和方言，保留自定义 profile 对原始字段类型的约束。旧的 `inspect`、`validate-json` 仍采用单路径旧入口。

CSV 诊断的 `row` 是逻辑数据记录号。CLI 附加的 `source` 指出 CSV 文件及物理起止行；内嵌 CSV 使用资源名。批量主键重复附带首次记录位置。JSON 行输入仍使用逻辑记录号。流式处理只保留抽样错误的物理位置。

## MoonFriction 扩展

Table Schema 顶层可声明 `x-moonfriction-rowRules`，逐行比较两个 integer 或 number 字段。每项包含 `left`、`op`、`right`，可选操作为 `<`、`<=`、`=`。缺失值和类型转换错误由字段规则处理。其他 Table Schema 消费者可能忽略此扩展；需要执行该约束的接收方应使用支持它的版本。[语义、反例与独立复验](ROW-RULES.md)

## 可复验的证据

在源码目录运行 `sh scripts/build.sh` 和 `moon test --target js`。安装 `scripts/requirements-reference.txt` 中的依赖后，运行 `python scripts/test_reference.py`。安装 `xmllint` 可执行 XML Schema 对照。GitHub CI 运行这些步骤和 `node scripts/test_host.mjs`。

| 规范条款 | 可复验输入和结果 |
|---|---|
| Table Schema v1 类型和约束 | [仓库发货](../examples/standard-exchange/README.md)中的 `type`、`minimum`、布尔标记及对象字段。对照 Frictionless 验证有效表、非法日期、数量越界与非法布尔值。 |
| Table Schema v1 自定义日期和逻辑值 | 对照 Python `strptime` 验证秒和小数秒偏移，拒绝混用分隔符和无效秒值。MoonBit 断言跨日期的 UTC 值、范围和同一瞬间的唯一性，导出由 Frictionless 读回。 |
| Table Schema v1 `year`、`yearmonth` | `xmllint` 对照 XML Schema 1.0 的 `gYear` 和 `gYearMonth` 带时区及无时区词法。MoonBit 测试覆盖负年、超四位年份、年零及上下限。 |
| Table Schema v1 约束和键 | 对照 XML Schema 正则正反例，检查必填、枚举、单键和复合主键、跨资源外键。用分片末尾的 SKU 验证内嵌 JSON 引用，用重复键和无效引用验证错误位置。 |
| Table Schema v1 地理字段 | 对照 Fiji 跨日期变更线的 GeoJSON 样例，核对边界外坐标的诊断。MoonBit 测试验证 TopoJSON 解码、弧段引用和边界框。 |
| CSV Dialect 和元数据邮箱 | [测站样例](../examples/annotated-csv/datapackage.json)导出后用 Frictionless 读回字段值和带注释符的多行备注，重复 ID 报逻辑记录号 3。Frictionless Framework 5.21.0 的完整校验器会把此例的大写表头报为 `incorrect-label`，此处只对照读回的值。邮箱正反例用 Python jsonschema 的 Draft 4 格式检查器对照。 |
| CSV Dialect 1.2 转义 | Python 写出的记录用普通包和分块入口逐字段核对。Chinook 曲名与专辑外键分别对照 SQLite，包含跨物理行诊断。[支持范围与复验](CSV-EXCHANGE.md) |
| CSV 单表导出与 RFC 4180 §2 引用、记录分隔 | 输入按支持的 CSV Dialect 解析，输出使用 UTF-8、逗号、成对双引号和 CRLF。Chinook 的 10,509 个文本字段由 sqlite3 导入后逐一核对。[范围、命令与旧版回归](CSV-NORMALIZE.md) |
| Data Package v1 描述符和 `created` | 以 RFC 3339 §5.8 的两个等价闰秒为正例，配对错误日期和错误偏移。数据包检查出口断言 `created` 错误字段。 |
| Data Resource v1 路径与内嵌数据 | 交叉验证分片、本地文件、内嵌数据、远程引用的原样读回。宿主测试检查字节数、摘要和包目录边界。 |
| Data Package v1 profiles | 用 Frictionless 验证内置表格 profile 的合法数据、缺失资源 profile、缺失 schema 和非法行。自定义 profile 对照 Python jsonschema，覆盖包级和资源级约束及导出。 |

对于同一周期的非零偏移与 Z 的范围比较，本库使用 W3C 定义的周期起点。实测 xmllint 的部分年月 facet 与该算法有差异。XML 正则按整值匹配，Python 的前缀匹配和转义处理可能给出不同结论。逐例结果见[本版实测报告](CONFORMANCE.md)。CSV Dialect 的[参考工具差异与限制](DIALECT-TOKENS.md)包括多字符分隔、终止符和换行兼容策略。历史闰秒表随 IERS 公告更新。表中的测试证据按当前实现范围维护。

规范依据为 [Table Schema v1](https://specs.frictionlessdata.io/table-schema/)、[Data Package v1](https://specs.frictionlessdata.io/data-package/)、[Data Resource v1](https://specs.frictionlessdata.io/data-resource/)、[Tabular Data Resource v1](https://specs.frictionlessdata.io/tabular-data-resource/)、[Profiles](https://specs.frictionlessdata.io/profiles/)、[RFC 7946 §5](https://www.rfc-editor.org/rfc/rfc7946#section-5) 及 [TopoJSON §3](https://github.com/topojson/topojson-specification#3-bounding-boxes)。
