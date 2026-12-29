# 导入日期前，先约定字段的含义

同一列里混有 `2024-01-02` 和 `01/02/2024` 时，先确认提供方的月日顺序。只有确认后才在该字段加上 `x-moonfriction-temporal`。这是 MoonFriction 的字段扩展，其他读入端可能忽略它。省略时，严格模式仍拒绝歧义日期。对默认 `datetime` 格式中的无时区 ISO 时间戳，[兼容读取](UPSTREAM-V1.md)保留原值，严格读取拒绝该值。`datetime any` 可读取无时区值，显式格式缺少时区指令时也保留无时区语义。

0.45.5 的 CLI 在未指定字段约定时，默认接受未补零的日期。`date/any` 中月日均可解释且结果不同时优先月日顺序，并发出 `date-ambiguous`。加 `--strict` 可让这两类值触发错误。`--reference-frictionless` 继承日期告警，另改变未声明扩展的 `year` 取值范围。[查看差异](INTEROP.md#七个历史反例)

显式周格式也可能缺少必要信息。例如只写 `%U`，没有年份和星期，不能唯一定位日期。默认与参考读法返回兼容值并给出 `date-week-ambiguous`。建议先核对告警，再决定是否[导出明确日期](INTEROP.md#日期交接)。严格模式在读取这类描述符时拒绝该格式。

| 字段类型 | 原有 format | 扩展值 | 如何解释 |
| --- | --- | --- | --- |
| date | default | `unpadded` | 按 `%Y-%m-%d` 解析，允许 `2024-1-1`。跨工具交换时也可以直接声明该格式 |
| date | any | `month-first` | 两种顺序都合法时优先月日，`01/02/2024` 表示 1 月 2 日 |
| date | any | `day-first` | 同样输入优先日月，表示 2 月 1 日 |
| datetime | default | `assume-utc` | 仅在缺少时区时按 UTC 解释。带偏移的时间照常换算为 UTC，保留小数秒精度 |
| year | default | `four-digits` | 限制为四位 ASCII 数字，范围 0001 至 9999。拒绝 `20241`、负年份和时区后缀 |

`default` 可以省略。两种日月偏好只处理歧义，都会把 `31/12/2024` 解析成 12 月 31 日。要固定顺序，请直接使用 `%m/%d/%Y` 或 `%d/%m/%Y`。未知选项、冲突的类型或格式、把选项放在 schema 顶层都会导致描述符错误。缺失值先按原规则处理。枚举、范围、唯一性和键匹配都检查转换后的值。MoonBit 调用方可用 `parse_table_schema` 读取同一描述符，解析后的 `Field.format` 记录生效格式，变更会出现在 schema diff 中。

## 在源码目录运行

以下示例明确约定 `assume-utc`，两个时间戳代表同一时刻。保留这个约定并给时间戳列增加唯一约束，第二行会报重复。若删掉这个约定，默认校验会对第一行给出告警，两个值作为不同的键保留。加 `--strict` 后第一行会报类型错误。

```sh
sh scripts/build.sh
dir=$(mktemp -d)
cat > "$dir/datapackage.json" <<'JSON'
{"resources":[{"name":"events","path":"events.csv","schema":{"fields":[
  {"name":"day","type":"date","format":"any","x-moonfriction-temporal":"month-first"},
  {"name":"stamp","type":"datetime","x-moonfriction-temporal":"assume-utc"}
]}}]}
JSON
printf 'day,stamp\n01/02/2024,2024-01-02T12:00:00\n2024-01-02,2024-01-02T20:00:00+08:00\n' > "$dir/events.csv"
node scripts/cli.mjs validate "$dir/datapackage.json"
node scripts/cli.mjs validate-external "$dir/datapackage.json"
```

## 独立复验

使用 Node.js 24、Python 3.12 和 [Frictionless 5.21.0 依赖](../scripts/requirements-exchange.txt)，构建后运行 `python3 scripts/test_temporal_policy.py`。[对照脚本](../scripts/test_temporal_policy.py)用参考工具读出日期、时间和年份，按每行的编号关联到标准格式的复合键，再逐行改错一天、一微秒或年份。两个 CLI 各验证 146 组正确键和 146 组错误键，另核对 9 条错误的位置及类型，并检查导出描述符、CSV 和参考工具回读。

参考工具读出的无时区时间本身没有 UTC 含义，脚本按示例的约定显式补上 UTC。参考工具接受年份 `0000`，这里仍然拒绝。其默认月日顺序与 `month-first` 样例一致，`day-first` 则由 [MoonBit 测试](../src/core/temporal_policy_wbtest.mbt)单独验证。以上对照仅覆盖这些样例。
