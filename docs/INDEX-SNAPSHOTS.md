# 保存商品目录索引，反复校验新订单

**从 0.45.1 或更早版本升级**　外键目标表含 `geojson/topojson`，或 `datetime` 显式格式缺少 `%z` 和 `%Z` 时，请使用新文件名重建。字面量 `Z` 和 `%%z` 不提供时区。为防止使用错误的时间键及已被舍入的弧索引，`validate` 和 `update` 会拒绝此类旧索引，原文件保持不变。数字外侧空白与 `datetime any` 的变化只扩展可接受输入，旧版已通过的数据仍可复用。[跨版本回归](../scripts/test_index_field_migration.py)

**从 0.44.9 或更早版本升级**　如果目标表使用 UTF-16、UTF-16LE 或 UTF-16BE，请用新文件名重建 SQLite 索引。旧版可能把字节序相反的多行无表头文本误当一行。`index verify` 仍可检查旧索引本身，`update` 和 `validate` 会拒绝复用这种目标表的旧索引。UTF-8 目标表不受这项变化影响。[字节序及升级测试](../scripts/test_utf16_order.py)

**从 0.43.0 升级。** 如果目标表任一 `integer` 或 `number` 列设置了 `bareNumber: false`，请用新文件名重建索引。旧版可能丢掉 `−９５元` 的负号，或者错误地认证非键列。`index verify` 仍能核对旧文件的完整性，`validate` 和 `update` 会拒绝复用受影响的索引。其他目标表继续按原有契约检查。[升级回归脚本](../scripts/test_numeric_boundaries.py)

从 0.26.0 升级时，如果被索引目标表声明了非空 `x-moonfriction-rowRules`，或其 `number` 字段声明了 `minimum` 或 `maximum`，请在新文件名上运行 `index build`。新规则和小数比较修复改变了哪些目标行可通过。普通目标表的旧索引可以继续复用。

当商品目录更新较少、订单按批到达时，可以先把商品编号写入一个 SQLite 文件。下一批订单可以在另一进程中使用这份索引。需要 MoonBit 编译器、Node.js 22.13 或更高版本，以及支持 SQLite 文件锁和硬链接的本地文件系统。

## 第一次使用

在仓库根目录运行以下命令。例子把所有写入都放在临时目录中。

```sh
moon update
sh scripts/build.sh
work=$(mktemp -d)
cp -R examples/shop "$work/shop"
pkg="$work/shop/datapackage.json"
idx="$work/products.sqlite"
node scripts/cli.mjs index build "$pkg" "$idx" products id
node scripts/cli.mjs index validate "$pkg" "$idx" --source orders
```

接着给订单追加一个目录中还没有的商品编号。第一次校验返回退出码 1，错误会指出订单文件、逻辑行和物理行。补充商品后运行更新，索引版本从 1 变成 2，最后一次校验即可通过。

```sh
printf '9001,9001,1\n' >> "$work/shop/orders.csv"
node scripts/cli.mjs index validate "$pkg" "$idx"
printf '9001,new-product\n' >> "$work/shop/products.csv"
node scripts/cli.mjs index update "$pkg" "$idx" --expect-revision 1
node scripts/cli.mjs index validate "$pkg" "$idx" --verify-keys
node scripts/cli.mjs index verify "$idx"
```

对复合外键，把目标列按引用顺序写在目标表名后，例如 `products region sku`。一个索引可供多个来源表及多条引用同一组目标列的外键共用。省略 `--source` 会检查所有匹配的来源；没有匹配引用会返回错误。`--max-errors N` 控制诊断样本，默认 100，`error_count` 始终记录总数。退出码 0 表示操作成功，1 表示来源数据有错误，2 表示输入、存储或版本条件使操作无法完成。

## 数据变化时的行为

| 变化 | 更新或校验时的处理 |
|---|---|
| 仅收到新订单 | 校验先核对商品原始字节的 SHA-256，再流式读取来源。商品行无需重新解析。 |
| 目标文件未变 | 跳过该分片。整个目标未变时重复更新保留同一版本号。 |
| UTF-8 分片末尾追加 | 旧分片以结束逻辑记录的 LF 结尾，且旧长度以内的 SHA-256 相符时，从旧字节边界继续解析。末尾的 LF 若被转义，后续字节仍属于上一条记录，此时整片重读并替换旧键。 |
| 修改、截断、新增、移除分片 | 对变化的分片计算键计数差，只写入变化的键。每个分片分别保存计数，移除一个重复项后仍能查到其余副本。 |
| 目标列规则、方言或编码变化 | 拒绝复用这份索引。用新的文件名重新建索引。 |
| 同时更新或更新进程退出 | SQLite 写事务串行提交。可用 `--expect-revision` 避免两次更新使用同一旧版本。提交前中断保留此前已提交的版本。 |

