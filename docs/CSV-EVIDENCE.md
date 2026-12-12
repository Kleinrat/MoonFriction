# 两条 SKU 消失，两条新增，哪些有依据？

两期商品表都只有 3 行。北区少了 002、003，多了 004、005。先用监控发现变化，再按永久商品标识、审批记录和订单逐项核实。两个命令读取同一组 CSV，复核不会关闭原来的监控告警或修改历史基线。

## 复验示例

在项目根目录运行。源码用户先用 `sh scripts/build.sh` 构建，离线包可直接运行 Node.js 命令。两条命令都应退出 1，分别表示监控发现异常和复核仍有待办。

```sh
node scripts/cli.mjs csv monitor examples/csv-evidence/monitor.json
node scripts/cli.mjs csv evidence examples/csv-evidence/plan.json
```

先看 `report.summary`，再看按优先级排列的 `report.cases`。

| 变化 | 可复查的证据 | 下一步 |
|---|---|---|
| 北区 002 → 004 | 永久身份均为 `["north","P72"]`，审批 CHANGE-12 匹配。旧记录跨 CSV 第 2–3 行，新记录在第 4 行 | O1 还引用 002，需核实。O3 已指向同一商品的新编号 |
| 北区 003 消失 | 身份 `["north","P73"]` 未再出现，审批 RETIRE-15 匹配 | O2 仍断链，核实订单处置记录 |
| 北区 005 新增 | 身份 `["north","P90"]` 首次出现，没有匹配的审批 | 查新增记录。不能据此把 003 和 005 配成一对 |

南区也有 002 和 P72。复合键保留租户边界。示例有一次获批换号、一次获批下架、一个未解释新增、两条直接断链和一条转向同一身份的订单。换号同时占用一个缺失键和一个新增键，所以两进两出共形成三件复核事项。

## 换用自己的两次交付

1. 在 [监控输出](CSV-MONITOR.md) 中找到异常交付的 `delivery` 和 `baseline`。选取该基线最后一个合格批次作旧表，当前交付作新表。若还没有可比基线，应先取得真实旧表。
2. 参照[复核计划](../examples/csv-evidence/plan.json)，在 CSV 所在目录建立计划。把两次交付的主表文件填入 `before` 和 `after`。需要核实订单时也填 `related`。文件须在计划目录内。可以对照[同文件的监控计划](../examples/csv-evidence/monitor.json)。
3. 从主数据系统选取随商品保持不变的独立标识作 `identity`。从可信的变更记录提取**这两次交付之间**的审批。没有可信审批就填 `approvals: []`。两个系统的状态名称和真实业务流程须由数据提供者确认。
4. 核对输出顶层的 `inputs.before.sha256`、`inputs.after.sha256` 和两个可选的 `related_before`、`related_after` 摘要。它们应与监控时间线对应交付的 `input_sha256` 一致，后者按 `tables` 顺序排列。保留 `plan_sha256`、计划原文、输入和报告，便于复查。此命令不自动读取历史回执或验证审批签名。

### 计划字段

- `keys` 和 `identity` 是列名数组。列顺序决定元组顺序。二者各须至少有一个对方未使用的列，可以共享租户列。工具无法仅从列名证明身份永久有效。名称、描述、行序和数量都不作为配对证据。
- 缺少永久标识时可同时填 `identity: []` 和 `approvals: []`。此时只报告业务键变化与引用情况，新增和缺失分开列为 `no_independent_identity`。无法发现同一编号下的身份被替换。
- `approvals` 的每项都要有 `kind`、`before`、`after`、`identity` 和非空 `ticket`。这里的三个数组填实际值，使用字符串保留前导零。只填已批准的事项。工具不会向审批系统求证，`authorized` 仅表示所给记录和两张表的证据相符。
- 可省略整个 `related`。提供时要填写两期订单文件、独立订单键 `keys` 和对应主表键的 `references`。订单键和引用各自至少有一个独立列。一个订单多行时使用稳定的行级键。未提供时 `impact` 为 `null`，订单计数为零表示未检查。

| 审批 kind | before | after | identity |
|---|---|---|---|
| `rekey` 换号 | 旧键 | 不同的新键 | 两期均唯一且相同 |
| `retire` 下架 | 旧键 | `[]` | 旧表唯一，新表未出现 |
| `add` 新增 | `[]` | 新键 | 旧表未出现，新表唯一 |

