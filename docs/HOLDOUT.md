# 两座机场的目录变更，会影响哪些跑道？

解压预编译的 [0.44.2 离线复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.44.2/MoonFriction-0.44.2-transit-replay.zip)，准备 Node.js 24 和 Python 3.9+。从源码运行时先执行 `moon update` 和 `sh scripts/build.sh`。

```sh
python3 scripts/holdout.py
node scripts/cli.mjs csv lineage examples/holdout/hohhot/plan.json
```

第一条命令离线回放 13 份锁定的差异，使用当前版本重新追踪四张 CSV，另用 SQLite 对照每条路径。看 `runway_trace`，可达的跑道有 4 条，关闭标记变化的只有 `235183`。第二条命令输出逐字段报告。沿 `roots[].affected[].target` 去查 `cells` 数组，能看到行号、前值和后值。数组下标从 0 开始。

## 哪些结论可以核实

[11 月 26 日快照](https://github.com/davidmegginson/ourairports-data/tree/a537e082ac8c8fe6ab509df1f128cc6704fe73c1)和[11 月 27 日快照](https://github.com/davidmegginson/ourairports-data/tree/a9426f7711df70678dfb745ceaa3d8891bf98328)中，呼和浩特两座机场的目录编号都保留了下来。用 IATA 代码当主键会把两个机场混为一条。

| 目录编号 | 机场类型变化 | IATA 变化 | 原 airports.csv 行号 |
| --- | --- | --- | --- |
| 27189 | large_airport → closed | HET → 空 | 85957 → 85959 |
| 525766 | medium_airport → large_airport | 空 → HET | 19960 → 19960 |

[数据字典](https://ourairports.com/help/data-dictionary.html)给出跑道的 `airport_ref` 指向机场 `id`。用这一引用核对 `airport_ident` 与 `ident`，四条引用稳定，复制值均一致。另在[映射文件](../examples/holdout/hohhot/plan.json)声明从机场类型到跑道关闭标记的复核关系。跑道 235183 的 `closed` 从 0 变为 1，见原 runways.csv 第 49592 → 49593 行。其余三条未变。报告行号指向截取的 CSV，`source_line` 指向原始文件。该案例是看过差异后挑选的，用于检验路径，不纳入独立预测成绩。目录变化不能确认实际运营状态或业务因果。

## 用时间留出检验告警规则

对 [OurAirports 公开数据](https://ourairports.com/data/)做回顾性实验。数据为公共领域。先固定 2026-11-17 至 11-30 的连续 14 个 UTC 发布日和[规则](../examples/holdout/rule.json)，再读取后续快照。规则只看相邻两期。如果编号消失、九个观察字段之一由非空变空，或 `ident` 改变，就发出复核提示。先冻结所有决定，再对照后三个发布日。编号重新出现或同一编号的同一字段恢复到变更前的文本，记作一次回退。新增编号没有前值，不参加分类。未触发提示的观察字段变动也进入统计。

| 三期窗口完整 | 发生回退 | 未观察到回退 |
| --- | ---: | ---: |
| 触发提示 | 0 | 30 |
| 未触发 | 0 | 85 |

另有 31 个事件观察期不足，含 7 个提示，全部排除。对于回退这一代理目标，这批样本中的命中率为 0/30，没有正例，召回率无定义。这个规则不适合直接拦截交付。回退也不等于上游承认数据出错。时间留出属于本地实验，未做第三方盲审或预注册。可用 `python3 scripts/test_holdout.py` 核对合成的恢复、漏报、窗口边界和篡改对照。

## 从原始数据重算

```sh
python3 scripts/holdout.py --cache work/airports --download
python3 scripts/holdout.py --cache work/airports
```

首行下载 14 份机场表和用于跑道案例的两份跑道表，按[来源清单](../examples/holdout/sources.json)逐份验证 SHA-256。第二行只读本地缓存。临时 SQLite 数据库与下载文件建议预留 1 GiB。两种完整运行均用当前 CLI 重做 13 次 `csv diff --key id`，独立核对总行数、增删、未变行数、原始行号及每个变更字段，核对锁定的回放文件，并直接从后续原始记录核实每个可判断的回退标签。四张示例表也需与原文件重新截取的结果逐字节一致。

[完整运行结果](benchmarks/holdout-2026-11.json)里 `mode` 为 `raw+sqlite`。默认离线模式 `frozen-pairs` 只对存档差异重算决定与标签，不会重新解析完整目录。两者应给出同一个 `decisions_sha256`。摘要用于检测文件和结果变化，不能证明实验时间或来源身份。
