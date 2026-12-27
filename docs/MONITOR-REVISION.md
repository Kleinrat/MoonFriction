# 第九期之后才收到第三期补交

第三期商品表漏掉了 `001`，订单仍然指向它。第五期商品重新出现，第六期再次漏掉。收到第九期后，供货方才补交第三期。用 `DeliveryMonitor::revise` 可以保留当时实际收到的九批原件，另算一条包含补交的时间线，查看后续哪些告警会变化。

这是 [MoonBit 内存监控器](NATIVE-MONITOR.md) 的接口。常规 `apply` 仍然拒绝乱序写入。[SQLite 按键投影](INDEXED-MONITOR.md) 和 [CSV 检查点](MONITOR-INCREMENTAL.md) 继续遵循各自的追加协议。

## 复现九批交付

使用与 [native-monitor](../examples/native-monitor/moon.pkg) 相同的导入。示例为合成数据。生产程序应处理各次调用的 `Err`，将原始和修订后的检查点分别保存。

```moonbit
fn main {
  let m = @core.DeliveryMonitor::new(window=2, min_history=2).unwrap()
  let item : @core.DeliveryChange = Put({
    key: ["001"],
    group: ["north"],
    values: ["tea"],
  })
  m.apply_many([
    { period: 1, revision: 0, changes: [item, Link(["order"], ["001"])], },
    { period: 2, revision: 0, changes: [], },
    { period: 3, revision: 0, changes: [Delete(["001"])], },
  ]).unwrap() |> ignore
  let pin = m.anchor()
  m.apply_many([
    { period: 4, revision: 0, changes: [], },
    { period: 5, revision: 0, changes: [item], },
    { period: 6, revision: 0, changes: [Delete(["001"])], },
    { period: 7, revision: 0, changes: [item], },
    { period: 8, revision: 0, changes: [], },
    { period: 9, revision: 0, changes: [], },
  ]).unwrap() |> ignore
  let original = m.checkpoint()
  let delta : @core.DeliveryBatch = {
    period: 3, revision: 1, changes: [item],
  }
  let revised = m.revise(delta, anchor=pin).unwrap()
  let branch = revised.monitor.checkpoint()
  let parent = @core.DeliveryMonitor::restore(original).unwrap()
  let child = @core.DeliveryMonitor::restore(branch).unwrap()
  parent.verify_revision(child, delta, revised.receipt).unwrap()
  println(@json.to_json(revised.receipt).stringify())
  println(@json.to_json(revised.reports.map(r => r.status)).stringify())
}
```

共十批，前三批沿用原记录，从新增的第三期第 1 版起返回七份报告。依次为 `recovered`、`normal`、`normal`、`recurring`、`recovered`、`normal`、`normal`。

| 观察点 | 原始记录 | 补交后 |
| --- | --- | --- |
| 第三期第 0 版 | 商品缺失、订单断链、总量与北区数量下降 | 四项原告警保留，第 1 版均恢复 |
| 第四期 | 仍有告警，使用第一、二期基线 | 正常，使用第二期与第三期第 1 版 |
| 第六期订单断链 | 复发，最近一次为第四期 | 复发，最近一次为第三期第 0 版 |

## 如何使用修订结果

- 补交内容为目标期最后一版之后的增量，`revision` 必须正好加一。原始批次不会被替换。目标期必须存在，允许连续对修订分支再次补交。
- `anchor()` 保存当时的索引和监控状态。可以保存目标期末或更早的状态。使用时会逐帧核对前缀和策略。即使期号、修订号相同，前缀内容不同也会拒绝。没有事先保存时可直接调用 `m.revise(delta)`，程序从第一批恢复前缀。
- 后续原始增量按原顺序重新执行。若补交已删除商品，后续原批次又尝试删除同一商品，整次修订返回 `Err`，包含冲突的原始帧下标、期号、修订号和原因。不会自动忽略冲突。批次之间可用 `cancelled=() => ...` 取消。失败或取消时，原监控器、存储和保存的状态都可继续使用。
- `revised.monitor` 是独立实例，可以继续 `apply`。即使原监控器通过 `DeliveryStore` 打开，修订和后续操作也不会追加到原存储。宿主应在继续写入前保存两份检查点、原补交增量与回执，按业务要求原子提交到新的位置。再次打开时用 `restore` 和 `verify_revision` 核对该次分支。若外部存储另有写入者，应先核实父版本仍符合预期。
- 输入来自原始增量日志。若业务输入是完整快照，同一批后续快照相对新基线的增量可能改变。此时应由调用方根据原始快照重新提取后续变更。

## 复核回执和运行成本

`receipt` 可用 `@json.to_json` 保存和 `@json.from_json` 读回。示例中 `parent_length=9`，`prior` 与 `correction` 分别为第三期第 0 版和第 1 版。`reused=3` 表示直接复用前三批状态，`restored=0` 表示无需再恢复其他前缀，`replayed=6` 表示重算第四至九期。三项之和为父日志长度。新增批次的零基下标等于 `reused + restored`。用 `batch_at(i)` 可取回任一批次的独立副本。

`parent_tail` 和 `branch_tail` 是两份日志的滚动校验值，用于发现意外变化。`verify_revision` 同时核验两份日志的策略、长度、逐帧前缀、插入内容和后缀逐批操作。校验适用于分支生成时的两个版本。回执无法证明签发人身份或实际消耗的计算时间。

保存状态和派生分支都需要复制可变索引，包括反向引用。成本随行数、引用数、历史问题和日志条数增长。旧日志字符串共享，核对前缀最坏仍需比较全部前缀字节。重算的每一批都要执行原监控逻辑，返回的报告也占内存。大表应控制保存的状态数量。

在源码根目录安装依赖后运行[回归测试](../src/core/delivery_monitor_revision_wbtest.mbt)。

```sh
for target in native js wasm-gc; do
  moon test src/core/delivery_monitor_revision_wbtest.mbt --target "$target"
done
```

测试按时间顺序重新提交十批，对比完整报告与检查点，恢复后继续提交第十期。另在 12 个插入位置逐一尝试所有可用的前缀状态，共 90 组，核对每个后缀报告。故障用例包括后续删除冲突、取消、回调重入、错误前缀、回执不一致和分支继续写入。这里的全量对照使用同一监控算法，验证的是分支和重放逻辑。原监控语义另见 [SQLite 对照](../scripts/test_native_monitor.py)。
