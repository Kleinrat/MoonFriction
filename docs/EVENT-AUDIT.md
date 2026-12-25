# 同一场比赛，比分表和进球表能对上吗？

```sh
python3 scripts/replay_score_correction.py
```

在[离线包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.44.8/MoonFriction-0.44.8-transit-replay.zip)解压目录执行，需 Python 3.9+ 和 Node.js 24。从源码使用时先执行 `moon update` 和 `sh scripts/build.sh`。命令用 MoonBit 核对主表和明细，再用 Python CSV 和 SQLite 分别读取并联结原始记录。

| 2024-06-27 乌拉圭对玻利维亚 | 赛果表 | 进球明细合计 | 复核结果 |
|---|---|---|---|
| [更正前](../examples/pair-audit/prior.csv) | 4 比 0 | 5 比 0 | 明细超出总数 |
| [更正后](../examples/pair-audit/fixed.csv) | 5 比 0 | 5 比 0 | 一致 |

两版都有 48,949 行赛果和 44,568 行进球明细。只数行不会报警。按日期、主队、客队共同定位到赛果表第 47,393 行，对应[五条进球明细](../examples/pair-audit/goals.csv)位于原表第 44,274 至 44,278 行。[赛事官方报道](https://copaamerica.com/en/news/uruguay-bolivia-victory-group-c-leader-darwin-pellistri)确认第 89 分钟的第五球。[上游在 2026-02-01 改动了一个值](https://github.com/martj42/international_results/commit/e2d26545024fa84c45b5d74d878f0a2632307428)。该更正已发生，本项目重放了历史数据，未参与更正。明细与汇总不符时，应由独立证据判定哪张表需要修订。

## 换成自己的主表和明细

```sh
node scripts/cli.mjs csv events examples/pair-audit/prior.csv examples/pair-audit/goals.csv examples/pair-audit/goalscorers.json
```

上例退出 1，换成 `fixed.csv` 退出 0。格式或规则错误退出 2。Windows 便携版把 `node scripts/cli.mjs` 换成 `moonfriction.cmd`。可用于按批次核对双方交接数量、按场次复核计分、验证获胜者属于参赛双方。MoonBit 库提供 `audit_event_totals(master, detail, rule)`，输入为两个 `LookupTable` 和 `EventAuditRule`。不需要 Node.js 或 DuckDB。调用示例见[核心测试](../src/core/event_audit_wbtest.mbt)。

| 规则 | 含义 |
|---|---|
| `keys`、`references` | 主键列、明细外键列。两边按位置对应，区分 `001`、`1` 及空白。 |
| `parties`、`actor` | 主表两个不同的参与方列及明细的归属列。空白或未知成员须复查。 |
| `totals` | 主表按上述顺序声明的两个非负十进制整数列，允许前导零，最大 2,147,483,647。传空数组仅验证归属与引用。 |

每条明细贡献一次计数。无主项、主键重复、双方相同或缺失、未知成员、未知总数分别报告。超额优先于不足，报告保留双方声明值、实测值、首条明细和异常归属的物理行号。主键组件为空的行单独计数。没有任何明细的主记录不纳入聚合，无法据此判断整批从未交付。不会自动交换主客方向、改写拼写或把未确定比分当零。CLI 是内存模式，每份 UTF-8 CSV 不超过 16 MiB，JSON 不超过 1 MiB，报告随分组数量增长。

## 用原表验证历史结果

```sh
python3 scripts/replay_score_correction.py --download
python3 -m pip install duckdb==1.3.2
python3 scripts/pair_audit.py --download --duckdb
```

第一条命令按[来源清单](../examples/pair-audit/change.json)下载两个提交的完整赛果和进球，校验摘要、原行号、唯一一处修改和不变的明细。第三条命令下载 55 份按内容去重的 CSV，默认缓存 `work/football-cache`。已有缓存时用 `--cache DIR`，去掉 `--download` 即不联网。数据来源为 [Mart Jürisoo 的 international_results](https://github.com/martj42/international_results)，[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)。不含比赛报道正文或视频。DuckDB 仅用于独立核对。

### 避免事后挑选

在本次读取月末原表前，先在本地固定[协议](../examples/pair-audit/protocol.json)。2024-01 至 2026-09，每月取 UTC 月末前最后一个主线提交，空月沿用前值。共 [33 期、25 个不同提交](../examples/pair-audit/cuts.json)。这是一项回顾性本地实验。以前使用过这个仓库的奥地利样例，不把这次结果称为独立机构盲审，也不宣称首次发现上游错误。

每月比较赛果、进球、点球三表。首次快照只建基线，同一键的同一类矛盾延续时不重复报警。按规则先写出[全部决策](../examples/pair-audit/decisions.json)的确定性字节与摘要，再评估接下来三个月。主表缺失、进球数超出比分或胜方不属于两队时提示；仅明细不足时列为低优先级复核。若某个规则和原键在三个月中任一期变为一致，算一次恢复。观察期不足排除，记录消失、身份不明且未能观察到恢复的单列。换名或主客互换不会被当作原键恢复。

| 固定的三个月观察窗口 | 优先提示 | 全部候选均提示 |
|---|---:|---:|
| 新事件 | 14 | 14 |
| 可判定且恢复 | 0 | 0 |
| 持续矛盾 | 11 | 11 |
| 无法判定 | 3 | 3 |
| 右端观察期不足 | 0 | 0 |

就三个月内恢复这一代理目标，精确率 0/11，召回率无定义，特异度 0/11。没有观察到仅明细不足的候选，分级规则在这批数据上没有优于基线。乌拉圭这场比赛从 2024 年 6 月起已出现该差异，直到 2026 年 2 月才修正，保留在原统计的持续矛盾中。另有名称变更等可能解释，不能把其他差异自动认定为真实错误、用户影响或成功预警。

[DuckDB 查询](../scripts/pair_oracle.py)从原始 CSV 独立构造逐月状态，按业务键核对每个状态摘要，反联结查找新增事件，再联结未来月份核对结果。共核对 1,008,250 个键和规则的月度状态及 14 次事件，总数包含沿用的快照。见[逐月数据](benchmarks/event-calendar-2024-2026.json)和[独立核对记录](benchmarks/event-calendar-duckdb.json)。

从[首次观察到矛盾的 2024 年 6 月快照](https://github.com/martj42/international_results/commit/ee5896bab7922cacf7839d7d696783effcbead2e)到[2026 年 2 月更正](https://github.com/martj42/international_results/commit/e2d26545024fa84c45b5d74d878f0a2632307428)相隔 581 个整日。这是事后重建的可检测窗口。程序没有在当时发出告警。

## 用有更正记录的比赛区分漏报与误报

```sh
python3 scripts/check_grand_prix.py
python3 -m pip install frictionless==5.21.0 duckdb==1.3.2
python3 scripts/check_grand_prix.py --reference --download
```

第一条命令只用离线包和 Python 标准库调用 MoonBit CLI。它读取 [F1DB 的 30 场正赛](../examples/pair-audit/grand-prix/README.md)，共 300 条前十名积分记录。[2025 年](https://api.fia.com/sites/default/files/pdf_saudi_media_kit-2025-english.pdf#page=47)和 [2026 年](https://www.fia.com/sites/default/files/final_2026_media_kit.pdf#page=37)的 FIA 正赛全额积分表提供独立约束。名次和积分必须成对出现在规则表中。以名次和积分作复合外键，商品价格档位、运费表和等级映射也可采用同样的[标准描述符](../examples/pair-audit/grand-prix/datapackage.json)。

先运行更正前的输入，再与 [Issue 136](https://github.com/f1db/f1db/issues/136) 和[更正提交](https://github.com/f1db/f1db/commit/6231c114bff4119a28dd718e32a99bd67fe68702)对照。两位车手都在 2026 年摩纳哥站。第 297 行 Lawson 的 9 分应为 8 分，第 298 行 Lindblad 的 8 分应为 6 分。替换该站原表后，两项告警都解除。行数差为零。逐值两期比较只有在收到更正后才能定位这两处变化，两次提交相隔 26 小时 21 分钟。

| 6 月该站前十名 | 检出两处已知更正 | 漏报 | 其余八项对照的误报 |
|---|---:|---:|---:|
| 只验名次主键、类型、范围 | 0/2 | 2/2 | 0/8 |
| 增加名次和积分组合外键 | 2/2 | 0/2 | 0/8 |

加 `--reference` 运行 Frictionless 相同标准描述符和 DuckDB 反联结，定位结果与内存、外存两条执行路径相同。加 `--download` 重新读取 30 份锁定的原件并核对每一行投影。可查[原始判定](benchmarks/grand-prix.json)。这次更正事先已知，属于历史复现。另 290 条均未报警，未逐人核实，排除在误报统计外。上述十项的更正标签只适用于当年 6 月的提交，不使用后续上诉判决改写历史结果。减分赛程、冲刺赛或其他特殊积分规则需另配对照表。小范围检出率不能外推到实际交付。
