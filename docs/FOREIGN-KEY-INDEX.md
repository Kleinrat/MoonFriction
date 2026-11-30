# 多个数据表如何共用一份外键索引

商品由地区和 SKU 共同标识。订单、发货记录都要验证这个组合。如果地区和 SKU 分别存在，但没有商品具有这个组合，该记录应报告外键错误。这里使用 Frictionless Table Schema 的有序多字段外键。[标准定义](https://specs.frictionlessdata.io/table-schema/#foreign-keys)

## 算法和调用方式

0.13.0 为每个关系投影目标键，再为每个源键遍历目标数组。目标表有 N 行、源表有 M 行、一个键有 K 个字段时，最坏需要 O(MNK) 次字段比较。

0.14.0 用 MoonBit 的 HashSet 存储由逻辑 Cell 组成的有序元组。先按 schema 转换类型，再构造索引，因此整数 01 可以匹配 1，文本中的分隔符也不会混淆两个字段的边界。哈希表用相等性检查区分冲突。重复的目标键只占一个位置。任一分量缺失的源键沿用已有跳过规则。

在键分量散列成本有界、哈希分布正常的条件下，一次构建、一次检查的预期工作量为 O((N+M)K)。索引占用与不同目标键数和键宽度成正比。批量包仍需保存逻辑表。包校验按目标资源和有序目标字段复用索引，缓存随本次校验结束而释放。

MoonBit 消费者可调用 **ForeignKeyIndex::new** 为已验证的目标表建一次索引，再用 **index.validate** 依次校验订单和发货批次。修改目标数据后应重建索引；每次 validate 返回的行号从该批次的第一条记录起算。测试覆盖目标数据修改、字段反序、复合键的分量边界、缺失值、带符号的零及跨资源缓存。[可运行消费者](../examples/index-consumer/main.mbt) · [核心实现](../src/core/keys.mbt)

## 完整命令行基准

同一台 arm64 Mac、Node v24.22.3、moonc 1.0.0-rc1 的 JS release 构建。主数据是合成商品目录，两张来源表分别代表订单和发货。样本含超过 JavaScript 安全整数范围的 SKU、带前导零的等价值、缺失外键和错误组合。SQLite INTEGER 可以精确表示本样本的 SKU。用 SQLite 带复合主键的反连接独立计算错误资源、逻辑行号、错误码和字段；每次计时都核对完整列表。

| 商品数 | 两表引用总数 | 错误记录 | 0.13.0 中位耗时 | 0.14.0 中位耗时 |
|---:|---:|---:|---:|---:|
| 1,000 | 2,000 | 44 | 67.08 ms | 61.00 ms |
| 4,000 | 8,000 | 172 | 174.36 ms | 83.55 ms |
| 8,000 | 16,000 | 344 | 463.19 ms | 108.55 ms |

每种规模先各预跑一次，再交替顺序各测五次，每次使用新 Node 进程。计时包含进程启动、读取、类型转换、索引构建、校验和诊断输出；SQLite 生成预期结果与事后断言在计时外。最大样本的耗时约为旧版的 23%。这是本机端到端结果，未测量峰值内存或生产流量。CI 保存本次运行的原始计时并核对正确性。[五次原始计时](benchmarks/foreign-keys-0.14.0.json)

从源码根目录复现（先安装项目所需的 MoonBit、Node 与 Python 3）：

```sh
baseline_dir=$(mktemp -d)
git worktree add --detach "$baseline_dir/baseline" v0.13.0
(cd "$baseline_dir/baseline" && moon update && sh scripts/build.sh)
moon update && sh scripts/build.sh
python3 scripts/benchmark_foreign_keys.py --baseline "$baseline_dir/baseline"

```

仅复验当前构建可省略 baseline 参数。以下两条命令分别验证主库回归和测试能否发现错误：

```sh
moon test --target js
python3 scripts/test_foreign_key_mutation.py
```

后一条命令先核对当前构建，再在临时目录编译仅保留复合键首列的修改版。256 行目标表对应两张各 256 行的来源表。SQLite 报告 10 条错误，修改版只报告 6 条；脚本要求观测到这一类诊断差异，编译失败也会使测试失败。CI 在每次提交上执行这项检查。

## 真实数据交换

[IANA 示例](../examples/iana-tzdb/README.md)将版本固定的国家表、时区表和一对多归属关系组成一个数据包。参考测试验证 423 条归属关系，并在临时副本追加一个错误国家代码；MoonFriction 和 Frictionless 5.21.0 都指出文件第 425 行。这里使用公共数据和独立工具作为验证依据。
