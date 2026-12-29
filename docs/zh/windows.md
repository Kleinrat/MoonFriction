# 在 Windows 上使用 MoonFriction

[小型原生包](https://github.com/Kleinrat/MoonFriction/releases/download/v0.45.5/MoonFriction-0.45.5-native-windows-x64.zip)可直接校验数据包、处理大 CSV、比较两期或核验交付。解压后进入程序目录，在 PowerShell 中运行 `.\moonfriction.exe replay`。再试 `.\moonfriction.exe validate examples/shop/datapackage.json --format text`。下方 `.cmd` 命令适用于带 Node 的便携包。[两种选择](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/NATIVE-CLI.md)

从 [0.45.5 发布页](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.45.5) 下载 `MoonFriction-0.45.5-windows-x64.zip`。右键选择「全部解压」，进入含有 `moonfriction.cmd` 的 `MoonFriction` 文件夹，在资源管理器地址栏输入 `powershell` 并回车。便携包包含 Node.js 24 的 x64 运行时、编译后的 MoonBit 核心、订单、公交时刻表、转义测站记录和 IANA 时区样例，首次运行即可离线使用。

便携包中运行 `.\moonfriction.cmd validate examples/frictionless-import/datapackage.json` 可查看两条告警。程序保留无时区的日期时间，对独立几何对象做结构检查。加 `--strict` 后改报两个类型错误，退出 1。[字段对照](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/UPSTREAM-V1.md)

在 `csv monitor` 的参数中加入 `--external --state-dir state`，下次使用同一目录和追加后的完整计划即可续算。请在本机磁盘单独存放状态与原始输入。参阅[检查点与恢复](../MONITOR-INCREMENTAL.md)和[异常归因](../MONITOR-CAUSES.md)。

## 核对字段变化和文件回执

解压后在包根目录打开 PowerShell。运行 `.\moonfriction.cmd csv lineage examples/csv-lineage/plan.json`，示例内故意保留三类副本差异，报告完整且退出码为 1。文件完整性工具使用同目录下的 `shard-integrity.cmd`。运行 `.\shard-integrity.cmd build examples/shop "$env:TEMP\moonfriction-shop.sqlite"` 可在交付目录之外新建索引，数据库文件名必须尚未被占用。请另行保管返回的 `receipt`，后续复核须用可信回执。[增量更新条件](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/SHARD-INTEGRITY.md)

## 验证第一张订单

```powershell
.\moonfriction.cmd validate .\examples\shop\datapackage.json
$LASTEXITCODE
```

看到 `"ok": true` 和退出码 `0`，表示两张表的类型、字段约束和订单引用均通过。再试一份有错误的订单。

```powershell
.\moonfriction.cmd validate .\examples\broken-foreign-key\datapackage.json
$LASTEXITCODE
```

这次退出码为 `1`。在输出中找 `foreign-key`，可以看到 `orders` 的第 1 条记录引用了商品表中不存在的商品。文件不存在或参数错误时退出码为 `2`。

## 回放补交和复发，检查大表

```powershell
.\moonfriction.cmd csv monitor .\examples\csv-monitor\plan.json --external --memory-mib 16 --history .\receipts
$LASTEXITCODE
.\moonfriction.cmd csv trace .\examples\csv-trace\plan.json --external --memory-mib 16
$LASTEXITCODE
```

第一条命令用磁盘索引回放九次交付。检查大表时请在临时盘留足空间，`counts` 是完整统计，`examples_truncated` 标明是否省略明细。示例最终已修好，退出 0。第二条命令单独验证有断链的五表示例，预期退出 1。工作目录需要有写入权限，回执目录需要支持硬链接。[连续监控说明](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/CSV-MONITOR.md)

## 找出缺少的流水和受影响的订单

```powershell
$s = '.\examples\store-counts'
.\moonfriction.cmd csv diagnose "$s\before.csv" "$s\after.csv" "$s\before-orders.csv" "$s\after-orders.csv" --key 流水号 --group 商品 --group 门店 --child-key 订单号 --ref 流水号
$LASTEXITCODE
```

预期退出 1。北店缺少 B02、B03，订单 A 仍引用消失的 B02。其他三笔异常订单的情况见 `impact.findings`。[详细说明](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/CSV-DIAGNOSIS.md)

## 比较两次交付的商品与订单

在解压目录依次运行三条命令，先比较项目自制的合成时刻表（删除 3 站，保留 3 站），再比较商品，最后找出失去有效引用的订单。

```powershell
$sample = '.\examples\csv-versions'
$trip = ".\examples\corrections\timetable"
.\moonfriction.cmd csv diff "$trip\before.csv" "$trip\after.csv" --key trip_id --key stop_sequence
.\moonfriction.cmd csv diff "$sample\old-products.csv" "$sample\new-products.csv" --key sku
.\moonfriction.cmd csv impact "$sample\old-products.csv" "$sample\new-products.csv" "$sample\old-orders.csv" "$sample\new-orders.csv" --parent-key sku --child-key order_id --ref product
```

商品编号 `001` 被删除，编号 `1` 的商品改了名称。订单 A 始终引用 `001`，报告原因为 `target_removed`。订单 B 改用了缺失的编号，原因是 `reference_changed`。前两条比较命令返回 0，第三条影响分析命令返回 1。[字段和复验方法](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/CSV-VERSIONS.md)

## 查一个班次是否比上期少了停靠记录

```powershell
$before = '.\examples\transit-replay\week-1\stop_times.txt'
$after = '.\examples\transit-replay\missing-stop\stop_times.txt'
.\moonfriction.cmd csv counts $before $after --group trip_id
$LASTEXITCODE
```

这个受控样例从班次 T1 的 3 条记录中移去 1 条。默认阈值会提醒复核，退出码为 1。如果业务允许少一站，可以加上 `--min-drop 2`，本次退出码为 0。请结合调度安排判断是否需要补交记录。[规则和公开数据复验](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/CSV-COUNTS.md)

## 按商品和门店一起核对

```powershell
.\moonfriction.cmd csv counts .\examples\store-counts\before.csv .\examples\store-counts\after.csv --group 商品 --group 门店
```

两期各有 6 条。商品 `001` 在北店减少 2 条，南店增加 2 条，命令返回 1。移除 `--group 门店` 再运行，按商品汇总后没有提醒，返回 0。

## 导出给其他软件使用的 CSV

在解压目录打开 PowerShell，选择一个尚未使用的输出名，目标放在支持硬链接的本地 NTFS 卷。

```powershell
.\moonfriction.cmd csv normalize .\examples\escaped-csv\readings.csv .\portable.csv --dialect .\examples\escaped-csv\dialect.json
```

结果应显示 `records=4`、`rows=3`、`columns=3`。其中一条北站备注占两行，导出后仍是一个字段。[复验步骤](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/CSV-NORMALIZE.md)

## 核对同一行的两个字段

```powershell
.\moonfriction.cmd validate-stream .\examples\row-rules\cycles.schema.json .\examples\row-rules\cycles.csv
```

原始七条循环记录全部通过。另存一份 CSV，把第 4 行开头的 `4,5` 改为 `4,4`，再把命令的最后一个参数换成副本路径。应看到 `row-rule`、两个下标和源文件第 4 行。

## 试一次规则变更

```powershell
$d = '.\examples\iana-tzdb'
.\moonfriction.cmd schema impact "$d\schema.json" "$d\single-country.schema.json" "$d\zones.csv" --max-examples 3
```

312 条时区记录中有 34 条因新规则而失败。命令返回 1，并给出前三条新增失败的记录及其 CSV 行号。交换两个规则文件后，报告 34 条恢复通过。[完整说明与对照实验](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/SCHEMA-IMPACT.md)

## 检查自己的数据

将下面的示例路径替换为自己的文件。命令行路径可以含中文和空格，请用引号括住。描述文件内的资源路径使用相对路径和正斜杠，例如 `data/orders.csv`。CSV 和 JSON 文本请保存为 UTF-8。

```powershell
.\moonfriction.cmd validate "D:\项目资料\订单 数据\datapackage.json"
```

## 查看表间关系、导出或复用索引

```powershell
$package = '.\examples\shop\datapackage.json'
.\moonfriction.cmd plan $package --analyze
.\moonfriction.cmd export $package '.\导出样例'
.\moonfriction.cmd validate '.\导出样例\datapackage.json'
.\moonfriction.cmd index build $package '.\商品.sqlite' products id
.\moonfriction.cmd index validate $package '.\商品.sqlite'
```

首次导出使用一个新目录。索引文件请放在支持硬链接的本地 NTFS 卷；首次创建使用新文件名。更新数据后用 `index update` 刷新索引。若要校验下载完整性，可在解压前执行 `Get-FileHash .\MoonFriction-0.45.5-windows-x64.zip -Algorithm SHA256`，与同一发布页的校验值核对。

## 从源码构建

开发者可以安装 [MoonBit Windows 工具链](https://docs.moonbitlang.com/en/latest/tutorial/tour.html) 和 Node.js 24 x64，再在仓库根目录运行以下命令。便携包用户可以跳过这一步。

```powershell
moon version --all
moon update
moon check --target js
moon build --target js --release
moon test --target js
node scripts/cli.mjs validate examples/shop/datapackage.json
```

CI 使用 Windows Server 2025 x64 原生构建，并在干净的临时目录内解压验证实际发放的 ZIP。发行物面向 x64 命令行；Windows 桌面版与 ARM64 原生运行时的测试范围见发布说明。

## 核对两张表

在解压后的 MoonFriction 目录中运行。便携包已附这两张公开数据表。

```powershell
.\moonfriction.cmd reconcile examples/iana-tzdb/countries.csv examples/iana-tzdb/memberships.csv --key country country
```

报告中 `matched` 为 423，`unused_master_keys.count` 为 2。[字段和退出码](https://github.com/Kleinrat/MoonFriction/blob/v0.45.5/docs/RECONCILIATION.md)

加入 `--trim-keys` 可忽略编号两端空白。网页的「下载全部问题 CSV」可以直接在 Excel 中打开。使用 Windows 自带的 cmd.exe 时，可在命令末尾添加 `--format csv > issues.csv`，将完整问题清单按原始 UTF-8 字节写入文件。

## 读取带转义符的测站记录

在解压目录的 PowerShell 运行下面的命令。预期有三条有效记录，第二条记录的备注跨两行。

```powershell
.\moonfriction.cmd validate .\examples\escaped-csv\datapackage.json
```

## 离线核对大文件、关联和交付

在解压后的 MoonFriction 目录打开 PowerShell。下面三个受控样例都应发现异常并返回 1。大文件结果逐行输出 JSON，最后一行必须带有 `complete=true`。第四条用原始生产文件核对，预期返回 0。

```powershell
.\moonfriction.cmd csv diagnose examples/store-counts/before.csv examples/store-counts/after.csv --key 流水号 --group 商品 --external --memory-mib 4
.\moonfriction.cmd csv trace examples/csv-trace/plan.json
.\moonfriction.cmd csv manifest verify examples/csv-manifest/manifest.json examples/csv-manifest/received.csv
.\moonfriction.cmd csv manifest verify examples/csv-manifest/manifest.json examples/csv-manifest/producer.csv
```

## 局部修订与换号复核

在解压目录运行，第一条复用或建立本机检查点。第二条会报告两笔断链订单，预期退出 1。

```powershell
.\moonfriction.cmd csv monitor examples/csv-monitor/plan.json --external --state-dir .\local-state --row-delta
.\moonfriction.cmd csv evidence examples/csv-evidence/plan.json
```

见[行级监控](../ROW-DELTA.md)和[核对审批](../CSV-EVIDENCE.md)。
