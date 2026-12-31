# MoonFriction 的调用与升级

## 安装正式版 0.46.1

在自己的 MoonBit 模块目录运行以下命令，再在调用包的 `moon.pkg` 导入 `"Kleinrat/frictionless"`。

```sh
moon update
moon add Kleinrat/frictionless@0.46.1
```

正式安装使用 0.46.1。GitHub 曾单独发布 `v1.0.0`。0.29.0 增加两期比较和显式标准版本识别，0.30.0 增加按业务编号比较两期记录数的接口。0.30.1 优化普通 CSV 的计数耗时，0.30.2 优化带引号和跨行备注的 CSV，0.30.3 修复 Unicode 日期文字与包内点路径的导入。0.30.4 补齐隐藏文件夹、合法 POSIX 冒号路径和 ISO 日期上下限，并更新 tag CI 与独立 asset-loans 消费。0.30.5 修复紧凑日期和包内重复路径分隔符。0.30.6 显式声明 JS 接口包及其导出函数。0.30.7 将组合编号检查接入网页和离线示例。0.31.0 增加按记录编号定位缺失、移组和下游影响的 [MoonBit 诊断入口](CSV-DIAGNOSIS.md)。0.32.0 增加 [磁盘归并](CSV-EXTERNAL-DIAGNOSIS.md)、[多表追踪](CSV-TRACE.md) 与[交付核对](CSV-MANIFEST.md)。0.33.0 提供外存追踪与交付核验、[多期监控接口](CSV-MONITOR.md)和[公开基准](PUBLIC-BENCHMARK.md)。0.34.0 增加[单窗口统计接口](../examples/window-consumer/main.mbt)和[大表连续监控](MONITOR-SCALE.md)。0.35.0 提供 [inspect_csv_delivery 和 explain_monitor_causes](MONITOR-CAUSES.md) 及 [CLI 增量检查点](MONITOR-INCREMENTAL.md)。0.36.0 增加[身份与审批证据接口](CSV-EVIDENCE.md)、[行级增量监控](ROW-DELTA.md)及[十万组差分复验](DIFFERENTIAL.md)。[MoonBit 计数示例](../examples/counts-consumer/main.mbt) · [公交复验](CSV-COUNTS.md)

