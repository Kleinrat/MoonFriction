# 哪些冲突值得重新查？

从源码构建后，用前后两次交付的主表和明细核对同一条[规则](EVENT-AUDIT.md)。参数先放本次文件，再放上期文件。

```sh
sh scripts/build.sh
node scripts/cli.mjs csv events examples/pair-audit/fixed.csv examples/pair-audit/goals.csv examples/pair-audit/goalscorers.json --previous examples/pair-audit/prior.csv examples/pair-audit/goals.csv
```

这场比赛的五条进球没变，主表从 4 比 0 改为 5 比 0。结果为 `restored`，退出 0。把第一份 `fixed.csv` 换成 `prior.csv` 会得到 `ongoing`，退出 1。原生命令用 `moonfriction` 替换 `node scripts/cli.mjs`。调用 MoonBit 时使用 [`compare_event_audits(上期主表, 上期明细, 本期主表, 本期明细, 规则)`](../src/core/event_comparison_wbtest.mbt)，四张表均为 `LookupTable`。

| `phase` | 如何处理 |
|---|---|
| `new` | 同一精确键上这类冲突上期未出现。查看 `action` 和 `evidence`。 |
| `ongoing` | 同一类冲突仍在，保留上期和本期证据。超额与不足都属于总量冲突。 |
| `restored` | 原键本期可核对且一致。只说明两表对上了。 |
| `unverifiable` | 原问题的键消失、主项重复、双方或总数不可用等。不能据此关闭问题。 |

`review_totals` 指明细超出声明值，`review_coverage` 提醒查交付范围，`review_actor` 提醒查明细归属。主项缺失时，只有复合键包含双方和至少一列其他信息，才查找 `review_identity` 线索。双方顺序反转且对应主项唯一、没有自己的明细时，列出该主项。单方变名还要求上期原键核对通过、明细行数不变、新主项上期不存在、其他键分量和已声明总数相同。多个原键指向同一候选时全部暂缓判断。其余情况保留原键、候选键和行号，不自动合并。证据不足时 `abstain` 表示暂不判断原因，仍可查看原始冲突。两期比较不会储存更早的线索。需要跨期追踪时请保存报告。

仅在明确约定所有正数总量都必须附明细时，才在命令末尾追加 `--require-coverage`，或在库调用中指定 `require_coverage=true`。此时整批缺失会给出 `missing_details`，没有虚构的明细行号。零比零允许没有明细，未知总量不能按零处理。默认只核对有明细的键。当前未解决的问题、无键行和重复主键都会使退出码为 1，输入或用法错误为 2。省略 `--previous` 保留原有单期报告。

## 用历史交付复核

```sh
python3 scripts/check_event_comparison.py
python3 scripts/check_event_comparison.py --cache work/football-cache --download
```

第一条检查已知更正及重复提交。第二条下载[固定日历](../examples/pair-audit/cuts.json)中的原表并校验摘要，已有完整缓存时去掉 `--download`。可在任一命令后加 `--native 可执行文件路径`。Python 独立读取 CSV，逐项核对两期计数、行号、候选和处理建议。CLI 每次只读相邻两期。全部运行后再与[原来的新增事件](../examples/pair-audit/decisions.json)逐字节核对。

[两种命令行的复核结果](benchmarks/event-comparison-0.44.8.json)覆盖 33 个月，32 对相邻快照，分别核对进球和点球，共 64 次。新增 14 条与原记录一致。其中 7 条有单方变名线索，4 条有双方顺序反转线索，1 条缺少可用候选，1 条归属不符，1 条明细超额。另有 140 次延续、12 次无法判定、14 次原键恢复一致，含首期已有的问题。这里统计相邻两期状态，不能把这些恢复次数归入 14 条新增事件的三个月结果。

本次分流规则参考过这批历史数据。候选身份没有逐条获得独立确认。原协议中可判定的 11 条新增事件仍然都没有在三个月内恢复，详见[原评估](EVENT-AUDIT.md)。这组复核没有测出真实误报率或未来更正概率。
