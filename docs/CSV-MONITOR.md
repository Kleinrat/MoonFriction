# 连续交付监控与补交复核

小幅修订大表时，可以[只重算受影响的行和关联记录](ROW-DELTA.md)。需要确认换号或下架的依据时，使用[身份和审批复核](CSV-EVIDENCE.md)。

同样是少了两条记录，夜班交接、商品下架和文件漏传的处理方式可能不同。先选择可比的交付周期，再决定是否要求编号跨期保留。命令会回放计划内的全部交付，给出每次变化和当前仍待处理的问题。

`timeline[i].causes` 分开列出观察结果、可能原因和排查动作，见[异常归因](MONITOR-CAUSES.md)。[外部对照](MONITOR-PEERS.md)说明了按键差异、单批外键校验和跨期判断各自能回答的问题。

持续接收新数据时，加 `--external --state-dir state`。再次运行会核对原始文件和检查点，仅计算新追加的交付。回执可单独启用。示例、写入中断和恢复步骤见[增量计算](MONITOR-INCREMENTAL.md)。

## 七天示例

在 [离线复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.37.0/MoonFriction-0.37.0-transit-replay.zip) 解压目录运行，需 Node.js 24。源码用户先运行 `moon update` 和 `sh scripts/build.sh`。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --history receipts
python3 scripts/test_csv_monitor.py
```

[计划](../examples/csv-monitor/plan.json) 包含三个表，七个日期，共九次交付。`timeline` 按日期和修订号排列。先看 `flagged_deliveries` 和 `open_periods`，再按 `delivery` 找到问题。

| 交付 | 预期 | 如何判断 |
|---|---|---|
| 12 月 1–3 日 | warming_up | 积累三个合格样本，仍检查键与引用 |
| 4 日第 0 版 | alert | 北区 002、003 消失，两个订单直接断链，两个包裹可能受影响 |
| 4 日第 1 版 | partial_recovery | 只补回 002，003 和相关订单仍待修复 |
| 5 日、6 日 | recovered、normal | 全部恢复后再收到正常批次 |
| 7 日第 0 版 | recurring | 总数没变，原来缺失的编号再次消失，`recurring` 标明上一次出现时间 |
| 7 日第 1 版 | recovered | 本次修复后，再无未解决问题 |

三次交付触发告警，最终退出 0。若要求整段历史从未出错，加 `--fail-on-history`，同一示例退出 1。默认只要任何周期仍有问题未解决就退出 1。配置错误、文件无法读取、超过限制或历史不符退出 2，不能将它们计为检查通过。

## 改成自己的数据

1. 把各期完整 CSV 放在计划目录下。`tables` 第一项指定监测总量和分组的主表，`keys` 定义各表的单列或复合身份。`relationships` 的字段顺序见[多表追踪](CSV-TRACE.md)。`groups` 指定主表的分组列，如地区、班次。
2. `snapshots` 按日期升序，每个日期的 `revision` 从 0 连续递增。`files` 给出每张表的相对路径。补交时追加一份**完整修订快照**，保留原文件。只把遗漏的几行作为整张新表会产生额外缺失。
3. `cycle` 取 `all` 时共用一个窗口，`weekday` 时只和相同星期几比较（按 UTC 日期计算），`business` 时每次还须填写 `period`，例如 `月末`。同一天的修订必须属于同一周期。
4. `identity: stable` 适用于应持续存在的业务编号，会对比最近一次合格快照，报告缺失键、物理行和连续缺号。每日编号自然轮换的流水选 `rotating`，不因单纯换号报警。两种模式都检查重复身份和引用异常。合理下架也可能触发稳定编号告警，需由业务人员核实。
5. `window` 取 2–64，`min_history` 取 2 至窗口长度，`min_drop` 为正整数，`mad_multiplier` 取整数 0–100。先用历史数据回放再确定阈值。

## 哪些数据进入基线

各周期独立保存最近的合格日期。同日多次交付都只与更早日期比较，只有该日最后一版合格时才占一个窗口位置。告警批次不会降低下一次的比较基准。`baseline` 列出实际采用的批次。

主表总量和每个分组分别计算。缺席的分组按零行处理。设历史中位数为 M，历史计数与 M 的绝对偏差的中位数为 MAD。仅当 `M - 当期行数 >= min_drop` 且 `M - 当期行数 > mad_multiplier × MAD` 时触发数量告警。样本不足时 `volume.ready` 为假。历史数量异常只能提示风险，不能证明实际漏传。

`opened`、`resolved`、`recurring` 记录问题身份，`missing` 和 `relationships` 提供证据，`affected` 列出关联影响。已知断链的子记录消失、身份冲突或引用变空时，`unverified_references` 保持待核实，直至该子记录能唯一匹配有效对象。缺失主键若变成重复键，见 `unverified_missing_keys`。此时优先修复身份冲突。

## 固定历史输入

`--history DIR` 在支持硬链接的本地文件系统中逐条追加回执。每份回执记录规则摘要、快照说明、各输入文件的 SHA-256 和前一份回执摘要。重复执行相同计划不会重复写入。请保留全部输入文件，回执不保存 CSV 或缓存判定。

把成功运行返回的 `history_sha256` 存在独立可信的地方，下次追加时检查已有历史末尾的摘要。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --history receipts --expect-history "$TRUSTED_SHA256"
```

历史前缀不符或被缩短会报错。摘要链没有签名，若攻击者能同时改写回执和外部摘要就无法提供真实性保证。更换策略时另建目录。按需由 CI 或定时任务调用，命令自身不驻留。

## 规模与独立复验

默认内存模式保留完整明细，每个 CSV 至多 16 MiB，两期合计至多 64 MiB，沿用内存追踪的图限制。历史最多存 10 万个分组计数，时间线条目合计最多 32 MiB。

大表加 `--external`，临时索引和问题历史存放在磁盘，时间线分段写入。各次交付的 `counts` 保留完整计数，样例有数量和字节限制。遇到 `examples_truncated: true` 时按计数判断规模。历史回执可跨模式使用。两种模式的计划均至多 1 MiB、1000 次交付、64 个周期、256 张表、1024 条关系。详见[千万行实测与资源限制](MONITOR-SCALE.md)。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json --external --memory-mib 16 --history receipts > report.json
```

- `python3 scripts/test_monitor_external.py` 检查跨模式回执、同日修订、疑似恢复、超过 16 MiB 的跨行 CSV 和超过 10 万个分组的监控。
- `python3 scripts/test_monitor_series.py` 以独立 Python 计算核对三种周期及两种身份策略的 572 次交付。
- `python3 scripts/test_monitor_transit.py work/transit-replay` 需要先按[公交复验说明](TRANSIT-REPLAY.md)下载五份归档。五期原始站点表在示例阈值下没有告警。另从第四期人工删除 50 个类型 3 的站点，检查下降、同日补交和下一周期。[记录](benchmarks/monitor-transit-0.35.0.json)
- 只需在自己的 MoonBit 项目中检查数量时，可使用 [review_volumes 示例](../examples/history-consumer/main.mbt)，运行 `moon run examples/history-consumer --target wasm-gc`。
