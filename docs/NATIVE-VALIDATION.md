# 用单个程序检查数据包

解压 [原生 ZIP](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.45.0)，进入含有 `examples` 的目录。Windows PowerShell 把 `./moonfriction` 换成 `.\moonfriction.exe`。这几条命令不需要 Node、Python 或联网。

```sh
./moonfriction replay
./moonfriction validate examples/shop/datapackage.json --format text
./moonfriction validate-schema examples/producer/stations.schema.json examples/producer/stations.csv
./moonfriction infer examples/producer/stations.csv --schema-only
```

第一条在临时目录中复验订单错引、交付回执、站点数据与一场真实比分更正，结束时应见 `"ok":true`。在商店样例中，商品和订单各有两行。回放将订单 102 的商品改为 999，定位到 `orders.csv` 第 3 行，随后模拟生产者确认该文件的字节变动。更新后的回执能通过全量核验，订单仍违反外键规则。接收方要分别检查“是否收到指定内容”和“内容能否用于业务”。

## 把自己的表接进来

- `validate` 以包描述文件所在目录解析数据文件、schema 和 dialect。可使用包内相对路径、多文件资源、内联数据、JSON 和 CSV。校验字段类型、约束、主键、组合键和表间引用。本地外部文件声明字节数或摘要时，按路径顺序核对原始字节。内联资源没有独立文件字节，未执行这两项检查。输入应为稳定的本地普通文件，避免并发写入。不会下载远程引用或放宽路径检查。
- 自定义 profile 用 `--profile-schemas profiles.json` 提供本地 JSON 对象，按 profile 标识映射到规则。需要显式绑定隐藏文件时对每个名称重复传 `--bind-hidden NAME`，两种选项互斥。参见[支持范围](CONFORMANCE.md)与[已知差异](INTEROP.md)。
- `validate-schema` 适合单个 CSV，可传 `--dialect dialect.json`。自引用能在表内处理。若外键需要另一张表，报告 `foreign-key-scope`，请把两张表写入同一个包再执行 `validate`。
- `infer` 使用默认 UTF-8 CSV，前 100 条记录用于推断，扫描至文件末尾检查语法与列数。单条记录按 Unicode 标量计数，上限 1 Mi，样本最多 4 Mi 个 UTF-16 码元，表头最多 4,096 列。`--schema-only` 只写出规则对象。先复核编号前导零、金额精度、主键和必填约束，再把规则作为长期契约。

## 读懂结果和文件位置

两种校验命令默认输出 JSON，也可选 `--format text` 或 `--format sarif`。自动化先看退出码。0 表示通过，1 表示发现校验问题，2 表示未完成，此时从标准错误流读取 JSON。`--max-errors N` 限制展示数量，默认 100，接受 0 到 10,000。设为零仍计算 `error_count`，SARIF 在省略诊断时附加 `moonfriction.truncated` 提示。

- `resources[].rows` 按资源统计数据记录，各分片合计，跳过表头，跨行字段仍算一条。遇到字段错误时，内存模式可能省略出错的表，外存模式仍可列出该表读到的记录数。判断是否通过请看退出码和 JSON 的 `ok`。
- 诊断的 `row` 从第 1 条数据开始编号。`source.startLine` 和 `source.endLine` 指向所在文件的物理行。`source.path` 在包内相对于描述文件目录，单表为 CSV 文件名。
- 文本和 SARIF 定位时会补上调用参数中的目录。SARIF 的 `artifactLocation.uri` 通常相对于启动命令的工作目录，空格、`#` 和 `%` 会转义。若目录含 `..`，先按文件系统解析，避免把 `link/..` 指向错误的父目录。绝对路径使用 `file:` URI，分享前请检查其中的本地路径。原始来源仍在 `properties.source` 中。

## 同时检查大表与关联键

```sh
./moonfriction validate examples/shop/datapackage.json --external --memory-mib 4 --partitions 4 --max-errors 10 --errors-jsonl findings.jsonl
```

`findings.jsonl` 需为新文件名。通过时它为空。有问题时每行一条本轮有效诊断，包含未进入摘要的错误。字段错误可能暂缓相关的主外键检查，例如数量不是整数时，先修正类型再重跑，才能查出同一张表中的无效商品引用。`--temp-dir DIR` 可指定已存在且有足够空间的本地目录。安装报告前会重新读取并核对写入的内容摘要。若发生写入失败，保留原输入，换新路径重试，切勿依赖未完成的报告。

