# 从差分测试找到时间解析缺陷

0.37.0 会拒绝 `12:34:52.4143`，即使格式明确指定 `%H:%M:%S.%f3`。末位的 `3` 是格式中的固定字符，秒的小数部分是 `.414`。旧解析器把四位全部读进了 `%f`，后面的固定字符就匹配不上了。带小数秒的时区偏移 `%z` 也有相同问题。

我们先用未改动的 0.37.0 复现了这个问题，再用下面的生成器扩大检查范围。固定种子 `380038` 下，三类共 528 组输入中，旧版有 42 组与独立判据不一致，均来自时间解析。0.38.0 在同一批输入上差异为 0。42 是触发差异的输入数，多个输入能触发同一缺陷。两次实测的各类输入摘要相同。可以对照[旧版结果](../examples/mutation/0.37.0/report.json)和[新版结果](benchmarks/mutation-0.38.0.json)。

- [原始四行](../examples/mutation/0.37.0/baseline-datetime-129.json)缩到[一行](../examples/mutation/0.37.0/baseline-datetime-129.reduced.json)。旧版在逻辑数据第 3 行额外报告 `stamp / type`，删去无关行后，同一条记录变成第 1 行。
- [偏移量样例](../examples/mutation/0.37.0/baseline-datetime-131.reduced.json)中，`+000000.8680` 要按 `%z0` 匹配。另有[小数秒接日期](../examples/mutation/0.37.0/baseline-datetime-130.reduced.json)和[偏移量接日期](../examples/mutation/0.37.0/baseline-datetime-132.reduced.json)。
- 修复后，解析器先尝试长匹配，后缀无法匹配时再缩短小数部分。紧邻的变长数字可能有多种解释。例如本次 Python 3.9.6 的 `strptime` 将 `12:34:56.120240229` 按 `%H:%M:%S.%f%Y%m%d` 解析为 2402 年 2 月 9 日 12 时 34 分 56.12 秒。建议在这些字段之间显式加分隔符。本组差分核对通过与否及诊断，具体的归一化值另由 [MoonBit 单测](../src/core/temporal_formats_wbtest.mbt)检查。

## 执行和重放

在仓库根目录使用项目 MoonBit 工具链、Node.js 24 和 Python 3.9 或更新版本。Python 部分只用标准库。先执行项目构建，让依赖已在 `.mooncakes` 中可用。全量命令可用于本地和 CI。

```sh
sh scripts/build.sh
python3 scripts/test_mutation.py --out work/0380/mutation/ci
python3 scripts/test_mutation.py --replay examples/mutation/unique-second.reduced.json
python3 scripts/test_mutation.py --replay examples/mutation/0.37.0/baseline-datetime-129.reduced.json
```

第一条重放会编译无改动的基线和指定故障变体。出现 `unique-second reproduced` 且退出码为 0，表示变体仍能触发原差异，基线仍与判据相符。第二条重放没有注入故障，修复版应输出 `baseline agrees` 并返回 0。重放会重新计算独立判据并执行实际引擎。保存的输出只用于核对是否复现了原差异。

如本地含旧提交，可在不切换分支的情况下复查旧引擎。以下示例使用新的空目录。新旧版本依赖相同，测试适配器固定使用当前仓库的版本。

```sh
base=work/0380/mutation/source-037
mkdir -p "$base"
git archive 227fe1b9a0e96d083f5118bdda0be1ce0d5501ac src moon.mod package.json | tar -xf - -C "$base"
cp -R .mooncakes "$base/"
python3 scripts/test_mutation.py --source "$base" --probe-only --out work/0380/mutation/old
python3 scripts/test_mutation.py --source "$base" --replay examples/mutation/0.37.0/baseline-datetime-129.reduced.json
```

旧版两条 Python 命令都应返回 1，第二条应显示 `baseline reproduced`。如显示 `changed`，表示本次与判据仍有差异，但具体结果已变。只想检查新输入时，可在当前版本使用 `--probe-only --seed 379 --out work/0380/mutation/seed-379`。不同运行请分开输出目录。

