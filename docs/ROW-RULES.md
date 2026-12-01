# 在同一条 CSV 记录内比较两列

一个循环的开始样本应早于结束样本。如果两列都是非负整数，单独检查每一列仍会放过 `4,4`。在 Table Schema 中加入 MoonFriction 扩展，就能指出是哪条记录的开始和结束相等。

```json
"x-moonfriction-rowRules": [
  {"left": "start_index", "op": "<", "right": "end_index"}
]
```

## 用 MoonRainflow 的输出复现

在仓库根目录运行以下命令。验证脚本仅用 Python 标准库，数据已附在仓库中。

```sh
sh scripts/build.sh
python3 scripts/test_row_rules.py
```

1. MoonRainflow 公开的 7 条记录全部通过。物理第 4 行以 `4,5` 开头。
2. 脚本只在临时副本中将这一行改为 `4,4`。批量和流式校验均报告 `row-rule`，指出第 3 条数据位于 CSV 第 4 行，并给出 `start_index=4`、`end_index=4`。
3. 恢复原始字节后，7 条记录再次全部通过。这个错误是为演示而引入的。[上游原始输出](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/examples/mathworks-nine.cycles.csv) · [数据来源、校验值与许可证](../examples/row-rules/NOTICE.md)

如已有按上游说明构建的 MoonRainflow，可让脚本调用真实生产程序，要求它从九个输入样本重新生成的 CSV 与仓库样例逐字节相等。也可用已经构建的 MoonFriction 0.26.0 命令行进行同输入对照。两个选项可单独使用。[上游构建和导出命令](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/README.md#L91-L101)

```sh
python3 scripts/test_row_rules.py --producer /path/to/MoonRainflow --baseline-cli /path/to/MoonFriction-0.26.0/scripts/cli.mjs --json
```

0.26.0 会接受带 `4,4` 的副本，也会在普通单列上限 `maximum: 1.3` 下错误拒绝 `1.21`。当前版本分别给出一条行规则诊断和零条上限诊断。

## 用于自己的表

支持 `<`、`<=`、`=`，操作数填写本表的 `integer` 或 `number` 列名，两种数值类型可以混合。缺失值交给 `required` 检查，无法转换的值交给字段类型检查。任一侧缺失或转换失败时跳过该比较，避免报告第二个误导性错误。写错列名或使用不支持的类型、运算符会得到 `row-rule-schema`。

| 自制示例 | 关系 | 复验内容 |
|---|---|---|
| 库存 | 已预留量 ≤ 现存量，现存量 = 盘点量 | 同一行可触发两条规则，也可比较整数与十进制数。[库存规则](../examples/row-rules/inventory.schema.json) |
| 温度 | 最低温 ≤ 最高温 | 地点名含换行，错误定位到完整的 CSV 第 3–4 行。测试用 Python Decimal 和 SQLite 分别计算预期结果。[温度规则](../examples/row-rules/temperatures.schema.json) |

```sh
node scripts/cli.mjs validate examples/row-rules/datapackage.json
node scripts/cli.mjs validate-stream examples/row-rules/temperatures.schema.json examples/row-rules/temperatures.csv
```

[直接操作七条记录](https://kleinrat.github.io/MoonFriction/#row-rules) · [同一规则在下游仓库的通过、失败与恢复](ROW-RULES-CI.md)
