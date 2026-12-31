# 用 Frictionless 上游字段样本复验 Table Schema v1

[复验脚本](../scripts/test_upstream_v1.py)逐个对照 15 种字段的 214 条文本输入。MoonFriction 命令行的默认读法与 Frictionless 5.21.0 **214 条一致**，包括 103 个非空值、27 个缺失值和 84 个类型错误。加 `--strict` 后 **212 条一致**，另有两个输入被拒绝。这里仅统计下方列出的字段样本。[数据包导入实验](INTEROP.md)单独统计。

## 同一数据包的两种读法

[示例描述符](../examples/frictionless-import/datapackage.json)指向 [events.csv](../examples/frictionless-import/events.csv)。第 2 行含有 `2014-01-01T06:00:00` 和 `{"type":"LineString","arcs":[42]}`。解压同版的原生包后运行以下命令。

```sh
./moonfriction validate examples/frictionless-import/datapackage.json
./moonfriction validate examples/frictionless-import/datapackage.json --strict
```

第一条返回 0，读入一条记录，`warning_count` 为 2。第二条返回 1，两个字段都报类型错误。原生程序的 `--external` 和单表 `validate-schema` 也支持两种读法。在按下节构建的源码根目录或同版的离线复验包中，Node 入口可这样复核。

```sh
node scripts/cli.mjs validate examples/frictionless-import/datapackage.json
node scripts/cli.mjs validate-external examples/frictionless-import/datapackage.json
node scripts/cli.mjs validate examples/frictionless-import/datapackage.json --strict
```

前两条退出 0，最后一条退出 1。两个 Node 入口和原生校验命令都可用 `--compat-frictionless` 显式选择默认读法。该选项与 `--strict` 互斥。仅在出现告警时，JSON 才包含告警总数 `warning_count` 和最多 100 条带位置的 `warnings`。其他错误仍照常报告。

