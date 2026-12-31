# 修改表规则之前，先看哪几条数据会受影响

IANA 的一条时区记录可以对应多个国家。假设维护者想把国家代码列收紧为最多两个字符，`Europe/Zurich` 的 `CH,DE,LI` 就会被拒绝。下面用同一份时区数据比较新旧规则，然后核对全部受影响的行。数据取自公开的 [IANA tzdb 2025b](https://github.com/eggert/tz/blob/2025b/zone1970.tab)，两版规则是本项目设计的迁移案例。

## 三分钟复验

从仓库根目录构建后运行以下命令。Windows 便携版用户可以用 `.\moonfriction.cmd` 代替 `node scripts/cli.mjs`，包内附有三个输入文件。

```sh
node scripts/cli.mjs schema impact examples/iana-tzdb/schema.json examples/iana-tzdb/single-country.schema.json examples/iana-tzdb/zones.csv --max-examples 3
```

312 条记录中，278 条在两版规则下都通过，34 条新增失败，两版都失败和恢复通过的记录各为 0。第一条新增失败是第 2 条记录，位于 CSV 第 3 行，触发 `country_codes` 的 `maxLength`。交换两个 schema 后，34 条记录全部归入恢复通过。每类最多展示 3 条样例，汇总计入全表。将上限设为 0 可以只取计数。

| 退出码 | 在数据发布流程中如何处理 |
| --- | --- |
| 0 | 完成扫描，未发现从通过变为失败的记录。看 `invalid_in_both` 可了解两版均有诊断的记录数。 |
| 1 | 完成扫描，发现新增失败。按 `regressions` 的逻辑记录号、CSV 起止行和规则定位。 |
| 2 | 比较无法完成。检查描述符、字段顺序、外键范围、CSV 语法、文件路径与参数，再次运行。 |

按记录计数，每条记录只进入一个类别。两版都有错误而错误种类发生变化的记录归入 `invalid_in_both`。每条变动样例给出拒绝它的那一版规则的一条诊断。已有错误同样需要阻断时，另用 `validate-stream` 校验目标规则。扫描中断的报告没有完整影响统计。

## 同一份输入如何比较两次判定

`SchemaImpact::new` 接受同一表头与两版独立 Table Schema。导入程序每读到一行，就向 `feed` 传入一组已分列的字符串；`finish` 返回计数和样例的独立快照。CSV 命令可沿用 `--dialect FILE`、`--delimiter` 与 `--quote`。两版规则需要相同的字段名和顺序。涉及外键时应在数据包层校验。[独立 MoonBit 消费者示例](../examples/impact-consumer/main.mbt)

MoonFriction 的批量校验会优先报告字段错误。某条记录出现主键重复，后续记录又出现字段错误时，批量校验最终只返回字段诊断。为了与这个行为一致，影响分析同时维护新旧规则各自是否计入主键诊断的四种组合。扫描结束后选择正确的一组计数和样例。CSV 解析一次，各版本分别维护自己的类型、唯一约束和主键索引。样例空间最多为每类上限的八倍；精确键索引仍随不同键值的数量增长。[MoonBit 实现](../src/core/schema_impact.mbt)

## 如何核对结果

- 执行 `python scripts/test_schema_impact.py`。Python 的 CSV 读取器独立导入时区记录，SQLite 的长度查询列出全部 34 个逻辑行号。测试逐一核对正反两个方向，并检查取 0、3、100 个样例时的计数。
- 执行 `moon test --target js`。回归用例在每增加一条记录后，重新运行两次批量校验，用错误行集合核对流式结果。这可发现后到的字段错误使先前主键诊断失效的情况。[回归用例](../src/core/schema_impact_wbtest.mbt)
- UTF-8 中文字符跨字节块、跨行 CSV、引号未闭合和文件缺失走 CLI 实测。Windows CI 解压实际发布的 ZIP，以自带运行时复验 IANA 案例。[持续集成](https://github.com/Kleinrat/MoonFriction/blob/v0.46.0/.github/workflows/ci.yml)

## 其他可独立复验的工程结果

| 问题 | 实测结果 | 复验材料 |
| --- | --- | --- |
| 多张表引用相同的键，能少建几次索引？ | 50 张合成表、142 条外键，实际构建 94 个索引；7,104 条错误逐条对照 SQLite。 | [多表规划与基准](RELATIONSHIP-PLAN.md) |
| 数据太大时，能否仍定位到具体行？ | MBTA 公开快照含 1,668,260 条到站记录。追加一个不存在的车站引用后，报告定位到第 1,668,261 条记录。 | [公开数据、校验方法与原始结果](EXTERNAL-VALIDATION.md) |
| 目标表每次只追加少量数据，更新值不值得？ | 在记录的十万行样例上，增量更新中位耗时 53 ms，全量重建 327 ms。数值对应文中机器与数据。 | [实验配置、十轮测量和恢复测试](INDEX-SNAPSHOTS.md) |

### 重复记录的首次位置

报告样本的 `lines` 是本条记录的 CSV 起止行。若诊断为唯一值或主键重复，且首次记录有物理行号，还返回 `first_occurrence_lines`。两端都包含在范围内，表头计入行号。MoonBit 调用者可将样本的记录号传给 `SchemaImpact::first_occurrence_lines`。正向比较取新规则的诊断，反向放宽规则时取旧规则的诊断。

识别重复使用转换后的字段值。整数列中的 `01` 和 `1` 相等，文本列则保留前导零。启用影响样本时，每个受唯一约束的不同值或主键额外保留首次出现的位置。将样本数设为零时只维护成员集合。
