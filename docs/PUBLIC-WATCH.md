# 跟踪 OurAirports 机场目录

机场目录的总行数在增长，有没有旧编号悄悄消失？已有记录改了类型，还是新增了一个机场？每天读取 [OurAirports 的公开快照](https://ourairports.com/data/)，用 MoonFriction 的 `csv monitor` 检查稳定编号和分类数量，用 `csv diff` 找到具体记录，再用 Python 和 SQLite 独立核对相邻两期的全部差异。

[查看工作流运行记录](https://github.com/Kleinrat/MoonFriction/actions/workflows/public-watch.yml) · [查看固定复跑结果](benchmarks/public-watch-0.38.0.json) · [查看取数脚本](../scripts/public_watch.py)

## 怎样解读工作流状态

定时巡检使用 `--warn-on-alert`。只有三份快照读取完整、MoonFriction 成功计算且 SQLite 逐项核对通过后，数据变化才会产生 GitHub 警告并返回 0。摘要列出告警日期、缺失编号数、跨组数与数量下降组数。手动触发或本地默认运行时，已核对的数据告警仍返回 1。两种情况下，取数、哈希或比对失败都返回 2，保留 `failure.json`，不会用旧缓存冒充当天数据。

工作流仅在取数步骤向固定的 GitHub 提交列表接口发送只读 [GITHUB_TOKEN](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)。下载 CSV、重定向和 CLI 子进程不使用这个令牌。若 403 或 429 指明短暂的重试等待时间，单次最多等 60 秒，合计最多请求三次。无法及时恢复时，检查日志中的 HTTP 状态和失败阶段。

2026-12-17 在本地下载历史运行产物，按提交及 SHA-256 取回原始 CSV。[第 3 次](https://github.com/Kleinrat/MoonFriction/actions/runs/49445691475)的小型机场数量从 42,810 降到 42,775，41 个编号跨组。[第 5 次](https://github.com/Kleinrat/MoonFriction/actions/runs/49859108249)中编号 `608081` 从 12 月 16 日快照消失。两次回放均与原 `report.json` 逐字节相同，告警仍在报告中。仅凭目录变动不能推断机场实际关闭或上游有误。[第 4 次](https://github.com/Kleinrat/MoonFriction/actions/runs/49701975201)在取提交列表时遇到 HTTP 403 限流，未产生可靠的数据结论。

复跑 12 月 15 至 17 日的本地观测时，16 日缺少的 `608081` 在 17 日仍未出现。16 日到 17 日新增 30 条、移除 0 条，但与上一次正常的 15 日相比仍缺这一个编号，17 日状态为 `ongoing`。该窗口与上述两次历史窗口均已核对 `report.json`、`monitor.json` 和两份差异文件。离线测试另用受控样本检查连续缺失、补回、错误编号和中位数被篡改四种情况。

## 实际观察

2026 年 12 月 12 日 13:38 UTC 在本地执行 `--live`，取到下面三个发布日的完整 `airports.csv`。随后使用相同的输入摘要离线复跑，报告一致。表中日期为上游提交的 UTC 日期。这里只记录这一次观测，不据此推断定时任务已经连续运行，也没有上游采用本工具的证据。

| 上游日期 | 本期行数 | 新增 | 移除 | 修改 | 未变 | 监测结果 |
|---|---:|---:|---:|---:|---:|---|
| [12 月 10 日](https://github.com/davidmegginson/ourairports-data/commit/c1720553ddbf2cb743b1ddc01b5092f9a0e59a79) | 86,505 | — | — | — | — | 积累基线 |
| [12 月 11 日](https://github.com/davidmegginson/ourairports-data/commit/b025de815aa02d2f0e4de740fb469f73d130e5ce) | 86,508 | 3 | 0 | 6 | 86,499 | 积累基线 |
| [12 月 12 日](https://github.com/davidmegginson/ourairports-data/commit/921b4612fbd9266d07851c8f959ccb7da37b51b3) | 86,517 | 9 | 0 | 8 | 86,500 | 正常，1 个编号跨组 |

例如，编号 `16383`（Chael Airport）在 [11 日](https://raw.githubusercontent.com/davidmegginson/ourairports-data/b025de815aa02d2f0e4de740fb469f73d130e5ce/airports.csv)和 [12 日](https://raw.githubusercontent.com/davidmegginson/ourairports-data/921b4612fbd9266d07851c8f959ccb7da37b51b3/airports.csv)都位于第 11,149 行。`type` 从 `small_airport` 变为 `closed`，`gps_code` 和 `local_code` 中的 `AR97` 被清空，`keywords` 出现 `AR97`。

**小型机场的总数连续两天都是 42,810。** 12 日第 81,156 行新增了编号 `613521`（Kunkhodzha Airport），恰好补平 `16383` 从该组转出的差额。`report.json` 的 `same_size_changes` 列出总量不变但成员有变化的分组，以及进出该组的编号。监测给出 `group_movement`，两次相邻比较都没有编号消失，整个窗口没有触发告警。目录值的变化不能证明现场状态、实际发生日期或上游出错。

## 本地复跑

从源码根目录运行，工作流使用 Node.js 24、Python 3.12 标准库（含 SQLite）和仓库要求的 MoonBit 工具链。首次构建需要网络，已有构建产物可跳过前两行。每次运行使用新目录，避免覆盖之前的证据。

```sh
moon update
sh scripts/build.sh
python3 scripts/test_public_watch.py
python3 scripts/public_watch.py --sample --output work/regional
```

仓库附[两个地区的完整切片](../examples/public-watch/README.md)，构建后无需联网。第一对 797 条全未变，第二对新增 1 条、修改 1 条。两期的小型机场仍各有 446 条。切片内 `16383` 在第 228 行，`613521` 在新表第 798 行。测试另做一次受控删除来验证告警路径，不计入实测。

要复跑上表，首次下载约 38 MB，脚本按[固定提交和 SHA-256](../examples/public-watch/sources.json)验证原始字节，同时从全量数据重新筛选两个地区，核对切片摘要。默认缓存为 `work/public-watch-cache/`，也可指定 `--cache DIR`。

```sh
python3 scripts/public_watch.py --pinned --output work/reference
python3 scripts/public_watch.py --pinned --offline --output work/reference-offline
cmp work/reference/report.json docs/benchmarks/public-watch-0.38.0.json
```

要取得当前数据，运行以下命令。第二条从第一次的报告读取提交和摘要，重算并检查整份报告。下载工作流产物后，也可指向解压后的 `report.json`，首次缺少缓存时去掉 `--offline`。

```sh
python3 scripts/public_watch.py --live --output work/today
python3 scripts/public_watch.py --replay work/today/report.json --offline --output work/rechecked
```

## 每天怎样核查

[公开仓库的工作流](https://github.com/Kleinrat/MoonFriction/blob/main/.github/workflows/public-watch.yml)安排在每日 06:23 UTC（北京时间 14:23），也能在 Actions 手动运行。它只申请仓库内容读取权限，不保留检出凭据。令牌只用于查询提交列表，CSV 下载保持匿名。每次用运行编号和重试次数创建独立的 JSON 产物，申请保留 90 天，不写回仓库，不向数据提供方发送报告。

1. 在线模式从[上游最近十次文件提交](https://api.github.com/repos/davidmegginson/ourairports-data/commits?sha=main&path=airports.csv&per_page=10)中选最近三个不同的 UTC 发布日，每日取最后一次更新。以完整提交号下载各期文件，记录 SHA-256。取不到三天、最新提交超过 72 小时、文件超过 16 MiB 或取数失败均中止。缺失日期不补造。同一天的重复观测可能相同。每次从头计算三期，不能保证捕获所有中间修订或补齐停跑期间的历史。
2. [数据字典](https://ourairports.com/help/data-dictionary.html)说明 `id` 可以跨代码变更保持不变，故按它识别机场，按 `type` 分组。稳定编号从第二期开始比较。数量检测需要两期合格基线，按[监测规则](CSV-MONITOR.md)检查总量及各组。下降至少 10 条且超过 3 倍中位绝对偏差才触发数量告警。阈值由本项目选定，三天窗口适合快速核查，无法刻画季节规律。
3. `csv diff` 始终比较相邻两期，即使某一期未进入监测基线。独立读取器用 Python `csv` 解析原表，SQLite 按文本主键连接并完整比较所有列，核对新增、移除、修改的键、物理行范围、字段值以及未变总数。变化明细须逐条一致，旧表和新表的行数也必须分别算平。
4. 另按本巡检的固定规则独立选择最近一次正常快照。若第二天缺失编号，第三天用 SQLite 直接比较第一天和第三天，核对缺失编号、类型、原始行范围、新增数量和跨组数量。Python 从原始分类计数重算总量和各组的中位数、偏差与下降告警。即使相邻两天的差异完全正确，基线、监测计数或判定不一致仍按执行失败处理。此检查仅覆盖本巡检的三期单表策略，不能证明机场数据本身的真实性。

先看 `report.json`，再按 `diff-1.json`、`diff-2.json` 查字段和行号，按 `monitor.json` 查基线与告警。`run.json` 记录运行模式和时间，`sources.json`、`plan.json` 记录输入与策略。产物不含原始 CSV，长期保留需另存缓存和报告。SHA-256 用于复核相同字节，不能代替上游签名。

默认退出码如下。`--warn-on-alert` 仅将表中的退出码 1 转成警告和退出码 0。

| 退出码 | 含义 | 处理 |
|---|---|---|
| 0 | 对照一致，窗口内无告警 | 正常的增删改仍可在报告中查看 |
| 1 | 对照完成，至少一期告警 | 查阅监测报告和相邻差异，即使后来恢复也保留告警 |
| 2 | 未完成核验 | 查看 `failure.json` 或命令错误。输入损坏、结构变化、重复主键、CLI 异常和对照不一致都不能视为通过 |

## 许可

OurAirports 将数据置于[公共领域](https://ourairports.com/data/)，不保证准确性或适用性。仓库保留了[上游许可原文](../examples/public-watch/DATA-LICENSE)。此处用于演示数据交付核查，不用于导航。