## 怎样判断证据是否足够

工具按原始文本逐列精确比较，区分大小写和前导零。两期完整数据都参与唯一性检查，包括保留行和业务键冲突行。只有唯一消失键与唯一新增键共享唯一永久身份时，才列出 `rekey` 候选。一个审批不能制造配对。重复或相互竞争的审批不会按先后顺序选取。

| cases 中的 status | 解读 |
|---|---|
| `authorized` | 唯一审批同时匹配端点和永久身份。仍需检查关联订单 |
| `unexplained` | 缺少审批或独立身份。`identity_match_without_approval` 表示身份支持换号，授权仍待证实 |
| `ambiguous` | 永久身份重复、为空，或对侧有空身份，无法确认某身份已消失或首次出现 |
| `conflict` | 审批与数据矛盾、存在竞争审批、相同业务键换了身份，或永久身份出现在其他无法配对的键上 |

还要查看三份明细。业务键缺失或重复时，冲突记录进入 `key_conflicts`，不计入唯一键的 `missing` 和 `added`。永久身份问题进入 `identity_conflicts`。两个列表均给出物理行范围。`approval_checks` 按输入顺序列出 `matched`、`competing_approvals`、`ambiguous_key`、`ambiguous_identity`、`contradicted` 或 `unobserved`。即使变化列表为空，未匹配审批和冲突也会阻止通过。

### 哪些订单优先查

1. **P1** 有直接断链。`affected_keys` 仅包括前后唯一、引用未变、旧目标唯一且现在消失的订单。先按数量降序排列。
2. **P2** 有身份歧义、证据冲突，或订单下落仍待核实。
3. **P3** 变化尚未解释。
4. **P4** 主表变化已获批，所查订单没有上述风险。同级同数量按旧键排序，无旧键时按新键排序。

`order_checks` 追踪原先指向消失或身份变化商品的唯一订单。结果为 `target_removed` 时仍引用旧号，`same_identity` 表示已转向身份一致的新编号。改到其他有效编号会标记 `other_target`，即使外键检查通过也需核实。`order_missing`、`empty_reference` 和 `unresolved_reference` 分别表示订单消失、引用清空、目标缺失或不唯一。这些情况都不能证明订单已修复。

`impact` 单独给出整个关系的[引用变化](CSV-TRACE.md)，包括新增订单引用旧号、原有缺失和子表键冲突。它们不会都算到商品下架头上。`summary` 前六项按复核事项计数，订单部分只统计 `order_checks`。复核支持一层关联表，进一步追踪包裹等关系可使用 `csv trace`。

## 退出码与复验范围

- 0 表示已检查范围内的变化都与审批匹配、没有未匹配审批和身份冲突、关联检查通过。命令不核实价格等非身份字段，字段变化可另用 `csv diff`。
- 1 表示复核完成，仍有需处理的情况。看标准输出 JSON 的 `report`。
- 2 表示输入或执行错误。看标准错误 JSON 的 `message`。例如列名错误、审批数组长度有误、主表键、订单键或永久身份仅含空白字符、文件越界或格式错误。

该命令在内存中读取 UTF-8 逗号分隔文件。计划上限 1 MiB，每个 CSV 上限 16 MiB，最多四个 CSV。没有外存模式。报告含业务编号、物理行号、审批号和文件摘要，分享前需核对内容。

### 嵌入 MoonBit

[可运行示例](../examples/csv-evidence/main.mbt) 调用 `Kleinrat/frictionless/src/core` 的 `analyze_csv_evidence`，接收两个 `LookupTable`、键列、身份列、`Array[CsvEvidenceApproval]` 和可选的 `related~`。调用方应处理 `Err`，成功时使用 `report.is_clean()` 和 `report.cases`。文件读取与 SHA-256 由宿主处理。

```sh
moon run examples/csv-evidence --target wasm-gc
moon test src/core/csv_evidence_wbtest.mbt --target js
python3 scripts/test_evidence.py
```

Python 测试用标准库 CSV 读取数据，SQLite 在两张完整表上分别按键和永久身份统计出现次数，再独立核对换号候选。测试还对照监控摘要、审批冲突和输入失败分支。示例和测试数据均为合成数据。
