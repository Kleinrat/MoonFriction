# 从磁盘按键恢复交付监控

服务重启后收到一行删除通知，怎样找回受影响的订单？这个示例把主表和引用存入 SQLite，只读取此次变更涉及的记录。MoonBit Native 负责校验、判断影响、更新历史基线和生成证据。Python 标准库负责 SQLite 事务和进程间传输。

分组很多时请先看[内存分项实验与复验命令](VOLUME-MEMORY.md)。0.43.0 对稀疏告警使用索引探测，保留 MoonBit 状态头 v1 及回执算法。新建 SQLite 库采用存储格式 v2，旧库不自动升级。新选项请使用 v0.43.0 源码中的宿主程序。

## 从两次调用开始

在 macOS 或 Linux 的源码根目录准备 MoonBit 和 Python 3.9 以上版本。使用新的数据库路径，重复运行同一个期次会触发修订号校验。

```sh
moon update
moon build --target native --release examples/indexed-monitor
mkdir -p work
python3 scripts/indexed_monitor.py work/shop.sqlite --apply examples/indexed-monitor/start.json --expected 0
python3 scripts/indexed_monitor.py work/shop.sqlite --apply examples/indexed-monitor/repair.json --expected 3
python3 scripts/indexed_monitor.py work/shop.sqlite --audit
python3 scripts/indexed_monitor.py work/shop.sqlite --compact
```

第一次调用建立商品 `001`、`1` 和订单 `order-7`，第三期删除 `001`。结果依次为 `warming_up`、`warming_up`、`alert`。再次启动后补交、再次缺失、再次补交，对应 `recovered`、`recurring`、`recovered`。最后一笔交付的序号是 6，商品有 2 条，引用有 1 条。数据告警随报告正常返回。请求不合法、序号冲突、数据损坏或引擎执行失败返回 2。

每次调用可传一个[变更对象](../examples/indexed-monitor/start.json)或非空数组，必须提供 `period`、`revision`、`puts`、`deletes`、`links`、`unlinks`。增删顺序、稳定键与状态语义沿用[原生监控](NATIVE-MONITOR.md)。示例固定窗口 3、最少 2 个合格历史样本。调用方负责提供可信、完整的变更。丢失一份从未送达的变更无法从当前索引推算。

## 防止覆盖错误的历史

上一批结果中有一条 `receipt`，请把它随业务批次保存到数据库之外。下一次提交可以同时指定 `--expected` 和 `--expected-receipt`。如果两个库序号相同却来自不同的交付历史，只有对照事先保存的回执才能区分。不要在写入前从待检数据库临时抄取回执作为外部依据。

下面用一个新的临时目录演示。保存第一个进程交付的 JSON，在第二个进程中复用。第一笔提交若没有历史，可以省略回执参数。

```sh
out=$(mktemp -d)
python3 scripts/indexed_monitor.py "$out/shop.db" --apply examples/indexed-monitor/start.json --expected 0 > "$out/first.json"
receipt=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["receipt"])' "$out/first.json")
python3 scripts/indexed_monitor.py "$out/shop.db" --apply examples/indexed-monitor/repair.json --expected 3 --expected-receipt "$receipt" --verify-before
```

- 带 `--verify-before` 时，在同一个 `BEGIN IMMEDIATE` 写事务中先全量审计、再校验交付、写入并提交。单独执行一次 `--audit` 无法排除另一个进程在审计和写入之间修改数据库。对来源不确定、从备份恢复或特别重要的批次，建议使用这个选项。它会读取所有索引。
- SQLite v2 在主记录、引用、回执或游标被普通 SQL 修改时，通过持久化触发器在同一事务中留下标记。宿主先检查触发器定义和标记，再执行批次，只有所有批次和回执成功写入才清除标记并一起提交。绕开宿主直接写入后，即使关掉数据库再打开也会拒绝续写。外部无效更新也可能留下标记。标记异常时请恢复可信备份或从原始批次重建，避免手动清理。
- 需要使用旧库时，先备份数据库。未升级的 v1 库每次提交前都会全表审计，可能较慢。确实希望改为 v2 时执行 `python3 scripts/indexed_monitor.py work/shop.sqlite --upgrade-guard`。升级在一个事务内审计并安装保护，保留业务序号、回执和原有数据，多次执行不会重复升级。旧版宿主无法打开升级后的库。升级不会找回 v1 中先前已丢失的历史回执前缀。
- 正常报告以 UTF-8 JSON 写到标准输出。输入错误、回执不匹配、检测到损坏时退出 2。若进程在提交后、调用方收到输出前异常断开，应先核查序号和回执，不能假定没有提交。

```sh
python3 scripts/test_index_guard.py
```