| 选择 | 适用条件与代价 |
| --- | --- |
| 默认内存模式 | 外部文件单份最多 16 MiB，合计 64 MiB。内联与 JSON 资源需在内存中解析，限制摘要个数不会限制校验时的所有分配。 |
| `--external` | 本地 CSV 和多段 CSV。流式解析，并在磁盘上排序和合并关联键。大 JSON 或内联资源应先转换成单独的 CSV。 |
| 两种模式 | 控制文档每份最多 4 MiB，引用文档合计最多 16 Mi 个序列化 UTF-16 码元。CSV 数据支持 UTF-8、UTF-16LE 和 UTF-16BE，UTF-16 默认按小端。 |

`--memory-mib` 为排序缓冲区预算，范围 1 到 256，默认 4。进程还需要解码、归并、记录、规则与诊断空间。`--partitions` 默认 1，可选 2、4、8 或 16，每个分区至少分配 1 MiB。超长记录会受预算限制。默认方言下，未用于约束、行规则或键的普通文本可以跳过内容分配，仍检查 CSV 结构和列宽。按类型化键分区，最终比较完整键，避免把散列碰撞当作相等。临时文件可能包含输入的敏感值，选用可信目录。

### 一千万行实际用量

下表来自本地 0.45.0 候选构建。发布 ZIP 由各平台 CI 另行编译。同一台 Apple 芯片 Mac 上运行 100 万商品和 900 万订单的合成数据，含超出 JS 安全整数范围的编号、引号及跨行字段。两条路径使用同一份输入，每次启动新进程，三轮中位数如下。独立 SQLite 核对得到 1,191 条异常，所有轮次均与之相符。[逐轮原始测量](benchmarks/native-external-0.45.0.json)

| 运行路径 | 用时 | 进程峰值 RSS | 临时文件峰值 |
| --- | ---: | ---: | ---: |
| 原生外存，4 MiB，单分区 | 53.445 秒 | 14.188 MiB | 1,146,160,594 字节 |
| Node 外存，同一预算 | 63.270 秒 | 251.781 MiB | 1,179,560,156 字节 |

临时文件统计不含输入、SQLite 对照库或最终诊断文件。结果只覆盖这组数据分布、机器与命令。大量重复键、更多错误和更慢磁盘都会影响结果。

在源码目录构建 JS 版本并准备原生程序，`BIN` 指向其路径。性能脚本使用 Unix 进程资源计数。在 macOS 或 Linux 上留出数 GiB 空闲空间。

```sh
sh scripts/build.sh
python3 scripts/benchmark_native_external.py --binary "$BIN" --rows 10000000 --memory-mib 4 --rounds 3 --compare-node --require-merge
python3 scripts/test_native_journal.py --binary "$BIN"
```

## 复核一致性与历史失败

[差分记录](benchmarks/native-exchange.json)涵盖 22 个合法包、24 个单项错误包和 7 个[保留差异](INTEROP.md#七个保留差异)。[脚本](../scripts/test_native_exchange.py)对比原生与 Node 两端的内存和外存模式，以及 MoonBit API 的 JS 导出。样本限本地 UTF-8 CSV、内嵌 schema 和方言。参考端用 Python 3.12 和 Frictionless 5.21.0，其中 6 个包还用 SQLite 和 DuckDB 复核组合键。

在源码根目录运行。先执行 `sh scripts/build.sh`，准备 Node.js 24，并将 `BIN` 设为原生程序路径。以下命令共用一个 Python 环境。

```sh
python3.12 -m venv work/exchange-env
PY=work/exchange-env/bin/python
"$PY" -m pip install -r scripts/requirements-reference.txt duckdb==1.3.2
"$PY" scripts/test_native_exchange.py --binary "$BIN" --check --output work/exchange.json
"$PY" scripts/test_native_exchange.py --binary "$BIN" --replay work/exchange.json
```

若分开安装依赖，主解释器需要 DuckDB 1.3.2，生成与重放命令都加 `--reference-python PATH`，指向装有 Frictionless 5.21.0 的 Python 3.12。选用此版本是为了复现 `%I` 对空格补位的处理，例如 ` 9:05 PM`。

`--check` 比较整份快照。遇到新分歧时保留 `--output` 文件，修复后用 `--replay` 单独复验。它会逐项重跑 `unexpected` 中的全部失败用例及对应实现，包括没有缩减样例的失败，再检查 `reduced` 中的所有缩减样例。若仍有意外分歧，命令会失败。上面的正常快照没有意外分歧，只重放一条已知差异 `2024-1-1`，预期输出 `{"replayed": 1}`。

要复核历史日期，在生成和重放时都加 `--baseline-cli work/baseline-018/scripts/cli.mjs`。按[历史版本构建步骤](INTEROP.md#复跑独立工具和旧版)准备该文件。旧实现误拒的样例缩减为一条 `2024年2月9日`，重放时还会验证当前五条路径均可接收。
