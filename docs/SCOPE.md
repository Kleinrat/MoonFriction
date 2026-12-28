# 数据交换的目标与验收方法

目标为完整实现 [Table Schema v1](https://specs.frictionlessdata.io/table-schema/) 和 [Data Package v1](https://specs.frictionlessdata.io/data-package/)。[逐条能力与限制](COMPATIBILITY.md)列出当前进度，[验证记录](CONFORMANCE.md)列出已执行的对照。显式 v2 声明会得到不支持的诊断。通过下列验收用例不能代表已穷尽 v1 的所有格式组合。

## 从字段到交付

- [字段与约束](../src/core/cast.mbt)处理物理值、缺失值、逻辑类型、格式、边界及枚举。[0.45.1 的七项差异及后续复验](UPSTREAM-V1.md)给出了默认日期时间、可变格式、数字和拓扑引用的独立对照。
- [数据包](../src/core/mixed_package.mbt)解析资源、外置规则、分片 CSV 和内联记录。[校验器](../src/core/validate.mbt)按类型建立主外键，保留错误位置。命令行负责文件访问。只给单表规则时，不能据此证明跨资源引用有效。
- [表结构变化](../src/api/schema_impact.mbt)核对修改规则前后受影响的记录。[跨期比较](CSV-COUNTS.md)按业务键统计差异，结合[历史更正](CORRECTIONS.md)复核。更正回放、监控与行级规则为项目扩展。

## 三个可重跑的应用场景

| 任务 | 操作及通过条件 |
| --- | --- |
| [仓储发货](../examples/standard-exchange/multipart.json) | 商品分两份 CSV，发货单在 JSON 内。把数量改为 0、商品改成 P99。先修正数量下限，再按外键错误恢复第二片的 P30。导出后参考工具应读出 3 件商品、2 条发货记录，编号 9007199254740993 和 9007199254740994 均保持不变。 |
| [成绩导入](../examples/school/datapackage.json) | 学生表第 3 行缺姓名、成绩表第 2 行分数为 N/A。按诊断修好后，成绩表第 3 行的学生 999 仍无匹配。恢复为 2 后，两表分别读出 2 行，分数为 92.5 和 86。 |
| [时区表升级](../examples/iana-tzdb/) | 对 312 条时区记录把 `country_codes` 最大长度收紧为 2。SQLite 逐行核对 34 条新增违规、278 条仍有效。还原规则应准确恢复这 34 条。 |

前两例在临时副本中制造错误，原始文件保持不变。字段出错时 MoonFriction 延后关联校验，Frictionless 可在第一轮同时报告外键错误。测试分别核对两轮结果及导出后的逻辑值。第三例使用公开数据和模拟规则变更。

在源码根目录使用 MoonBit、Node.js 24 和 Python 3.12 运行。

```sh
moon update
sh scripts/build.sh
python3.12 -m venv work/scope
. work/scope/bin/activate
python -m pip install -r scripts/requirements-reference.txt
python scripts/test_import_workflows.py
python scripts/test_schema_impact.py
python scripts/test_reference.py
python scripts/test_upstream_v1.py --report work/upstream.json
python scripts/test_upstream_v1.py --strict --report work/upstream-strict.json
```

[独立调用示例](../examples/check-csv/) · [软件许可](SOFTWARE-NOTICES.md) · [数据来源](DATA-SOURCES.md)