| 示例字段 | 告警码 | 接收方能确认什么 |
| --- | --- | --- |
| `observed` | `datetime-no-zone` | 对默认 `datetime` 格式，保留无时区的 ISO 日期时间，不按机器时区转换，不补 `Z`。同一钟面时间与带 `Z` 的时间是不同的键。若来源明确约定 UTC，可在字段上指定 [assume-utc](TEMPORAL-POLICY.md)。无效日期仍报错。 |
| `route` | `topojson-fragment` | [TopoJSON 第 2 节](https://github.com/topojson/topojson-specification#2-topojson-objects)把几何对象列为 TopoJSON 对象。独立几何对象会检查类型、层级、坐标和整数下标。仅有下标 42，无法核实弧是否存在、端点是否相连或环是否闭合。给出完整 `Topology` 时仍检查这些条件，失败不会退回片段处理。 |

**MoonBit 调用方**可用 `@core.FieldPolicy::Frictionless5.parse_table_schema(text)` 或 `@core.FieldPolicy::Frictionless5.parse_descriptor(text)` 在解析约束前选择兼容读取。原有 `@core.parse_table_schema(text)` 和 `@core.parse_descriptor(text)` 继续严格校验。网页、Action 和普通导出沿用原有读法。若数据随后还要导出，请先按严格模式检查。

**Node 调用方**从 [scripts/cli.mjs](../scripts/cli.mjs) 导入的 `loadBundle(path)` 默认使用兼容读法。`loadBundle(path, {strict: true})` 或 `{compatFrictionless: false}` 可选严格读取。通过严格复核的普通包仍可交给 `exportBundle`，仅能兼容读取或绑定了隐藏文件的包会标为 `validationOnly`，不能导出。`export` 和 `plan` 命令保持严格。

另测的历史闰秒、越界弧编号、空弧序列和损坏的完整拓扑仍有差异。214 项样本不能代表全部规范或其他实现的全部行为。

## 原样交付缺少上下文的字段

对只有本地时间或独立几何对象的包，可以明确选择原样交付。在源码根目录先构建 JS，然后导出到新的本地目录。

```sh
sh scripts/build.sh
node scripts/cli.mjs export examples/frictionless-import/datapackage.json work/partial --preserve-partial
node scripts/cli.mjs validate work/partial/datapackage.json
node scripts/cli.mjs validate work/partial/datapackage.json --strict
```

前两条 Node 命令成功并报告第 2 行的两条告警。最后一条仍应返回 1。工具保留原始描述符、引用的表结构、方言与数据文件字节，暂存后再次读取校验。不会猜测时区或补造弧表，接收方需要自行核实缺少的上下文。

仅允许本地 Node 导出。不能同时转换日期、正则或加载远端和自定义规则。普通导出、其他字段、完整拓扑和 CSV 仍严格校验。MoonBit 调用方可用 `@core.ValidationPolicy::preserve_partial().parse_mixed_descriptor(text)` 和 `@core.validate_mixed_package(descriptor, inputs, warnings~)`，以 `@core.ImportWarnings::new()` 收集告警。该 API 只处理内存中的数据。运行 `node scripts/test_preserve_partial.mjs` 可核对字节、错误和暂存保护。

## 复验

准备 MoonBit 1.0.0-rc3 或更新版本、Node.js 24 和 Python 3.12。在源码根目录执行以下命令。首次安装需要网络。Python 依赖仅供对照测试。

```sh
python3.12 -m venv work/upstream-env
. work/upstream-env/bin/activate
python -m pip install -r scripts/requirements-reference.txt
moon update
sh scripts/build.sh
python scripts/test_upstream_v1.py --report work/upstream-v1.json
python scripts/test_upstream_v1.py --strict --report work/upstream-strict.json
python scripts/test_upstream_v1.py --compat-frictionless --report work/upstream-compatible.json
```

若已解压同一版本的原生程序，加上 `--binary /path/to/moonfriction`，再跑原生内存和外存校验。仅指定 `--target native` 或 `--target wasm-gc` 会切换临时 MoonBit 调用程序的编译目标，命令行对照仍运行 Node 的两个入口。

复验旧版时使用当前脚本和[旧版完整提交](https://github.com/Kleinrat/MoonFriction/tree/1128fbe2a2f7cef30bcb9d08ef6e268c87d2c0d1)。在已有该提交的 Git 仓库中可执行以下命令。临时目录要保留在当前模块外。

```sh
old=$(mktemp -d)
git archive 1128fbe2a2f7cef30bcb9d08ef6e268c87d2c0d1 | tar -x -C "$old"
(cd "$old" && moon update && sh scripts/build.sh)
python scripts/test_upstream_v1.py --local "$old" --baseline-0450 --report work/upstream-0450.json
```

| 同一组上游输入 | 读取值及类型一致，含缺失 | 双方拒绝 | 仅 MoonFriction 拒绝 | 双方接受但值不同 |
| --- | ---: | ---: | ---: | ---: |
| 0.45.0 | 120 | 84 | 9 | 1 |
| 0.45.1 | 123 | 84 | 6 | 1 |
| 0.45.2 | 128 | 84 | 2 | 0 |
| 0.45.4 严格读取 | 128 | 84 | 2 | 0 |
| 0.45.4 默认兼容读取 | 130 | 84 | 0 | 0 |

用同一脚本复现 [0.45.1](https://github.com/Kleinrat/MoonFriction/tree/534ce8376c8020ba4a4af84603e721d67979ec23) 的差异，并验证跨版本外键索引。

```sh
previous=$(mktemp -d)
git archive 534ce8376c8020ba4a4af84603e721d67979ec23 | tar -x -C "$previous"
(cd "$previous" && moon update && sh scripts/build.sh)
python scripts/test_upstream_v1.py --local "$previous" --baseline-0451 --report work/upstream-0451.json
python scripts/test_index_field_migration.py --baseline-cli "$previous/scripts/cli.mjs"
```

`--baseline-0450` 要求精确重现旧版的三处额外失败。当前版必须读对上游 `test_date.py` 第 23 行的英文序数日期、`test_time.py` 第 28 行的 12 小时时钟，以及 `test_number.py` 第 102 行带尾句点的非裸数字。前两项使用 `format: "any"`。第三项声明逗号小数点，尾部句点可作为后缀移除，处于数字之间的未声明句点仍须拒绝。

复核 [0.45.2](https://github.com/Kleinrat/MoonFriction/tree/8ce972728c3cf3867ec55a87119550c288380990) 的两个拒绝项，可在同一工作环境执行以下命令。

```sh
prior=$(mktemp -d)
git archive 8ce972728c3cf3867ec55a87119550c288380990 | tar -x -C "$prior"
(cd "$prior" && moon update && sh scripts/build.sh)
python scripts/test_upstream_v1.py --local "$prior" --baseline-0452 --report work/upstream-0452.json
```

## 哪些测试进入分母

输入来自 [frictionlessdata/frictionless-py v5.21.0](https://github.com/frictionlessdata/frictionless-py/tree/c08fa29cb0708427ae65bb689ded8e2691078a82/frictionless/fields/__spec__)，提交 `c08fa29cb0708427ae65bb689ded8e2691078a82`。上游标注 [MIT 许可](https://github.com/frictionlessdata/frictionless-py/blob/c08fa29cb0708427ae65bb689ded8e2691078a82/LICENSE.md)，版权归 Open Knowledge Foundation（2020）。脚本从本地安装的 `frictionless==5.21.0` 读取测试文件，逐份检查 16 个 Git blob ID，缺文件、增删文件、版本或摘要不符时停止。仓库不附带上游测试文件。详细报告含原始参数及上游 MIT 声明，可在本地生成或从 Linux CI 的原生程序测试产物中查阅。

只提取每份 `test_<类型>.py` 的 `test_<类型>_read_cell` 参数表，共 343 行。脚本按以下顺序选择，每条记录只归一类。其他测试函数、文件加载、包校验和写出行为不属于这 343 行。

| 处理 | 条数 | 理由 |
| --- | ---: | --- |
| 排除 `list` | 16 | 该扩展不在所测 v1 字段类型内 |
| 排除非字符串来源 | 96 | Python 原生对象没有唯一的 CSV 物理文本 |
| 排除 `fmt:` 和 `invalid` | 14 + 3 | 分别是上游标注废弃的前缀及专门构造的无效格式名称 |
| 纳入其余文本 | 214 | 包括非法文本、空串、自定义选项和解析后与参考有差异的输入 |

本地报告以字段类型和参数所在文件行号标识样本。`excluded` 列出每条排除的理由，`cases` 保留字段、原文、两端结果、CSV 文件对应的资源及数据行号。

## 如何判定

1. 从语法树读取参数，只解码字面量及固定的日期、时区、时长和十进制构造器。先核对 Python `Field.read_cell`、上游期望与错误类型。空串须返回无错误的缺失值。
2. 在独立临时模块按策略调用 `FieldPolicy::Frictionless5.parse_table_schema` 或 `parse_table_schema`，再调用 `TableSchema.validate`，直接检查每条结果的 `Cell` 变体与值。十进制比较数值，时长按总月数和秒数比较，结构化字段比较解析后的 JSON。带偏移的时间换算到 UTC，未带时区的参考值保留原样。这里的时钟样本没有跨午夜偏移。
3. 将同一描述符的输入分组，生成含 44 张 CSV 的临时数据包。另加一列样本编号，避免空串成为空行。用 Python `Package.validate` 和各 MoonFriction 命令核对退出结果、资源、字段、错误类别、逻辑行及文件行。另核对两个告警的代码、字段和文件位置，严格模式下不能出现这两个告警。每条输入只占一行，首行为表头。内存入口只汇总没有错误的表，外存入口须报告全部表。
4. 再将读值一致的有效行单独组包，要求整包通过。新增差异、旧差异消失、错误位置改变、旧版反例未按预期重现都会令脚本失败。若修改了兼容策略，需重新核对每个样本和差异原因。

## 0.45.1 的七项差异逐条判定

七项都属于[声明的字段类型](SCOPE.md)。下表保留 0.45.1 与 0.45.2 的历史结果。0.45.4 严格读取与 0.45.2 在这七项上的结果相同。默认兼容读取对 `datetime:15` 和 `geojson:33` 采取上面的告警处理，其余五项结果不变。每行编号对应上述固定提交中 `test_<类型>.py` 的行号。下表的“应有行为”区分规范要求与互操作选择。参考列为 Frictionless 5.21.0 实际读值。

| 编号、格式与原文 | 应有行为及依据 | 参考读值 | 0.45.1 → 0.45.2 |
| --- | --- | --- | --- |
| datetime:15，default，`2014-01-01T06:00:00` | [日期时间默认格式](https://specs.frictionlessdata.io/table-schema/#date-time-datetime)要求 UTC。原文未给时区，不能认定是 UTC | 保留无时区时间 | 拒绝 → 仍拒绝。已约定 UTC 的列可显式选用 [assume-utc](TEMPORAL-POLICY.md) |
| datetime:28，any，`2014-01-01T06:00:00` | 同一条款允许 any 按可解析日期时间处理，保留时区缺失 | `2014-01-01T06:00:00` | 拒绝 → 与参考一致 |
| datetime:30，any，`10th Jan 1969 9 am` | 同上。英文序数和 12 小时制组合是与参考互操作的选择 | `1969-01-10T09:00:00` | 拒绝 → 与参考一致 |
| datetime:39，`%d/%m/%y %H:%M`，`21/11/06 16:30` | 显式格式遵循 [strptime](https://docs.python.org/3.12/library/datetime.html#strftime-and-strptime-behavior)，无时区指令就不推定时区 | `2006-11-21T16:30:00` | 末尾添加 `Z` → 与参考一致 |
| geojson:33，topojson，`{"type":"LineString","arcs":[42]}` | [地理字段](https://specs.frictionlessdata.io/table-schema/#geojson)指向 [TopoJSON 第 2 节](https://github.com/topojson/topojson-specification#2-topojson-objects) 及 [第 2.1.4 节](https://github.com/topojson/topojson-specification#214-arc-indexes)。单元格作为完整文档，索引 42 需要包含它的拓扑及弧表 | 接受几何片段 | 拒绝 → 仍拒绝。片段可作为拓扑内的成员，单独提供无法解析引用 |
| integer:21，default，`" 01 "` | [整数](https://specs.frictionlessdata.io/table-schema/#integer)的词法及下述空白处理，保留整数类型 | 整数 1 | 拒绝 → 整数 1 |
| number:28，default，`" 01 "` | [数值](https://specs.frictionlessdata.io/table-schema/#number)的十进制词法及下述空白处理 | 十进制 1 | 拒绝 → 十进制 1 |

数字两端只处理 [XML Schema 空白](https://www.w3.org/TR/xmlschema-2/#rf-whiteSpace)中的空格、制表符、回车和换行。这是数字转换约定，缺失值仍先按原文匹配。不能据此推断支持任意 Unicode 空白、数字中间空格或货币前缀。Python 接受的部分不换行空格输入仍超出该策略。

补充反例不计入上述 214 项。[字段策略测试](../src/core/field_policy_wbtest.mbt)检查同一数据在两种读法下的约束与键。[几何对象测试](../src/core/topology_fragment_wbtest.mbt)核对独立几何的坐标和弧下标。[日期时间](../src/core/temporal_formats_wbtest.mbt)检查闰年、范围和无时区键与 UTC 键的区分。[拓扑测试](../src/core/geography_exchange_wbtest.mbt)同时检查完整拓扑、反向索引及接近整数的小数。`1e-5000` 不得下溢为 0 后通过。[数字测试](../src/core/numeric_lexical_wbtest.mbt)检查错位空白及约束。这些检查只证明相应输入的行为，无法证明完整标准符合性或外部采用。
