# 用 Frictionless 上游字段样本复验 Table Schema v1

[复验脚本](../scripts/test_upstream_v1.py)逐个对照 15 种字段的 214 条文本输入。0.45.1 与 Python 参考实现完全一致的有 **207 条**，包括 96 个非空值、27 个缺失值和 84 个类型错误。其余 7 条中，MoonFriction 多拒绝 6 条，另 1 条接受后附加了 UTC 标记。这组字段测试和[数据包导入实验](INTEROP.md)分别统计。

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

`--baseline-0450` 要求精确重现旧版的三处额外失败。当前版必须读对上游 `test_date.py` 第 23 行的英文序数日期、`test_time.py` 第 28 行的 12 小时时钟，以及 `test_number.py` 第 102 行带尾句点的非裸数字。前两项使用 `format: "any"`。第三项声明逗号小数点，尾部句点可作为后缀移除，处于数字之间的未声明句点仍须拒绝。

## 哪些测试进入分母

输入来自 [frictionlessdata/frictionless-py v5.21.0](https://github.com/frictionlessdata/frictionless-py/tree/c08fa29cb0708427ae65bb689ded8e2691078a82/frictionless/fields/__spec__)，提交 `c08fa29cb0708427ae65bb689ded8e2691078a82`。上游标注 [MIT 许可](https://github.com/frictionlessdata/frictionless-py/blob/c08fa29cb0708427ae65bb689ded8e2691078a82/LICENSE.md)，版权归 Open Knowledge Foundation（2020）。脚本从本地安装的 `frictionless==5.21.0` 读取测试文件，逐份检查 16 个 Git blob ID，缺文件、增删文件、版本或摘要不符时停止。仓库不附带上游测试文件。详细报告含原始参数，留在本地复查。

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

## 本组保留的七条差异

| 上游文件及行号 | Python 5.21.0 | MoonFriction 的处理 |
| --- | --- | --- |
| `test_datetime.py` 15、28 | 默认和 `any` 均接受缺时区的 ISO 时间戳 | 这两种入口均要求明确时区 |
| `test_datetime.py` 30 | `any` 可读英文日期加 12 小时制的本地时间 | 未提供时区，且超出支持的日期时间组合 |
| `test_datetime.py` 39 | 显式年月日、小时与分钟得到无时区的值 | 相同的日历和时钟分量产生带 `Z` 的比较键。使用前应先确认数据方约定，不能由此推断原文属于 UTC |
| `test_geojson.py` 33 | 接受带弧索引的独立几何对象 | 要求提供 Topology 根及可核对的弧表 |
| `test_integer.py` 21、`test_number.py` 28 | 接受两侧带空格的数字 | 裸数字默认保留空格并报告类型错误 |

这些结果针对固定版本的字段读取子集。输入参数来自上游，消费程序和复验由项目维护者运行。覆盖范围不能扩大到整套 v1 标准，也不能据此推断外部采用。
