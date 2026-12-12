# 把对账异常安全地交给下游

要给同事一张能筛选的表，用 CSV。要让审阅工具定位到源文件的具体行，用 SARIF。CSV 保留原始编号，SARIF 省略编号和原文，但会包含文件路径和物理行范围。转发前检查这些信息是否适合公开。

以下命令从源码根目录运行，也可在解压后的离线复验包中跳过构建。使用 Node.js 24。

```sh
moon update
sh scripts/build.sh
node scripts/cli.mjs reconcile examples/iana-tzdb/countries.csv examples/iana-tzdb/memberships.csv --key country country --format csv > issues.csv
node scripts/cli.mjs reconcile examples/iana-tzdb/countries.csv examples/iana-tzdb/memberships.csv --key country country --format sarif > issues.sarif
```

两份报告都应列出两个未被引用的国家编号对应的行。它们只产生提示，命令退出 0。[用独立工具查看源文件位置](RECONCILIATION-EXCHANGE.md)

| 退出码 | 下游处理 |
| --- | --- |
| 0 | 报告完整，可能有未引用的台账项 |
| 1 | 报告完整，存在编号缺失、重复或歧义等问题 |
| 2 | 调用、输入或写出失败，丢弃目标文件并查看标准错误 |

0.40.0 的 CSV 导出遇到文件末尾坏引号时，会把 JSON 错误写入重定向文件。现在两种格式都先将报告写到私有临时目录，读完两表并关闭报告文件后才向标准输出复制。输入或暂存失败不会发送报告。下游在复制过程中主动中断时，已经收到的字节无法撤回。Shell 的 `>` 会立即截断已有文件，替换生产报告前请先写入新文件、检查退出码。

## 为什么不需要保留所有明细

Node 每次读取 64 KiB，MoonBit 只维护主表键索引、当前记录和分组统计。遇到异常就交给编码器，结束时再按插入顺序写未引用的台账项。所有分类共用相同的行号和判定。对没有关联证据的 SARIF 条目复用同一条规则的固定部分，实际行号逐条填写。具有关联行的条目保留完整证据。暂存使用 256 KiB 缓冲，单条更大的输出直接写入临时文件。复制结果时等下游消费后再复用 64 KiB 缓冲。

- 每份输入仍限 16 MiB。主表不同编号数、单个超长键与原始值的保留都会影响内存。需要能容纳整份报告的临时空间，异常密集时报告可能大于输入。
- `--max-examples` 只控制 JSON 报告样本。CSV、SARIF 始终输出全部发现。强制终止进程或断电仍有遗留临时文件的可能。
- 在 MoonBit 中运行 `moon run examples/export-consumer --target js`。[示例](../examples/export-consumer/main.mbt)用小字符串方便查看。生产环境应使用私有文件等可丢弃的接收端。构造时就可能写出表头，任何读取、写入、`feed`、`finish` 失败后都应放弃结果。完整报告可能包含业务错误。
- 浏览器仍使用批量表，Native 命令提供 JSON。以下实验只覆盖 Node 命令。

## 和 0.40.0 使用相同输入

[原始记录](benchmarks/export-memory-0.41.0.json)来自 macOS arm64、Node.js 24.22.3。每次使用新进程，四轮交替先后顺序。按 `wait4` 统计子进程峰值 RSS，中位数含程序启动、解析、暂存和标准输出到文件。数据生成、Python 回读和额外的堆限制复跑不计时。每条明细都带逗号和引号内的 CRLF。主表只有一个编号，不能据此推断百万不同主键的占用。

| 明细行 | 缺失项 | 格式 | 旧版 → 新版 RSS 中位数（MiB） | 输出字节 |
| ---: | ---: | --- | ---: | ---: |
| 1,000,000 | 0 | CSV | 456.297 → 71.257 | 108 |
| 1,000,000 | 0 | SARIF | 456.765 → 72.680 | 1,294 |
| 100,000 | 90,000 | CSV | 279.321 → 101.453 | 6,200,120 |
| 100,000 | 90,000 | SARIF | 188.789 → 89.109 | 25,731,305 |

在 macOS 或 Linux 中，用 Python 3.9+ 运行以下命令。假设 0.40.0 位于相邻目录且已构建。省略 `--baseline-cli` 可仅测当前版本。

```sh
python3 scripts/test_stream_exports.py --stress --baseline-cli ../MoonFriction-040/scripts/cli.mjs
python3 scripts/benchmark_export_memory.py --baseline-cli ../MoonFriction-040/scripts/cli.mjs > export-memory.json
```

验证先用 Python CSV 读出输入与物理行，再逐条检查 CSV 或 JSON 报告内容、数量、顺序和文件名，最后比较两版完整输出摘要。额外的 48 MiB 限制只约束 V8 老生代，不代表进程峰值。压力测试覆盖 12 万条异常、跨块的 UTF-8、长于缓冲区的多字节键、坏引号、末尾非法字节、管道中断和写入限额。机器、运行时和后台负载都会影响读数，CI 检查结果和失败行为，不设跨机器耗时排名。
