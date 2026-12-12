# 在 MoonBit 程序里连续监控交付

手上已有业务变更时，可直接把主表行和子表引用传给 `Kleinrat/frictionless/src/core` 的 `DeliveryMonitor`。监控逻辑、反向索引、窗口计算和日志回放都在 MoonBit 中执行。Native 可独立运行，无须启动 Node、SQLite 或外部命令。已有整份 CSV 和多层关系图的用户可继续使用 [CSV 交付监控](CSV-MONITOR.md)。

如需在服务重启后直接读取受影响的主键与关联，使用[按键投影与 SQLite 持久化](INDEXED-MONITOR.md)。下文说明保留完整增量日志的接口。

## 跑通六次交付

在项目根目录安装 MoonBit 依赖后，运行[完整示例](../examples/native-monitor/main.mbt)。它用两个商品、一个订单演示补交、恢复与复发。每条命令输出同一条 JSON 时间线。

```sh
moon run examples/native-monitor --target native
moon run examples/native-monitor --target js
moon run examples/native-monitor --target wasm-gc
```

| 期次 / 修订 | 增量 | status | open_count |
| --- | --- | --- | ---: |
| 1 / 0 | 新增北区 001、南区 002，订单指向 001 | warming_up | 0 |
| 2 / 0 | 无变化 | warming_up | 0 |
| 3 / 0 | 删除 001 | alert | 4 |
| 3 / 1 | 从检查点恢复，补回 001 | recovered | 0 |
| 4 / 0 | 再次删除 001 | recurring | 4 |
| 4 / 1 | 补回 001 | recovered | 0 |

第三期的四条证据分别对应订单断链、商品编号缺失、总量下降和北区数量下降。四者可由同一行变化引起。第一条缺失记录得到修复后，第四期再度缺失时可从 `previous` 找到第三期第 0 版。

## 接入数据

在 `moon.pkg` 里导入 `"Kleinrat/frictionless/src/core"`。下面演示一次提交，使用 `Result` 将配置或输入错误交给调用方处理。

```moonbit
fn first_delivery() -> Result[@core.DeliveryReport, String] {
  let monitor = @core.DeliveryMonitor::new(window=7, min_history=3)?
  monitor.apply({
    period: 1,
    revision: 0,
    changes: [
      Put({ key: ["shop-1", "001"], group: ["north"], values: ["tea"], }),
      Link(["order-12"], ["shop-1", "001"]),
    ],
  })
}
```

实际服务应在多次调用间持有同一监控器，或通过下文的存储接口重开。每个实例管理一组可比期次、一张主表和一类子表引用。不同的星期、业务周期或关系应分别建实例。调用方负责解码输入、业务字段校验和变更提取。需要多跳影响分析时可另用[多表追踪](CSV-TRACE.md)。

- `DeliveryBatch` 用非负 Int32 表示 `period` 和 `revision`。新一期必须比上一期大，从第 0 版开始。同一期每次修订加一。禁止回改更早期次。每次都相对最近一次提交应用变更，包括有告警的提交。空变更表示内容沿用。
- `Put(row)` 新增或整体替换同一主键的记录。`Delete(key)` 删除已有记录。改编号要在同一批中删除旧键并新增新键。`Link(child, target)` 设置或替换子记录的引用。`Unlink(child)` 删除已有子记录。子记录和主记录可同名。
- 主键、分组、子键都是非空字符串数组，不允许空分量。各自的列数首次出现后固定。引用目标与主键等宽。`values` 可以为空数组，列数同样固定。原样比较文本，`"01"` 和 `"1"` 是两个编号。复合键逐列比较。
- 每批每个主键最多修改一次，每个子键最多修改一次。重复操作、删除不存在的记录、宽度错误和乱序提交均返回 `Err`，整批保持原状。引用不存在的主键会产生已提交的业务告警。
- `apply_many(batches)` 顺序提交，成功时返回各批次报告。遇错停止，返回从 0 起算的失败批次位置，保留已成功的前缀。需要立即消费每份成功报告时，逐个调用 `apply`。`latest()` 返回最近提交的位置，`row(key)` 和 `target(child)` 返回当前行与引用目标的副本。

## 读懂报告

`DeliveryReport` 的 `added`、`removed`、`updated` 对比相邻提交。`moved` 是 `updated` 中改变分组的行数。同值写入只计入 `checked_rows`。主键存在性改变时，反向索引会找出需要复查的子键，与本次直接修改的子键去重后计入 `checked_links`。所有判断依据整批变更后的状态。单独改商品名称或分组不会重查订单。

