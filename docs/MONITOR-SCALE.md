# 在有限内存下连续核对大表

订单总数没变，原来的编号却可能没有补齐。用同一份[监控计划](CSV-MONITOR.md)加上 `--external`，可以在磁盘上计算数量基线、查找缺失编号、追踪多表引用，持续记录哪些问题仍未解决。

## 运行

下载 [0.35.0 离线复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.35.0/MoonFriction-0.35.0-transit-replay.zip) 并解压，使用包含 `node:sqlite` 的 Node.js 24。源码用户先运行 `moon update` 和 `sh scripts/build.sh`。Windows 用户也可使用 [x64 命令包](zh/windows.md)。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --external --memory-mib 16 --history receipts > report.json
node -e "for (const r of require('./report.json').timeline) console.log(r.delivery,r.status,r.active_count,r.counts.missing,r.examples_truncated)"
```

内置小样例共有九次交付，三次出现问题，最后恢复，退出 0。要让历史上发生过的异常也导致退出 1，增加 `--fail-on-history`。退出 2 表示运行未完成，先查看标准错误。回执和 `--expect-history` 的用法与[内存模式](CSV-MONITOR.md)相同，可跨模式验证。回执目录须支持硬链接。需要指定临时盘时使用 `--temp-dir` 和一个已有的可写目录。

### 判断影响范围

先读 `open_periods`，再看各次交付的 `active_count`。磁盘模式的 `timeline[i].counts` 给出完整计数。`missing` 是缺失的主表编号数，`affected` 统计有下游影响的根，`affected_pairs` 按根与受影响记录的组合计数。不同根可能影响同一行。`opened`、`resolved` 和 `recurring` 以问题为单位，一条记录可能同时涉及缺号、分组下降和引用断链。

当 `examples_truncated` 为真时，数组仅供定位。每类最多 50 个样例，还可能更少。每次交付的问题样例和关联样例各有 2 MiB 预算。不要用样例数组长度代替总数，也不要把潜在影响当作实际损失。

## 复现实验

在 macOS 或 Linux 上使用 Python 3.9+ 运行。先用默认规模核对环境，再按需运行大规模测试。脚本自行生成合成数据，复验失败会以非零状态退出。

```sh
python3 scripts/test_monitor_external.py
python3 scripts/benchmark_monitor_scale.py --sizes 10000 1000000 10000000 > monitor.jsonl
python3 scripts/benchmark_monitor_burst.py --rows 1000000 > burst.json
```

下面两组历史测量来自 0.34.0。0.35.0 加入了可选持久化，见[增量与全量对照](MONITOR-INCREMENTAL.md)。

**八次交付。** 四份不同的订单文件构成八个快照，发运和包裹表各有三条记录。按租户与订单编号组成主键。前三次使用同一完整文件建立基线，第四天依次漏交两条、补交一条、补全。第五天用两条新记录替换原编号，保持总量和分区数量不变，最后恢复原文件。

在千万行测试中，B 租户的 `04999997` 占物理第 10,000,000 至 10,000,001 行，`04999998` 占第 10,000,002 行。首次缺失时，两条发运记录直接断链，两条包裹记录有潜在影响。补交一条后仍有一条发运断链。等量替换时，两个旧编号再次缺失。Python 使用 `csv` 流式读取四份文件，独立核对编号、物理行、数量、关联路径、复发和历史摘要链。输出中 `python_csv_verified` 和 `receipts_verified` 应均为真。

| 每份完整订单行数 | 八次交付墙钟时间 | 监控进程峰值 RSS | 可见临时文件采样峰值 |
|---:|---:|---:|---:|
| 10,000 | 0.417 秒 | 74.98 MiB | 2,613,784 字节 |
| 1,000,000 | 15.657 秒 | 170.36 MiB | 260,866,704 字节 |
| 10,000,000 | 132.823 秒 | 161.59 MiB | 2,654,275,352 字节 |

[实测原始记录](benchmarks/monitor-0.34.0.jsonl) 来自 macOS arm64、Node.js 24.22.3，每种规模新启进程，`--memory-mib 16`，V8 老生代上限 256 MiB。时间包含回放和回执写入，数据生成与 Python 复核单独计时。使用 `wait4` 记录进程峰值，每 100 毫秒采样可见临时文件，排除输入、回执和已解除目录链接的文件。未清空系统缓存。这是单机观测，不能用来推算任意业务数据的内存和磁盘上限。

**百万分组同时消失。** 另一组[压力测试](benchmarks/monitor-burst-0.34.0.json)以每条记录一个分组构造五次交付。空表只保留表头，补齐后再交一次空表。100 万个缺号、100 万个分组下降和 1 个总量下降共计 2,000,001 项，恢复数和复发数都应为 2,000,001。末次仍异常，监控命令预期退出 1。实测 26.177 秒，峰值 215.53 MiB。

## 资源取舍

- MoonBit 解析 CSV，识别记录身份和引用，使用[单窗口统计](../examples/window-consumer/main.mbt)计算中位数与绝对偏差中位数。Node.js 把键、行范围、引用和问题历史存入临时 SQLite 库。按分组有序归并，为历史缺席的组补零，避免把全部分组装入内存。
- 每个周期保留最近两个合格版本的行索引以处理同日修订，更早的窗口成员仅保留分组计数。复用前检查输入摘要。默认在进程结束后删除临时库，下次从原文件重新回放。加 `--state-dir` 可以保留检查点。输出按交付分段写入，先完成全部校验和回执核对。
- `--memory-mib` 取 1–256，默认 4，调节数据库缓存和单条记录缓冲。进程还需要 V8 和 SQLite 工作内存。单条 CSV 记录扫描上限为 `65536 × max(1, floor(M/4))` 个 Unicode 码点，单行投影键、分组及引用合计最多 M MiB。物理行号最大 2,147,483,647。
- 临时空间随不同键的数量、活跃周期、关联展开和异常历史增长。先在目标机器小规模试跑，预留输入及临时空间。大量多对多影响可能比示例更慢、更占磁盘。异常中断后检查临时目录是否有残留。计划大小、交付次数和表关系数量仍受[计划限制](CSV-MONITOR.md)约束。
