# 从交付异常追查原因

[连续交付监控](CSV-MONITOR.md)会在每次交付的 `timeline[i].causes` 中记录可以核对的事实、待验证的解释和下一步检查。内存模式和 `--external` 使用同一个 MoonBit 分类器，无须开启额外选项。分类结果不改变告警、基线、历史摘要或退出码。

## 总数没变，为什么仍然报警

在源码目录完成 `moon update` 和 `sh scripts/build.sh` 后，用 Node.js 24 运行[七天示例](../examples/csv-monitor/plan.json)。

```sh
node scripts/cli.mjs csv monitor examples/csv-monitor/plan.json > report.json
node -e "const t=require('./report.json').timeline; console.log(t.find(r=>r.delivery==='2026-12-07#0').causes)"
```

12 月 7 日第 0 版仍有 5 条商品，数量没有触发告警。判断时可以按以下顺序核查。

1. 先看 `facts`。主表少了 2 个原有键，同时新增 2 个键。`missing` 显示北区 002 和 003 缺失，`missing_sequences` 显示它们属于同一连续编号段。
2. 再看 `findings` 中的 `equal_count_replacement`。新文件出现北区 004 和 005。可能换过编号，也可能有两个商品下架、另两个商品上架。要认定换号，需要独立商品标识或换号清单，不能按行号或顺序逐一配对。
3. 查 `relationships` 和 `affected`。两个订单的引用没有改变，原目标却消失了。另有两个包裹可沿订单关系追踪到，是否影响实际发运需要另行核实。
4. 查 `recurring.previous`，对照 12 月 4 日的交付与补交记录。第 7 日第 1 版问题已解除，历史上的异常仍保留在时间线中。

## 如何读一条发现

| 字段 | 含义 |
|---|---|
| `pattern` | 程序可匹配的现象名称。同一次交付可同时出现多种现象。 |
| `evidence` | 指向同一份 `causes.facts` 的字段名，可直接按名字取值。 |
| `observation` | 由计数和对比规则支持的事实。 |
| `hypothesis` | 可供排查的业务解释。证据不足时可省略。没有为解释分配概率。 |
| `next_check` | 需要再核对的快照、业务清单或日志。 |

先用 `active_count` 和 `status` 判断是否仍需处理。正常调组也能产生一条发现，`recovered` 描述已解除的问题。发现条数不能代替问题数，空数组也不能证明数据完整。

### 数量、分组与身份

| 现象 | 判据和边界 |
|---|---|
| `whole_group_missing` | 原组现在为空，所有原有键均确认缺失。只要有键调组、出现冲突，或组中已有新记录，该组就不满足这个条件。 |
| `group_movement` | 同一唯一键在两期均存在，但分组列发生改变。即使原组变空，也应先核实调组。 |
| `missing_keys` | 有原有键缺失，需回查原分组和源表。整组消失、同时新增等情况可能由更具体的发现说明。 |
| `contiguous_key_gap` | 同一原分组和复合键前缀下，至少两个原本存在的键末列是等宽且连续的十进制编号。无法据此推断文件物理行连续。 |
| `equal_count_replacement`、`key_turnover` | 原有键缺失且出现新增键。前者还要求主表两期行数相等，缺失键和新增键数量也相等。两者均不建立新旧键映射。 |
| `volume_drop` | 总量或至少一个分组触发窗口阈值。空组的数量告警也可能由业务调组引起。 |
| `blank_key`、`duplicate_key` | 所有表中含空字段的键和重复的非空键。按表和键计数，同一个空键重复出现仍归入空键。 |

`old_rows`、`rows` 和 `added` 分别为主表对照行数、本次行数和新增唯一键数。`has_baseline=false` 时，命令以当前文件自身作对照。`volume_ready` 单独表示窗口样本是否充足。稳定键可以在数量窗口尚未就绪时发现缺号。

`disappeared_keys` 统计原分组现为空的缺失键数。`all_keys_missing_groups` 统计所有原有键均确认缺失且当前为空的组数。`empty_groups` 只统计本次触发数量告警且当前为空的组数。它们的单位和门槛不同。选择 `identity: rotating` 时不按主表键的变化推断缺失、调组或换号，仍检查数量、身份冲突和引用。

### 断链与恢复

| 现象 | 可以确认的范围 |
|---|---|
| `target_removed` | 同一子记录的引用值未变，原先唯一匹配的目标现已消失。 |
| `source_added`、`reference_changed` | 新增子记录的引用或发生变化的引用找不到目标。不能仅凭失配推断父记录被删除。 |
| `unresolved_without_baseline` | 当前引用找不到目标。缺少合格对照，无法判断何时开始断链。自比较产生的底层 `already_missing` 计数也按此解释。 |
| `already_missing` | 两份真实快照中同一引用均未找到目标。直接嵌入时可指定这样的对照。命令通常只接受干净快照作基线。 |
| `ambiguous_target` | 目标键存在冲突，无法唯一匹配。先处理身份问题。 |
| `potential_downstream` | 沿断链继续追踪到的间接关联行。该计数按表与键去重，无法证明实际业务损失。 |
| `recovery_unverified` | 已跟踪的引用仍不匹配、子记录消失或引用变空，或者缺失的主键现在重复，仍待核实。 |
| `issues_resolved`、`recovered` | 本次解除过历史问题。前者仍有待处理项，后者本周期已无待处理项。 |
| `recurring` | 之前解除的问题再次出现，按完整问题身份判断。 |

引用原因按关系和子键计数，一条子记录可能涉及多条关系。`unverified_references` 与本次断链可能重合。一个曾经缺失的键现在重复，会同时保留缺失和冲突问题。不要把所有字段相加计算影响总数。

## 大表和嵌入用法

磁盘模式按全量计数分类。`facts.examples_truncated=true` 时，明细数组只给出部分样例，某种现象的样例可能完全没有显示。可先用原始输入按表和分组缩小核查范围，再核对对应业务记录。统计字段为非负 Int32，单项上限 2,147,483,647。越界或不一致的摘要会报错。

MoonBit 程序可用 `inspect_csv_delivery(...)` 返回的 `CsvDeliveryEvidence` 直接调用 `.explain()`。默认以历史窗口是否非空判断有无对照。已提供真实前后快照但未传入历史计数时，显式使用 `.explain(has_baseline=true)`。自行维护历史的调用方可传入 `watch`，并在解释时提供 `pending_missing_keys`、`resolved` 和 `recurring`。单次比较不会自动保存历史。

已有完整计数的程序可调用 `explain_monitor_causes(MonitorCauseFacts)`。JS 桥接函数 `monitor_causes_json` 接收同一结构的 JSON 字符串，返回含有 `complete`、`ok` 和 `report` 的 JSON 字符串。摘要无效时 `complete=false`，错误写入 `message`。调用方应提供完整计数，分类器无法从截断数组还原总数。

```sh
moon run examples/cause-consumer --target wasm-gc
moon test src/core/monitor_causes_wbtest.mbt --target js
python3 scripts/test_monitor_causes.py
```

[嵌入示例](../examples/cause-consumer/main.mbt)演示等量换号假设。[独立复核](../scripts/test_monitor_causes.py)用 Python 生成和读取 CSV，比较两种执行模式，覆盖 61 个分组、122 个缺失键、样例截断、调组、冲突、首次断链、修订和复发。