[回归测试](../scripts/test_index_guard.py)在副本中删除和改写索引、回执与触发器，检查 16 个损坏场景均拒绝续写且未改变原库。另对照相同序号的不同历史、迁移失败的回滚、中文输出、整批写事务和正常复发。真实快照演示见[机场交付与受损副本](VOLUME-MEMORY.md#换成真实的增量导入)。

## 持久化协议

[`DeliveryMonitor::stage_index`](../src/core/delivery_index.mbt) 是无副作用的 MoonBit 接口。在同一个一致性快照内读取 `DeliveryProjection`，计算 `DeliveryPatch`，再由宿主原子写入。实现其他存储时可参照 [SQLite 宿主](../scripts/indexed_monitor.py)。

1. 首次使用序号 0、空字符串头和四个空列表。以后传回上次返回的序号和不透明的 `head`，其中保存版本号、策略、维度、当前分组计数、合格样本窗口及未解除问题。所有序号均为提交次数，修订也算一次。
2. `rows` 含本批写入、删除及新引用目标中已存在的主记录。`links` 含直接修改的子记录及主键存在性变化时反向索引命中的全部子记录。每个键最多出现一次，缺席视为不存在。缺漏读取可能导致错误判断，宿主必须实现完整投影。
3. `originals` 保存本批受影响主键在上个合格周期的初始分组，空数组代表当时不存在。`seen` 读取受影响主键、相关子键、历史及当前分组和全表的上次出现位置。未解决问题的位置也会从头部恢复。键按字符串数组编码，保留前导零。
4. 在同一事务内核对旧序号，应用原始变更。若 `reset_originals` 为真，先清理旧的初始分组，再逐条覆盖补丁里的 `originals`。按类型和键更新 `seen`，写入新头、序号与回执，提交成功后才对外返回报告。示例使用 `BEGIN IMMEDIATE` 串行化写入。`--expected` 用于检测调用方是否基于过期序号写入。
5. 示例的数组请求在同一事务内完成。任意一批失败，整次请求回滚。原有 `apply_many` 保留已成功前缀的约定未变。旧版日志仍走原有恢复接口，切换到索引后端时需用原始变更重建新库。

## 历史压缩、恢复与限制

每次提交都将已处理变更合并为当前状态。保留每个问题最近一次出现的位置以识别复发，仅留最近 `--keep` 条摘要回执，默认 32。`--compact` 先做全量审计，再运行 SQLite `VACUUM` 回收空页并复核。请为整理操作预留额外磁盘空间，并避开其他写入。需要重建任意旧版时应另外归档原始输入，保留摘要无法恢复旧数据。

正常恢复无需回放历史。主表、引用、复发记录与反向索引落盘。内存占用仍受单批变化、相关子记录、分组数量、未解决问题和待返回报告大小影响。切换合格基线还需清理上一期的初始分组。大量新键、频繁换组和高扇出关系会增加开销。每次请求按批启动 Native 程序并通过标准输入传递 JSON，拆分大批时要遵守期次与修订语义。

`--audit` 检查 SQLite 完整性、当前头与最新回执、保留区间的链式摘要、每个索引项的 SHA-256 和全表异或汇总。快速路径校验标记和已读记录。磁盘损坏、绕过触发器的修改和未读页异常仍可能需要全库审计。标记和摘要用于检测意外错误，无法防止能够同时替换数据库和保护信息的人伪造状态。整体回退或分叉需要与外部可信回执比对。数据库含业务原值，权限、备份和加密由宿主负责。

## 可复验测量

[逐轮数据](benchmarks/indexed-monitor-0.38.0.jsonl) · [一致性与异常测试](benchmarks/indexed-tests-0.38.0.json) · [测量脚本](../scripts/benchmark_indexed_monitor.py)

```sh
python3 scripts/test_indexed_monitor.py
python3 scripts/benchmark_indexed_monitor.py --rows 100000 --periods 64 --repeat 5
python3 scripts/benchmark_indexed_monitor.py --rows 100000 --periods 1024 --repeat 5
python3 scripts/benchmark_indexed_monitor.py --rows 1000000 --periods 64 --repeat 5 --index-only
```

每个主键恰有一个子引用。先建立索引并全量审计，再删除最后一个主键。两条路径均启动同一 Native 程序，交替顺序测量从读取输入到拿到本批报告的时间，包含进程启动与 JSON 编解码。回放路径读取全部原始变更并顺序调用 `apply`，索引路径重新打开 SQLite 并取出必要记录。均不计建库和本批最终写入，未清除系统文件缓存。另做一次真实提交并比对。表中为 macOS arm64 五轮中位数。

| 主表行数与子引用数 | 历史期数 | 从原始变更回放 | 从索引恢复 | 核对方式 |
| --- | ---: | ---: | ---: | --- |
| 各 10 万 | 64 | 374.043 ms | 3.072 ms | 完整报告相同 |
| 各 10 万 | 1,024 | 407.885 ms | 3.398 ms | 完整报告相同 |
| 各 100 万 | 64 | 未测 | 2.845 ms | 验证总数、告警类型、目标键及实际写入结果 |

百万行单次建库和审计合计约 41.36 秒，SQLite 文件约 304 MB。三档均只读一条主记录和一条引用，另取历史及分组状态。此测量只适用于已有索引的稀疏更新，不能推断首次导入、全量重建或大批修改的性能。

以上为 0.38.0 的历史测量。另用独立 SQLite 全表复算核对 71 批，前 8 批同时比较 Native、JS 和 Wasm-GC 的完整补丁。测试覆盖并发冲突、事务中断、子进程异常退出、五种损坏、压缩后恢复和继续写入。