## 0.45.1 增加解码错误分类检查

在下方七个 MoonBit 变体之外，`utf16-code` 让 Node 适配器重建异常，丢掉原始解码错误码。对 UTF-16LE 和 UTF-16BE 各检查完整数据、尾部截断、孤立字节。有效数据应继续通过，四个错误样例必须保留编码错误分类。运行器将两个最小反例写到输出目录，可用 `--replay` 分别重放。该检查覆盖的是宿主错误传播。

## 用故障变体验证检测能力

[运行器](../scripts/test_mutation.py)先对原始源码做差分，再为每个变体复制一份独立模块，在一个明确的位置替换一段 MoonBit 源码，重新编译成 JS，并通过 [Node 适配器](../scripts/differential.mjs)调用 `validate_json`。它没有修改产品工作区或过滤返回的错误。定位不到唯一替换点、编译失败、适配器异常、未检出预期方向的错误都会使测试失败。阴性对照额外加上数据行号至少为 1 的条件，在该输入域内不改变语义，200 组 Schema 输入全部一致。

每类前 128 组来自[原有生成器及独立判据](../scripts/differential_cases.py)。Schema 和日期时间各追加 72 组，覆盖精确小数边界、不同写法的相同整数、非基本多文种平面字符、缺失值、世纪闰年及相邻时间指令。Python 的整数、`Decimal`、字符串长度和集合、`datetime.strptime`、SQLite 的 `PRAGMA foreign_key_check` 分别提供预期结果。每类都检查无重复输入，并记录整组紧凑 JSON 的 UTF-8 SHA-256。此次本地记录使用 Python 3.9.6 和 Node.js 24.22.3。

| 实际注入的故障 | 出现差异的输入 / 该类总数 | 代表样例缩减前后数据行数 |
|---|---:|---:|
| [首行漏检必填](../examples/mutation/required-first.reduced.json) | 12 / 200 | 4 → 1 |
| [第二行漏检重复整数](../examples/mutation/unique-second.reduced.json) | 16 / 200 | 4 → 2 |
| [误将小数上限设为开区间](../examples/mutation/upper-exclusive.reduced.json) | 12 / 200 | 4 → 1 |
| [用 UTF-16 码元数计算字符长度](../examples/mutation/utf16-length.reduced.json) | 12 / 200 | 4 → 1 |
| [把所有能被 4 整除的年份算作闰年](../examples/mutation/leap-century.reduced.json) | 13 / 200 | 5 → 1 |
| [组合外键只比较第一列](../examples/mutation/fk-first-only.reduced.json) | 17 / 128 | 13 → 3 |
| [把缺失引用误报为断链](../examples/mutation/fk-reject-null.reduced.json) | 68 / 128 | 16 → 2 |

7 个指定变体全部检出。每个变体复用所属类的输入，表中各行不能相加当作不同输入数。该实验只测这组预选改动在 JS 目标上的可检出性，无法推算所有未知缺陷的检出率。

## 怎样保证缩减前后是同一个错误

[缩减器](../scripts/minimize.py)从大块删除逐步细化到单行，独立 Schema 允许删列，多表关系还可删除没有下游引用的叶表。保留表头，每张保留表至少有一条数据。每次候选都重新执行判据和引擎，保留通过方向及全部漏报、多报的资源、原始行号、字段、错误码和重复次数。故障变体的候选还必须在未改动的引擎上通过对照。即使新旧结果都为拒绝，若出现不同的诊断也能检测。

每个变体保存一个代表反例，优先选能改变整表判定的输入。若未改动引擎已出现差异，运行器先按类保存前四个原始与缩减反例，并以非零状态退出，避免把产品原有问题计入变体。输出目录包含 `report.json`、原始 `.json` 和 `.reduced.json`。两种反例文件都能传给 `--replay`。程序会重新读取缩减文件、验证差异签名，并再检查一次允许的删除操作。它只保证在这些操作下无法继续缩减，没有搜索所有更短的字符串或所有可能的输入组合。