MoonBit 的 `SnapshotPlan` 根据描述文件绑定有序目标列及引用列，使用与外存验证相同的类型转换和复合键编码。任一分量缺失即跳过；大整数键保留精度。Node 宿主负责 SHA-256、文件读取和 SQLite 事务。首次构建在目标所在目录暂存并原子建立文件链接，已有同名文件会被保留。索引格式版本和键编码版本一并核对。[独立 MoonBit 消费者](../examples/snapshot-consumer/main.mbt)

常规校验核对索引元数据、目标文件内容和描述规则。接收别人复制来的索引时，`index verify` 还会扫描 SQLite 结构与每个分片的键及计数校验和。`validate --verify-keys` 在同一读事务中检查完整性并校验来源。校验和用于发现意外损坏，分发者身份需要其他机制确认。

**使用边界。** 分片来自本地文件。目标哈希校验仍要读取全部目标字节，更新及校验期间应使用稳定的输入文件。单条 CSV 记录最多 4,194,304 个字符。结果范围为所选外键及相关逐行字段检查；如需检查整个包的唯一性、主键及其他外键，仍应运行 `validate` 或 `validate-external`。

## 可复验的结果

- 十轮修改逐条比较增量索引、从头建立的索引和 Python SQLite 独立查询。覆盖追加、改键、截断、分片增删、重复目标、缺失分量、零修改及超过 2⁵³ 的整数。最后一轮三者均定位到 45 条错误。
- 对真实更新进程在提交前发送 SIGKILL，重新打开仍为版本 1。让两个进程同时从版本 1 更新，只有一个提交版本 2。等长同时间戳修改仍被识别，损坏的键计数和元数据均可检出。
- IANA tzdb 2025b 的 249 个国家或地区建立索引后，校验 423 条时区归属关系，外键错误为 0。输入来自仓库中固定的公开样例。[数据与来源](../examples/iana-tzdb/README.md)
- 本机合成基准从十万条商品开始，每轮追加 100 条，每批检查 1,002 条订单。十轮更新中位耗时 53 毫秒，重建中位耗时 327 毫秒，校验中位耗时 58 毫秒。计时含进程启动，磁盘缓存、硬件和键分布会影响结果。[环境与逐轮原始数据](benchmarks/snapshot-0.16.0.json)

```sh
python3 scripts/test_index_rounds.py
python3 scripts/test_index_recovery.py
python3 scripts/benchmark_snapshot.py --rows 100000
node scripts/cli.mjs index build examples/iana-tzdb/relations.json "$work/iana.sqlite" countries country
node scripts/cli.mjs index validate examples/iana-tzdb/relations.json "$work/iana.sqlite" --source memberships
```

## 大量分片的完整性校验

`SnapshotStore.verify()` 按路径顺序逐条将元数据写入 SHA-256，保留 MFS1 的 JSON 字节和列顺序。键校验只读取分片路径及键摘要。状态体仍包含路径数组，更新时仍需维护分片映射，内存占用会随分片数增加。

2026-12-15 在 macOS arm64、Node.js 24.24.0 上测量。每个分片含零个或一个合成键，两个版本在新进程中交替读取同一份数据库，各运行六次。下表是完整校验耗时及子进程峰值 RSS 的中位数，建库和对照摘要计算在计时外。实验只测快照校验，不衡量 CSV 读入速度。

| 分片数及原始数据 | 0.43.0 峰值 | 本次峰值 | 0.43.0 耗时 | 本次耗时 |
|---|---:|---:|---:|---:|
| [10,000](benchmarks/snapshot-verify-10000.json) | 107.67 MiB | 62.38 MiB | 44.54 ms | 38.03 ms |
| [100,000](benchmarks/snapshot-verify-100000.json) | 438.98 MiB | 114.38 MiB | 425.10 ms | 356.23 ms |

复验时将 `BASE` 设为 [v0.43.0](https://github.com/Kleinrat/MoonFriction/tree/v0.43.0) 源码目录，无需构建。脚本另核对空库、单分片、原始摘要，以及状态、末尾分片和键计数被改动时的拒绝行为。

```sh
node scripts/benchmark_snapshot_verify.mjs --baseline "$BASE" --shards 10000 --rounds 6
node scripts/benchmark_snapshot_verify.mjs --baseline "$BASE" --shards 100000 --rounds 6
```
