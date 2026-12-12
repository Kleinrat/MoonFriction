# 低内存两表对账

对账只需要核对两张表里的编号时，可以直接运行 MoonBit 原生程序。它和 Node 入口调用同一个解析器、键索引和报告生成器。原生程序只输出 JSON。需要 CSV 明细、SARIF、Windows 便携包或其他命令时，请使用 [Node 版](RECONCILIATION.md)。

## 自己试一遍

在安装了 MoonBit 和 C 编译器的 macOS 或 Linux 上，从仓库根目录执行下面的命令。文件名中的 `.exe` 是 MoonBit 工具链在这些系统上的输出名。

```sh
moon update
moon build --target native --release examples/native-lookup
bin=_build/native/release/build/examples/native-lookup/native-lookup.exe
"$bin" reconcile examples/iana-tzdb/countries.csv examples/iana-tzdb/memberships.csv --key country country
```

预期 249 条国家目录记录、423 条关联全部匹配，未引用的两项是 BV、HM。再试 `examples/equipment-audit/master.csv` 和 `examples/equipment-audit/loans.csv`，把键改为 `--key 设备编号 设备号`。这一组有问题，退出 1。区分退出 0（未发现对账错误）、1（完整报告含对账错误）、2（输入或操作失败）。只有 `complete=true` 时才使用统计结果。系统读取失败的消息可能因平台而异。

重复使用 `--key 主表列 明细列` 组合多个字段，`--trim-keys` 仅用于允许忽略两端空白的业务。每类默认保留五条例子，可设置 `--max-examples 0` 只取统计。每份文件限 16 MiB，要求带表头的 UTF-8 逗号 CSV。请勿在读取期间改写源文件。

## 为什么内存会变化

- 原生入口每次读 64 KiB，最多留三个未完成的 UTF-8 字节到下一块。只移除文件起点的签名。解析器保留引号状态及物理行号，跨行字段不拆记录。
- 主表按页保存不同键。首项为 1 至 12 字节单列 ASCII 标识的页可把长度和字节存入同一块连续内存。较长或 Unicode 键回退到字符串。多列键逐分量相等才匹配。哈希碰撞、前导零、内嵌零字节均有反例。
- 首行的符号位记录是否已经被引用。只有同页出现跨行记录才分配尾行号数组。重复键的第二个位置仍按需保存。明细逐行处理，内存随不同主键数、键内容、最长记录和保留的例子数增长。

## 两个后端和三个外部工具

[原始测量](benchmarks/same-task-0.40.0.json)取自 macOS arm64，Node.js 24.22.3、Python 3.9.6、DuckDB 1.3.2、Polars 1.32.3、Frictionless 5.21.0。每格为五次新进程的 **耗时中位数 ms / 峰值 RSS 中位数 MiB**，五个入口轮流先跑。输入包括区域、商品编号、中文、引号和逗号。独立 CSV 读回检查所有缺失订单的行号和两个键分量。每轮含进程启动、读取和输出，解释器启动和库加载也计入。不能把短命令的数字外推到常驻服务、全部数据分布或其他平台。

| 订单 | 孤儿订单 | MoonBit Native | MoonBit JS | DuckDB | Polars | Frictionless |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,024 | 0 | 5.355 / 3.359 | 98.832 / 66.219 | 72.076 / 38.719 | 125.616 / 45.938 | 315.046 / 42.938 |
| 1,024 | 10 | 4.545 / 3.344 | 76.639 / 66.625 | 63.508 / 38.828 | 99.669 / 45.734 | 260.777 / 42.828 |
| 100,000 | 0 | 29.822 / 5.812 | 143.721 / 78.422 | 91.515 / 43.828 | 125.389 / 59.969 | 1443.116 / 55.375 |
| 100,000 | 1,000 | 30.443 / 6.656 | 144.913 / 80.781 | 89.420 / 44.734 | 118.999 / 60.828 | 1618.373 / 55.875 |

## 同一程序的两种运行方式

[九组新进程测量](benchmarks/native-lookup-0.40.0.json)各交替四轮，两端的退出码和 JSON 输出逐字节一致。沿用 [0.39 的输入和答案](SAME-TASK.md)，两场测量独立计时。`multiline` 每行都有带 CRLF 的引号备注，`catalog` 增加不同短编号，`burst` 有 90% 明细缺少匹配。原始记录里的 `candidate` 是本版 Node 入口。48 或 128 MiB 是额外测试使用的 V8 老生代上限，进程 RSS 可以更大。

| 样本 | 主表行数 | 明细行数 | 每类例数上限 | Node MiB | Native MiB | 峰值降幅 | 耗时 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| clean | 25,000 | 100,000 | 100,000 | 78.132 | 5.797 | 92.6% | 103.478 → 21.642 |
| orphans | 25,000 | 100,000 | 100,000 | 80.031 | 6.664 | 91.7% | 112.944 → 22.468 |
| multiline | 25,000 | 100,000 | 5 | 72.977 | 4.523 | 93.8% | 124.957 → 20.053 |
| multiline | 25,000 | 1,000,000 | 5 | 71.930 | 4.508 | 93.7% | 372.414 → 101.911 |
| catalog | 25,000 | 100,000 | 5 | 70.914 | 4.500 | 93.7% | 131.774 → 23.978 |
| catalog | 250,000 | 100,000 | 5 | 77.171 | 12.515 | 83.8% | 180.045 → 53.468 |
| catalog | 1,000,000 | 100,000 | 5 | 107.688 | 39.414 | 63.4% | 447.752 → 233.922 |
| burst | 25,000 | 1,000,000 | 0 | 75.875 | 4.430 | 94.2% | 244.976 → 80.504 |
| burst | 25,000 | 1,000,000 | 5 | 75.007 | 4.469 | 94.0% | 210.382 → 73.136 |

## 复验

```sh
sh scripts/build.sh
python3 scripts/test_reconcile.py --native
node scripts/test_lookup_parity.mjs --native
python3 scripts/test_native_bytes.py
python3 scripts/benchmark_lookup_memory.py --native "$bin" --rounds 1 > native.json
python3 scripts/check_lookup_evidence.py --replay native.json
python3 scripts/check_native_evidence.py
```

复测外部工具时，在独立 Python 环境中安装 `python -m pip install -r scripts/requirements-same-task.txt`，再执行以下命令。检查输入和结果摘要，时间和 RSS 允许变化。

```sh
python scripts/benchmark_same_task.py --native "$bin" --repeats 5 --check docs/benchmarks/same-task-0.40.0.json > peers.json
```