`sample` 列出当前总量和各组数量。`baseline` 列出实际采用的历史版本。跨期时，只把上一期最后一版且 `open_count == 0` 的样本放入窗口。同一期的修订共用此前的基线。第一期尚无已接受的稳定键基线，仍会校验引用。参数与默认值如下。

| 参数 | 默认 | 作用 |
| --- | ---: | --- |
| window | 7 | 最多保留 2–64 期可比样本 |
| min_history | 3 | 至少 2 期，不能超过 window |
| min_drop | 1 | 触发提醒的最小绝对降幅，正整数 |
| mad_multiplier | 3 | 中位绝对偏差倍数，0–100 |
| stable_keys | true | 对照上一合格期检查稳定主键缺失，设为 false 后仍检查引用与数量 |

`volume` 复用 `review_volumes`。各组和总量独立计算，缺席的组按零计算。历史中位数减去当前数量，同时达到 `min_drop` 且严格大于 `mad_multiplier × MAD` 才报警。样本不足时 `volume.ready` 为假。数量下降本身无法确定业务原因。

`evidence` 统一返回全部待处理问题和本次刚解决的问题。先按 `kind` 排序，再按对应编号或分组排序。总量在各分组之前。

| kind | 问题身份 | 证据 |
| --- | --- | --- |
| missing_key | 主表 key | 最近合格期的 group |
| broken_reference | 子表 key | 找不到的目标 target |
| volume_drop | group，总量用空数组 | volume 中的 observed、median、mad、drop |

`transition` 可为首次出现 `opened`、持续 `ongoing`、待核实 `unverified`、已解决 `resolved` 或复发 `recurring`。断链后删除子记录只会进入待核实，直到该子键重新指向有效目标。`first_seen` 标记本轮问题的起点，`previous` 标记此前最近一次仍待处理的位置。已解决的条目保留解决前的证据。判断当前是否尚有问题应读 `open_count`。

批次状态依次优先显示复发 `recurring`、部分恢复 `partial_recovery`、其余未解决告警 `alert`、全部恢复 `recovered`。没有问题也没有刚解决的条目时，根据窗口准备情况显示 `normal` 或 `warming_up`。

## 存储、恢复与成本

可用 `monitor.checkpoint()` 导出字符串，交给 `@core.DeliveryMonitor::restore(text)` 恢复独立实例。应原样保存该字符串。归档包含策略、全部变更和业务原值，需要与源数据同等保护。恢复会检查版本、顺序、校验值和批次规则，并重新构建索引与告警状态。恢复的实例不会向原存储继续写入。

要持续追加，可使用 `@core.DeliveryStore::memory()` 或实现两个回调，传给 `@core.DeliveryMonitor::open(store, ...)`。重开时参数应与该流原有策略一致。一个存储流只服务一个系列。

| 回调 | 契约 |
| --- | --- |
| `read : () -> Result[Array[String], String]` | 按提交顺序读出完整日志，空流返回空数组 |
| `append : (Int32, String) -> Result[Unit, String]` | 在同一事务内确认当前条数等于第一个参数，再原样追加第二个参数。冲突或写入失败返回 Err，并保持存储不变 |

`apply` 先验证整批，日志写入成功后才更新进程内索引。旧实例写入冲突后应重新打开存储核对最新位置。宿主负责持久性、事务隔离和访问控制。若存储可能在写入成功后丢失响应，应先重新读取再决定是否重试。逐帧滚动校验可识别常见的误改、缺帧和乱序，无法证明数据来源，也无法独立识别回退到完整的旧前缀。

每次提交只更新变更行、关联子键和受影响的分组计数。输出完整分组和计算窗口仍需遍历相关分组、历史计数与未解决问题。当前实现把主表、引用索引、复发记录和增量日志保留在内存。窗口只限制合格样本数。日志会随提交增长，重开或恢复的时间随全部历史增量增长。外部回调替换日志存储，行索引仍驻留进程内。大文件需要磁盘索引时参见[外部增量监控](MONITOR-INCREMENTAL.md)。

[存储适配示例](../examples/monitor-store/main.mbt)展示了由宿主负责事务的接法。MoonBit 程序收到已有日志和一批变更后，返回预期旧长度、待追加帧和报告。宿主须先核对长度并提交事务，再向使用者提供报告。[独立对照脚本](../scripts/test_native_monitor.py)使用 Python 与 SQLite 保存日志，通过全表查询重算预期结果。可在项目根目录执行 `python3 scripts/test_native_monitor.py`。

[核心测试](../src/core/delivery_monitor_wbtest.mbt)覆盖独立键值后端、故障写入、过期写入者、检查点损坏、稀疏变更和补交。可分别以三个目标运行。

```sh
for target in native js wasm-gc; do
  moon test src/core/delivery_monitor_wbtest.mbt --target "$target"
done
```