从固定源代码切换时，在已有工作区中移除旧版本地库成员，避免其覆盖注册表依赖，然后运行 `moon tree` 确认实际版本。[GitHub Release](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.46.1) · [Mooncakes 包](https://mooncakes.io/docs/Kleinrat/frictionless@0.46.1) · [MoonBit 工作区](https://docs.moonbitlang.com/en/latest/toolchain/moon/workspace.html)

## 0.46.0 Python 业务规则

新增 `FieldPattern::matches(String) -> Result[Bool, String]`。调用 `PatternMode::Python.compile` 后请用 `matches` 区分不匹配和执行超限。旧 `matcher` 字段保留给可直接表示的规则，解释器专用规则在该字段上始终不匹配。`validate` 自动分派，超限单独报告 `pattern-limit`。

升级时请检查形如 `[A-Z-[IO]]` 的原始规则。现在 Python 模式优先按接收工具的括号边界执行。默认的 XML Schema 判定保持不变。要交给 Python 工具并保留原合同，请[导出转换副本](PATTERNS.md#商品编号为什么在下游变了)。

## 0.45.8 规则转换

`src/core` 增加 `portable_pattern`、`python_export_pattern` 和 `canonical_pattern`。三者均返回 `Result[String, String]`。前两者默认保留严格区块名要求，可显式指定 `normalize_blocks=true`。默认校验与导出规则保持不变。[导出与回读](PATTERNS.md#把规则交给其他工具)

## 0.45.7 正则选择

可在 `FieldPolicy` 上调用 `with_patterns(Xsd)` 或 `with_patterns(Python)`。得到的 `ValidationPolicy` 支持解析字段、表和数据包。无需改变既有的日期与 CSV 策略。默认导入发现两种解释对同一值给出相反结论时会记录 `pattern-dialect`，按 XML Schema 判定。显式选择任一种正则后不再比较另一种。[示例、语法边界与验证命令](PATTERNS.md)

## 0.45.6 升级提示

[Table Schema v1](https://specs.frictionlessdata.io/table-schema/#constraints) 的 `constraints.pattern` 采用 [XML Schema 正则](https://www.w3.org/TR/xmlschema-2/#regexs)。默认、`--strict` 和流式校验都要求整值匹配。普通位置的 `^`、`$` 是字面字符，`[^...]` 仍表示取反。

| 期望 | JSON 中的字段约束 |
| --- | --- |
| 只接受 `AB` | `{"pattern":"AB"}` |
| 只接受含符号的 `^AB$` | `{"pattern":"^AB$"}` |
| 含符号且也要交给旧锚点读法 | `{"pattern":"[\\^]AB[$]"}` |

向前迁移时先用正反例检查旧规则。0.45.6 的行为如下。Native 的 `validate`、`validate-schema` 和 Node 的 `validate`、`validate-external` 可显式加 `--reference-frictionless`，MoonBit 可用 `FieldPolicy::Reference5`。该选项保留旧首尾锚点与 `\$` 的读法，也会改变[年份和 CSV 恢复行为](INTEROP.md#七个历史反例)。它不提供完整的 Python 正则引擎。旧规则里用于匹配金额符号的 `\$` 请改成 `[$]`。惰性量词、前瞻或错误的重复区间会报描述符错误。

0.46.1 的常规大计数和深层规则改用[计数引擎](PATTERNS.md#大计数和深层分组)。使用 `FieldPattern::matches` 获取判定或超限错误。需要有序解释的 Python 规则保留 64 层和 65,536 展开预算。[独立验证结果](CONFORMANCE.md#字符串-pattern-的整值匹配)

`csv diff` 保留输出字段、顺序和物理行号。第二表按记录处理，原始文本、首表、键和实际差异仍占用内存。[重放三天机场数据](CONSUMER-AIRPORTS.md#复核原生程序)

## 0.45.5 升级提示

- 显式格式的文字匹配支持非 ASCII 大小写。原先被拒绝的写法可能与已有主键指向同一天，建议重新检查唯一性。
- `FieldPolicy::Frictionless5` 和 `Reference5` 对不完整或混用的两类周数给出 `date-week-ambiguous`。显式检查 `ImportWarnings`，或用 `StrictV1` 拒绝这些格式。可运行[外部调用示例](../examples/date-consumer)。
- 普通导出继续严格检查。给 Node 的 `export` 加 `--portable-dates` 可将 C 风格日指令交给 Python 读取，也可以把已确认的周日期转为日历日期。[使用条件](INTEROP.md#日期交接)

## 0.45.4 升级提示

- CLI 默认接受普通包内隐藏目录，对未补零及可推断的歧义日期提示位置。日期和引号策略见[对照表](INTEROP.md#七个历史反例)。只信任特定隐藏路径时请传完整的 `--bind-hidden` 清单。
- `@core.FieldPolicy::Reference5` 增加参考年份规则。若希望恢复损坏引号，用同一策略解析混合描述符，同时向 `validate_mixed_package` 或 `ExternalPlan::new` 传入 `policy=`。未传入的调用继续严格读取引号。匹配 `FieldPolicy` 所有分支的代码需处理新成员。
- Node 校验可传 `referenceFrictionless: true`。有兼容告警的包不能直接作为严格验证后可导出的数据包使用。

## 0.45.3 升级提示

- 原生 `validate`、`validate-schema`（含 `--external`）和 Node `validate`、`validate-external` 对两种输入改为告警后继续检查。默认格式的 ISO 日期时间可以缺时区，独立 TopoJSON 几何对象可以缺少外部弧表。若业务要求这两类输入校验失败，升级时加 `--strict`。[示例与限制](UPSTREAM-V1.md)
- 处理 JSON 时可把缺失的 `warning_count` 视为 0。`warnings` 仅列出最多 100 条，实际总数见 `warning_count`。退出码 0 仍可能有告警。
- [MoonBit API](../src/core/pkg.generated.mbti) 的 `@core.parse_table_schema(text)` 和 `@core.parse_descriptor(text)` 继续严格校验。需要兼容读取时使用 `@core.FieldPolicy::Frictionless5.parse_table_schema(text)` 或 `@core.FieldPolicy::Frictionless5.parse_descriptor(text)`。策略在解析约束和枚举时即生效。CLI 的告警字段属于命令行报告。

## 0.45.2 升级提示

- [字段转换](UPSTREAM-V1.md)调整了数字两侧的空白、无时区的时间及拓扑弧索引。比较键不再把本地时间和 UTC 时间判为相同。已确认数据是 UTC 时，请写明时区或使用[显式约定](TEMPORAL-POLICY.md)。
- 升级前请检查[外键目标表索引](INDEX-SNAPSHOTS.md)。新版本接收的值可能无法在旧版读取。若降级，请用原始数据按旧规则重新建索引。

## 0.45.1 升级提示

- [PageStore 与 PagedIndex](EMBEDDED-INDEX.md) 供库调用方接入已有的存储，支持固定路径清单的局部更新。原生程序另有 [edit-index](DISK-INDEX.md) 用于增删改名。旧程序需要读取条目数已变更的索引时，请先导出 JSON。
- [DeliveryMonitor](MONITOR-REVISION.md) 可在内存中修订一段历史。持久化监控仍按顺序追加。可在独立的 [MoonBit 示例](../examples/embedded-audit/) 中验证。
- [日期与时间](INTEROP.md) 放宽了部分显式组合格式。在 CLI 中，非法 JSON 描述符和引用类型错误按校验失败处理，返回 1。文件不可读或字节解码失败返回 2。

## 0.45.0 升级提示

可继续使用原来的库入口、JSON 清单、回执和证明。安装后先在原生程序旁运行 `./moonfriction replay`。新增的本地 `MFDI1` 索引按需启用，用可信回执导入已有清单即可。已有 Action 默认沿用发现问题即失败的策略，配置 `baseline` 和 `fail-on: new` 才会只阻止新增异常。升级不改变 [七项已知差异](INTEROP.md)。

[原生数据包验证](NATIVE-VALIDATION.md) · [索引迁移与故障恢复](DISK-INDEX.md) · [生产方接入模板](producer.md)

## 0.44.9 升级提示

如果原生 CLI 在读取自身写出的清单时报告 `Unexpected end of file`，请保留清单和可信回执，用 0.44.9 原样重试。旧清单、回执和证明无需转换。增量更新仍要求完整的可信变更列表，未列入的文件内容不会被检查。详见[大清单读取与回归测试](NATIVE-CLI.md#大清单读取与回归测试)。

## 0.44.8 升级提示

默认日期、路径、引号策略及既有交付凭据保持兼容。为旧数据选择[字段时间约定](TEMPORAL-POLICY.md)或[本地文件授权与引号修复](INTEROP.md)，再复查修复记录。已有事件核对可加 [`--previous`](EVENT-COMPARISON.md) 比较两次交付，原命令仍核对单期。原生清单可直接读取旧版状态。

## 0.44.7 升级提示

0.44.6 的清单、回执和证明可继续使用，无需转换。新增 `ShardTree::index_of` 与 `entry_at`，未知路径和越界位置都返回 `None`。只校验部分路径时，未选文件的内容仍然未经核实。参考[两份文件交接示例](DELIVERY-REPLAY.md)和[原生程序的内存实验](NATIVE-CLI.md#交付清单的内存开销)。

RC3 将所有字段都设为私有的公开结构体列为警告。现在这 19 个类型在接口文件中显示为抽象类型，调用方仍能使用原类型名、构造方法和公开方法。原本可读的字段保持可读。

流式校验可以用 `validator.error_sample().total()` 查看当前类别的错误总数，用 `validator.error_sample().get(0)` 读取一条留存的诊断。编号从 0 开始，超过保留数量或为负数时返回 `None`。即使 `max_errors=0`，总数仍会增加。这个视图随同一类错误的累计而变化，出现字段错误后会优先报告字段问题。每次处理新行后重新取视图。需要留存独立副本时调用 `finish()`。

## 0.44.6 升级提示

新增可选的原生程序和 `Kleinrat/frictionless/src/core` 中的 `ShardTree`。原有 JavaScript 和 SQLite 用法保持不变。两种程序可交换 MFD1 回执及单文件证明，各自的 JSON 与 SQLite 状态文件不能互换。跨工具迁移请从可信原件重建清单并核对内容根，保留原修订历史。[原生工具指南](NATIVE-CLI.md)

追踪计划、事件规则和文件证明现在会拒绝重复的 JSON 成员名和依赖浮点舍入才能通过的索引值。已有配置如包含同名成员，请保留预期的那一个。使用数值索引时，`1.0` 和 `1e0` 可用，`1.00000000000000001` 会被拒绝。

## 0.44.5 升级提示

本次修正显式日期时间格式。原来拒绝的部分 `%f`、`%j` 输入现在可用于键和约束。使用这些格式的历史批次需要重新校验，尤其留意平年 366 解析为次年元旦可能带来的键冲突。未更改默认日期格式或快照布局。见[导入复验](INTEROP.md)。

## 0.44.4 升级提示

新增 [双方明细对账](EVENT-AUDIT.md) 的 MoonBit 接口和 CLI 命令。既有追踪和检查点格式沿用。DuckDB 仅用于可选的历史复核。

## 0.44.3 升级提示

外存字段追踪新增可选的 [增量检查点](LINEAGE-STATE.md)。给同一份计划指定一个全新目录即可。它与连续交付监控使用不同的状态格式，已有监控目录无需迁移。未指定目录时，外存追踪仍执行全量计算。

## 0.44.2 升级提示

原有字段追踪计划无需改动。内存模式按实际保留的列计费，保留所有行和完整 CSV 语法检查。大表可加 `--external`，全量证据用 `--events 文件名` 导出。[两种模式与事件格式](CSV-LINEAGE.md)

## 0.44.1 升级提示

从 0.44.0 升级可沿用旧的 CSV 索引。新增的[分片完整性回执](SHARD-INTEGRITY.md)独立于外键索引。新增 [字段映射](CSV-LINEAGE.md) 需要显式声明依赖。

## 0.44.0 升级提示

修复[带转义符的 CSV 尾部引号](CSV-EXCHANGE.md#输入契约)、Unicode 数值和日期识别。若旧索引的目标表有 `bareNumber: false` 的整数或数值列，请[用新文件名重建](INDEX-SNAPSHOTS.md)。即使这列不参与关联，旧版也可能错误地接受了整张表。其余索引仍可正常验证。

## 0.43.0 新增

分组窗口与大型状态头减少临时分配，持久化监控恢复时减少无关查询。原有公开接口和状态头版本保持不变。新建 SQLite 库采用 v2，已有 v1 库须显式升级才能使用新的写入保护。参阅[升级与恢复](INDEXED-MONITOR.md#防止覆盖错误的历史)及[实测](VOLUME-MEMORY.md)。

### 发包前复验

以下检查需要 MoonBit、Native C 编译环境、Python 3.9 以上和 Node.js 24。首次运行可能需要下载公开依赖，均无需登录或发布。

**已解压 Mooncakes 源码包**　执行 `python3 scripts/check_distribution.py --unpacked`。脚本在解压目录内编译并试用本地代码，包含 IANA 数据、数字约束、机场监测与快照校验。此模式不会重新打包，也不验证原始 ZIP 的清单。

**从 Git 检出的源码重新打包**　在包含 `.gitignore` 和 `.moonignore` 的干净仓库根目录执行以下命令。

```sh
python3 scripts/check_distribution.py
```

[检查脚本](../scripts/check_distribution.py)核对工具给出的清单，在独立临时目录打包，核对 ZIP 全部文件名和字节，并排查开发笔记、缓存和编译产物。解压后重新编译 Native 监控命令，复验大请求边界、时间 API、[MoonFrame 接入](../examples/iana-gate/README.md)和 IANA 数据解析。可传 `--save /path/to/new.zip` 保留通过检查的 ZIP。请勿在被上级忽略的源码目录内执行发包操作，空清单和空包都应视为失败。运行前还应确认工作区干净，防止将无关文件纳入清单。

使用 `python3 examples/iana-gate/run.py` 可独立测试固定的 Mooncakes 0.41.0。追加 `--local .` 改测当前工作区。两者共用相同输入与 SQLite 对照。前者验证已公开的依赖，后者验证本地开发版。发布后仍须从注册表安装新版本并查看 CI 结果。

## 0.42.0 源码标签新增

有连续文本和逐条结束偏移的应用可直接调用 [sort_external_block](../examples/sort-consumer/main.mbt)。所有偏移均按 UTF-16 码元计数，首条从 0 开始，结束位置不包含在本条中。越界、空记录、遗漏尾部和拆开代理对的分割都会在首次写出前返回错误。原有 ExternalRun、merge_external_runs 等入口继续可用。[外存排序实测](SPILL-MEMORY.md)

## 0.41.0 新增

[导出示例](../examples/export-consumer/main.mbt)演示如何用 `LookupAccumulator::csv_writer` 或 `sarif_writer` 接收分块结果。回调在构造时就可能收到数据，必须先暂存，所有输入和 `finish()` 成功后再交给下游。Node CLI 在 CSV 输入无效时改为只在标准错误输出诊断，依赖旧错误通道的脚本需要迁移。[退出码和内存边界](EXPORT-MEMORY.md)

## 0.40.0 新增

`Kleinrat/frictionless/src/core` 提供 [CodeAudit](../examples/code-audit/main.mbt)。依次调用 `assign` 输入两期字典，`reference` 输入引用，`finish` 返回变更、影响和行号。已有对账接口保持不变。[原生命令](NATIVE-LOOKUP.md)支持两表 JSON 对账。

## 0.39.0 新增

[逐行两表对账](RECONCILIATION.md)新增 `LookupAccumulator::new`、`feed` 和 `finish`。应用只需传入键值与物理行范围。原批量接口和 CLI 参数继续可用。[可独立运行的消费者](../examples/lookup-consumer/main.mbt)演示了复用同一个键数组和定位错误行的方式。

## 0.38.0 新增

[按索引恢复交付](INDEXED-MONITOR.md)新增 `DeliveryMonitor::stage_index`、`DeliveryProjection` 和 `DeliveryPatch`。在独立事务中按键获取本批所需记录，写回当前状态。原有日志和检查点接口保持可用。

## 0.37.0 新增

[原生监控](NATIVE-MONITOR.md)公开 `DeliveryMonitor`、`DeliveryBatch`、`DeliveryEvidence` 和 `DeliveryStore`。已有程序无需切换后端。另附[七组公开更正和一组合成时刻表的离线复验](CORRECTIONS.md)。

## 第一次检查一张表

在调用包的 `moon.pkg` 写入 `import { "Kleinrat/frictionless" }`。根包接受两个字符串，分别是 Table Schema JSON 和已经解码的 CSV 文本。可用可选参数 `resource="stock"` 指定数据源名称。[完整示例](../examples/check-csv/main.mbt) · [根包接口](../pkg.generated.mbti)

```moonbit
let schema = "{\"fields\":[{\"name\":\"sku\",\"type\":\"string\"}],\"primaryKey\":\"sku\"}"
let findings = @frictionless.check_csv(schema, "sku\n001\n1\n001\n", resource="stock")
```

这个输入有三个数据行。前两行的文本编号不同，第三行与第一行重复，返回一条诊断，`code` 为 `primary-key-duplicate`，`row` 为 3，`field` 为 `sku`。空数组表示规则和数据均通过。无效描述符优先返回规则诊断，引号不完整的 CSV 返回 `csv`。逻辑数据行从 1 开始，资料级错误可用 0。含换行的记录可能横跨多个物理行，需要文件行范围时使用流式 CLI 或 Action。

根包采用默认逗号方言，在内存中解析一张表。需要自定义方言、流式读入或跨表外键时，请使用 [高级 MoonBit API](../src/core/pkg.generated.mbti) 或对应 [命令行入口](../README.md)。格式规范的验证范围和已知差异由 [兼容性记录](COMPATIBILITY.md) 和 [符合性实测](CONFORMANCE.md) 逐项说明。

## 从 0.28.0 至 0.46.1 升级

1. 已有注册表依赖时运行 `moon add --upgrade Kleinrat/frictionless@0.46.1`，然后运行原有构建和测试。`Kleinrat/frictionless/src/core` 继续提供原调用入口。
2. 现有 CI 可以把 Action 的版本更新为 `Kleinrat/MoonFriction@v0.46.1`，继续传入 `csv`、`schema` 和可选的 `dialect`。希望固定精确源码时可以使用该标签对应的完整提交号。[Action 用例](ROW-RULES-CI.md)
3. 0.28.0 创建的索引可以用 `index verify` 检查，并在相同数据契约下继续 `validate` 和 `update`。目标规则发生变化时，按索引命令给出的提示重新建立。[索引契约与更早版本的迁移](INDEX-SNAPSHOTS.md)

1.0 同时修复了独立文件中的 CSV 方言引用。0.28.0 可用 `validate` 读取这类包，却可能在 `inspect` 或显式传入 JSON 数据的 `validate-json` 中误报；升级后这三个入口都能读取它。

## 稳定接口的兼容约定

保留已文档化的根包和高级库调用方式、Action 输入，以及已文档化的 CLI 命令、退出码和机器可读字段语义。调用方按错误码和结构化字段作判断，容许新增可选输出字段；面向读者的消息文字可以修订。修复误报或漏报时，会在更新日志中说明对验证结果的影响。需要调用方修改原有源代码或改变已有字段含义的变更，安排到下一个主版本。宿主内部脚本、编译产物符号和 SQLite 内部表结构由实现维护。

## 如何复验

- 固定编译器生成公开接口，与提交的接口清单比较。根包样例和测试分别覆盖重复主键、前导零、无效描述符和破损 CSV。
- `python3 scripts/test_embedding.py --upgrade-from 0.46.0`（也可指定 0.28.0、0.29.0、0.30.0、0.30.3 或 0.30.7）将同一组历史消费者程序分别连到已发布的旧包和当前候选版，再检查实际运行结果。需要 MoonBit 工具链和 Mooncakes 网络访问。
- 用 0.28.0 的 CLI 建立一个真实索引，1.0 直接读入。新增订单后应在 CSV 第 4 行报告缺失外键；补齐商品并更新旧索引后，三条订单应与重建索引的结果一致。[复验脚本](../scripts/test_stable_snapshot.py)
