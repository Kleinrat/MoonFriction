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

JSON 中的 `source.path` 相对于数据包目录，单表为文件名。文本与 SARIF 还会带上调用时指定的目录，便于编辑器定位。输入绝对路径时 SARIF 使用 `file:` URI，分享报告前请留意本地路径。

两种校验命令的默认输出为 JSON，可加 `--format text` 或 `--format sarif`。`--max-errors N` 限制展示数量，默认 100，接受 0 到 10,000。设为零仍计算总数。退出码 0 表示本次检查通过，1 表示有校验问题，2 表示参数、输入、资源或运行错误。自动化应先检查退出码，不能把空列表当作成功。诊断中 `row` 是数据记录序号，`source.startLine` 和 `endLine` 可用于查看带跨行备注的源文件。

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

[差分记录](benchmarks/native-exchange.json)涵盖 22 个合法包、24 个单项错误包、7 个保留差异。对比原生内存、原生外存、Node 内存、Node 外存及 MoonBit API。用 Python Frictionless 做参考，对部分组合键再用 SQLite 和 DuckDB 独立计算。保留差异有独立分类，不能用一致率代替完整标准认证。[脚本和生成规则](../scripts/test_native_exchange.py) · [CI 依赖版本](https://github.com/Kleinrat/MoonFriction/blob/v0.45.0/.github/workflows/ci.yml)

```sh
python3 -m pip install -r scripts/requirements-reference.txt duckdb==1.3.2
python3 scripts/test_native_exchange.py --binary "$BIN" --check --output exchange.json
python3 scripts/test_native_exchange.py --binary "$BIN" --replay exchange.json
```

复验请使用 Python 3.12。较旧的 Python 3.9 对 `%I` 的空格补位处理不同，例如 ` 9:05 PM`。可用 `--reference-python PATH` 指定装有 Frictionless 的独立 3.12 解释器。重放历史日期时，生成和重放命令均需另传 `--baseline-cli PATH`，指向[按历史步骤](INTEROP.md)构建的 `b2f5e1534883ca317d0a9ec5519853f921a5d31a` 版本的 `scripts/cli.mjs`，会重放旧实现误拒的中文日期并缩减反例。历史用例最终只剩一条 `2024年2月9日`，当前五条路径都应接收相应格式。出现新分歧时保留 `--output` 的输入与判定记录，在修改前后分别运行 `--replay`。
