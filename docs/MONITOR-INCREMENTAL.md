# 让下一批交付接着算

小幅修订大表时，可以[只重算受影响的行和关联记录](ROW-DELTA.md)。需要确认换号或下架的依据时，使用[身份和审批复核](CSV-EVIDENCE.md)。

`csv monitor --external --state-dir DIR` 在两次命令之间保留行索引、分组窗口、问题历史和时间线。收到新文件时，再运行一次命令，仍然传入从第一批开始的完整计划。程序先核对旧交付，再计算追加部分。它按交付批次增量运行，不会常驻监听目录。

## 用九次交付试一次

使用 [0.37.0 离线包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.37.0/MoonFriction-0.37.0-transit-replay.zip) 与 Node.js 24，或在源码根目录运行 `moon update` 和 `sh scripts/build.sh`。下面的命令使用全新的 `state` 和 `receipts` 目录。先回放前六次，模拟退出后又收到三次交付。计划中的文件相对于计划所在目录解析，所以短计划与原计划放在一起。

```sh
node -e "const p=require('./examples/csv-monitor/plan.json');p.snapshots.length=6;require('fs').writeFileSync('examples/csv-monitor/first-six.json',JSON.stringify(p),{flag:'wx'})"
node scripts/cli.mjs csv monitor examples/csv-monitor/first-six.json --external --state-dir state --history receipts > first.json
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --external --state-dir state --history receipts > next.json
node -e "const r=require('./next.json'); console.log(r.incremental,r.timeline[7].causes.findings.map(x=>x.pattern),r.timeline[8].status)"
```

`reused_deliveries` 应为 6，`computed_deliveries` 为 3。第八次出现 `equal_count_replacement` 和 `recurring`，第九次为 `recovered`。再次运行第二条监控命令将复用 9 次，重算 0 次。`verified_history_files` 按已核验的历史文件路径计数，`indexed_files` 统计本次新建索引的文件数。同一文件出现在多次交付中，已有索引仍可用时能复用。去掉顶层 `incremental` 计数后，与相同设置下从头运行的磁盘报告逐项对比。

[异常原因与排查步骤](MONITOR-CAUSES.md) · [计划字段与退出码](CSV-MONITOR.md) · [外部工具对照](MONITOR-PEERS.md)

## 数据修订、并发和故障

- 保持历史 CSV 可读且内容固定。每次启动都会读取索引和历史文件计算 SHA-256，并逐次核对计划与回执链。即使字节数和修改时间相同，内容改动也会被拒绝。运行中请勿覆盖文件。补交使用新文件名和更高的当天 `revision`，保留原条目。
- 同一目录只允许一个写入者。SQLite 写锁保护检查与提交。追加时先复制一代索引，支持时使用文件系统克隆。新索引关闭、同步、核验后才通过事务切换。中断后用原计划重试，未提交的整次运行需要重算。提交后若输出被截断，可用同一计划再次输出。退出 1 代表有效的异常报告，检查点也会保存。历史、策略或校验错误退出 2，不应据此判定业务正常。
- `--history` 是独立的输入回执目录，放在状态目录之外。可将上次的 `history_sha256` 保存在可信位置，下次用 `--expect-history` 核对回执末端。回执与检查点分开提交。若写到一半失败，回执可能领先，先对照原计划独立重算并核对已写回执，再按真实末端摘要重试。勿直接取消固定摘要或删除回执来跳过差异。
- 使用自己控制的专用空目录和支持锁的本地磁盘，保护目录权限。状态含业务编号和历史，摘要只能检出非同步变化，不能鉴别同时被人改过的控制文件与索引。更改策略、`--memory-mib`、回退计划、状态损坏或切换不兼容版本时，保留旧目录，指定全新的状态目录并从原始文件重建。可独立切换 `--fail-on-history`。
- 仍需为原始数据、索引副本、临时查询和增长的时间线预留空间。`--memory-mib` 控制缓存与记录缓冲，进程总内存还包含运行时、查询等开销。沿用[单行大小与计划限制](MONITOR-SCALE.md)。新交付即使只改一个值，未命中缓存的文件也须完整建索引。

## 可复验测量

```sh
python3 scripts/test_monitor_incremental.py
python3 scripts/test_monitor_causes.py
python3 scripts/benchmark_monitor_incremental.py --sizes 10000 1000000 10000000
```

最后一条需要 macOS 或 Linux 和足够的临时磁盘。默认只测一万行。使用[八次交付的合成数据](MONITOR-SCALE.md)，四份不同的订单 CSV，完整文件每份一千万行，另外两张小表各三行。第七次换掉两个编号，第八次恢复已有内容。各阶段单独启动进程。Python 独立读取原始 CSV，复核关键路径和回执。另有[五期 MBTA 站点与受控删行的回放](benchmarks/monitor-transit-0.35.0.json)。

| 千万行实验 | 耗时（秒） | 峰值 RSS（MiB） | 复用 / 计算交付 |
|---|---:|---:|---:|
| 首次保存前六次 | 71.574 | 185.72 | 0 / 6 |
| 全新回放八次，不保存状态 | 85.123 | 170.38 | 0 / 8 |
| 已有六次，追加一次等量替换 | 26.471 | 146.19 | 6 / 1 |
| 已有七次，追加一次修订 | 1.498 | 68.72 | 7 / 1 |
| 原样再运行 | 0.732 | 67.30 | 8 / 0 |

已有六次检查点时，两次追加共用 27.969 秒。若从零开始，连同首次建库一共 99.543 秒。最终状态约 954 MiB，克隆或复制过程可能另需一份索引空间。`fresh_eight.retained_state_bytes` 表示对照运行期间同一工作目录中原有检查点的占用，未被对照进程使用。临时采样排除了状态目录和已取消链接的文件。测量来自 macOS arm64、Node.js 24.22.3、16 MiB 缓存参数、256 MiB V8 老生代上限，未清空文件缓存，每个阶段一次，不能据此推断其他磁盘和数据分布的速度。[完整记录、输入与报告摘要](benchmarks/monitor-incremental-0.35.0.jsonl)
