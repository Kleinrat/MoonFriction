# 用 Frictionless 上游字段样本复验 Table Schema v1

[复验脚本](../scripts/test_upstream_v1.py)逐个对照 15 种字段的 214 条文本输入。0.45.2 与 Python 参考实现一致的有 **212 条**，包括 101 个非空值、27 个缺失值和 84 个类型错误。默认日期时间缺时区和独立弧引用仍会被拒绝，理由见文末。这组字段测试和[数据包导入实验](INTEROP.md)分别统计。

## 复验

准备 MoonBit 1.0.0-rc3 或更新版本、Node.js 24 和 Python 3.12。在源码根目录执行以下命令。首次安装需要网络。Python 依赖仅供对照测试。

```sh
python3.12 -m venv work/upstream-env
. work/upstream-env/bin/activate
python -m pip install -r scripts/requirements-reference.txt
moon update
sh scripts/build.sh
python scripts/test_upstream_v1.py --report work/upstream-v1.json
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

用同一脚本复现 [0.45.1](https://github.com/Kleinrat/MoonFriction/tree/534ce8376c8020ba4a4af84603e721d67979ec23) 的差异，并验证跨版本外键索引。

```sh
previous=$(mktemp -d)
git archive 534ce8376c8020ba4a4af84603e721d67979ec23 | tar -x -C "$previous"
(cd "$previous" && moon update && sh scripts/build.sh)
python scripts/test_upstream_v1.py --local "$previous" --baseline-0451 --report work/upstream-0451.json
python scripts/test_index_field_migration.py --baseline-cli "$previous/scripts/cli.mjs"
```

`--baseline-0450` 要求精确重现旧版的三处额外失败。当前版必须读对上游 `test_date.py` 第 23 行的英文序数日期、`test_time.py` 第 28 行的 12 小时时钟，以及 `test_number.py` 第 102 行带尾句点的非裸数字。前两项使用 `format: "any"`。第三项声明逗号小数点，尾部句点可作为后缀移除，处于数字之间的未声明句点仍须拒绝。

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
2. 在独立临时模块调用本地库的 `parse_table_schema` 和 `TableSchema.validate`，直接检查每条结果的 `Cell` 变体与值。十进制比较数值，时长按总月数和秒数比较，结构化字段比较解析后的 JSON。带偏移的时间换算到 UTC，未带时区的参考值保留原样。这里的时钟样本没有跨午夜偏移。
3. 将同一描述符的输入分组，生成含 44 张 CSV 的临时数据包。另加一列样本编号，避免空串成为空行。用 Python `Package.validate` 和各 MoonFriction 命令核对退出结果、资源、字段、错误类别、逻辑行及文件行。每条输入只占一行，首行为表头。内存入口只汇总没有错误的表，外存入口须报告全部表。
4. 再将读值一致的有效行单独组包，要求整包通过。新增差异、旧差异消失、错误位置改变、旧版反例未按预期重现都会令脚本失败。若修改了兼容策略，需重新核对每个样本和差异原因。

## 0.45.1 的七项差异逐条判定

七项都属于[声明的字段类型](SCOPE.md)。每行编号对应上述固定提交中 `test_<类型>.py` 的行号。下表的“应有行为”区分规范要求与互操作选择。参考列为 Frictionless 5.21.0 实际读值。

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

补充反例不计入上述 214 项。[日期时间](../src/core/temporal_formats_wbtest.mbt)检查闰年、范围和无时区键与 UTC 键的区分。[拓扑测试](../src/core/geography_exchange_wbtest.mbt)同时检查完整拓扑、反向索引及接近整数的小数。`1e-5000` 不得下溢为 0 后通过。[数字测试](../src/core/numeric_lexical_wbtest.mbt)检查错位空白及约束。这些检查只证明相应输入的行为，无法证明完整标准符合性或外部采用。
