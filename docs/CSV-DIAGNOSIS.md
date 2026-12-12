# 两期数据总数一样，哪条记录消失了？

在[两期条数](https://kleinrat.github.io/MoonFriction/#counts)点「试用门店缺失与关联诊断」。两期各有 6 条流水。商品 `001` 在北店少了 2 条，南店多了 2 条。如果只按商品汇总，变化会被抵消。

先看上期第 3、4 行。流水 `B02` 和 `B03` 在本期查不到，南店多出的两条则使用新编号 `S03` 和 `S04`。两张表里没有相同流水号换店的证据。接下来核对四笔找不到流水的订单。

| 订单 | 上期 → 本期引用 | 可确认的变化 | 优先核对 |
|---|---|---|---|
| A | B02 → B02 | 引用未变，原来唯一匹配的流水消失 | 查 B02 的原始流水、作废记录与本次导出范围 |
| B | B01 → B03 | 订单本身改了引用 | 查改单记录和目标编号 |
| C | X99 → X99 | 上期就无法匹配 | 查历史遗留问题 |
| D | 无订单 → B02 | 本期新增的订单引用了缺失编号 | 查订单生成与流水交付的先后顺序 |

只有 A 同时满足「同一订单、同一引用、上期唯一匹配、本期查不到」。因此 `B02.affected_keys` 只列 A。D 仍需处理，可在 `impact.findings` 找到。示例采用人工构造的四张表。报告能指出编号从本次文件消失，业务上是否漏导、撤销或重新编号，需要查原始凭据。

## 用自己的 CSV

先选两期主表。分组列回答“哪组数量变了”，唯一记录编号列回答“哪条记录变了”。在「进一步诊断」中选择跨期稳定的唯一编号。要看下游影响，再勾选「检查关联表影响」，选两期关联表、订单自身的编号以及引用主表的列。若门店可能调整，就不要把门店放进流水的唯一编号里，否则一次迁移会表现为旧键消失和新键出现。

网页每份文件最多 1 MiB，每种键或分组可选一至两列。各类变化最多预览 20 项，下载的 JSON 保留所有变化、真实编号和行号，请按实际数据的保密要求保存。文件在浏览器本地处理。

## 命令行复验

源码目录先运行 `moon update` 与 `sh scripts/build.sh`。也可直接使用[离线复验包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.33.0/MoonFriction-0.33.0-transit-replay.zip)中的已编译程序。Windows 便携包把命令开头的 `node scripts/cli.mjs` 换成 `.\moonfriction.cmd` 即可。

```sh
node scripts/cli.mjs csv diagnose examples/store-counts/before.csv examples/store-counts/after.csv --key 流水号 --group 商品
node scripts/cli.mjs csv diagnose examples/store-counts/before.csv examples/store-counts/after.csv examples/store-counts/before-orders.csv examples/store-counts/after-orders.csv --key 流水号 --group 商品 --group 门店 --child-key 订单号 --ref 流水号
```

两条命令都返回 1。第一条按商品分组，0 个计数提醒，仍定位到两个消失的流水号。第二条增加门店维度及两份关联表，得到 1 个计数提醒及上面的订单诊断。把第一条的两份输入都换成 `before.csv`，返回 0。支持复合键，按分量顺序重复列参数，`--ref` 和 `--key` 一一对应。以 `--` 开头的列名用 `--key=--id` 等形式传入。文件路径放在所有选项之前。

- 退出 0 表示检查完成，无明确缺失、键冲突、达标的分组减少或当前失效引用。新增、允许为空的引用和移组本身不触发失败。
- 退出 1 表示有待核对项。0 和 1 都会向标准输出写入完整报告。计数提醒默认至少减少 1 条且降幅至少 0%。`--min-drop` 和 `--min-drop-percent` 只调整计数提醒，无法掩盖真实的键消失。
- 退出 2 表示无法完成检查。缺列、空分组值、格式错误或只提供一份关联表等会向标准错误写入原因。此时没有可用报告。

## 如何读报告

`missing` 给出旧键、旧分组和原始物理行号。表头算第 1 行，跨行备注用起止行表示。分组完全消失记为 `group_disappeared`，仍有记录且数量下降记为 `group_decreased`，总数持平或增加记为 `count_offset`。这些是核查线索。整组消失时可先查分区或筛选条件，持平时查看新增与移入明细。

`added` 和 `moved` 分别给出新编号、同一编号两期的不同分组。空主键、任一期重号都会进入 `conflicts`，保留两边所有行号，不做强制配对。分组数仍按原始记录统计。`balances` 解释每个存在增删、移组或冲突的分组，即使该组净变化为 0。

```text
本期条数 = 上期条数 − 消失 + 新增 − 移出 + 移入 − 上期冲突行 + 本期冲突行
```

`impact` 在未传关联表时为 `null`。提供关联表时，`impact.findings` 列出两期引用值、状态、行号和原因。`target_removed` 才计入主表的直接影响清单。关联表自身重号或编号不完整的记录单列在 `impact.child_conflicts`。若这些冲突尚未处理，已归因的数量可能低于实际影响。

默认内存模式下，命令行每份 CSV 上限 16 MiB，UTF-8、逗号分隔。两期在内存中按原文匹配，`001`、`1` 及带空白的编号各自独立。一次检查一组直接引用关系。两期都缺失的行无法从这两份文件推断。只关心非键列的修改可运行 `csv diff`，只需统计大表条数时用流式 `csv counts`。

## 按任务选择入口

- 两份大表逐行对账可用 [外部排序模式](CSV-EXTERNAL-DIAGNOSIS.md)。用 `--external` 输出逐行 JSON，支持跨期复用索引。
- 比较多组关联表可用 [csv trace](CSV-TRACE.md)。输出直接断链及潜在下游影响的最短路径。
- 已知本批次交付目标可用 [csv manifest](CSV-MANIFEST.md)。接收端只需要清单和收到的文件。

## 独立验证和库接入

在源码或离线复验包中运行 `python3 scripts/test_csv_diagnosis.py`。Python 标准库独立解析 CSV，用 SQLite 连接两期快照，核对分组收支、实际行号、引用状态和归因。源码还提供[独立 MoonBit 程序](https://github.com/Kleinrat/MoonFriction/blob/v0.33.0/examples/diagnosis-consumer/main.mbt)。运行 `moon run examples/diagnosis-consumer --target js`，输出 0 个计数提醒，随后指出上期第 2 行的 001 消失并影响订单 A。

[真实赛果复验](https://kleinrat.github.io/MoonFriction/austria/)使用已知更正版作基准，反向检查上游历史文件。下载结果中的 `diagnosisAgainstCorrected` 可逐条核对缺少的 11 场比赛、四个地点和更正版行号。此例没有订单表，亦不代表在更正公布前就能独立发现漏报。
