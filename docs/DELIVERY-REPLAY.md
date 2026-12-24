# 两份都是 3,975,604 字节的跑道表，怎么知道交付漏了什么？

[11 月 17 日](https://github.com/davidmegginson/ourairports-data/blob/845fd124acca9a13d076f3ab957d3eecf46721fc/runways.csv)和[11 月 18 日](https://github.com/davidmegginson/ourairports-data/blob/13c732d99cd8a0147f3a42533bff671bcb8000cf/runways.csv)的跑道表都有 48,433 条记录，文件大小也相同。两次交付中的机场表大小有变化。如果只按字节数填更新清单，接收方就会漏检跑道表里的 **7 条修改、21 个字段**。

这是从公开历史快照中筛出的反例。文件是 [OurAirports 公共领域数据](https://ourairports.com/data/)，交付清单和漏报情境由本项目模拟。没有证据表明上游出现了交付事故或采用了 MoonFriction。这些值用于数据核对，不能用作航空操作依据。

## 一条命令复验漏报

从离线复验包解压后的根目录执行下面的命令。需要 Python 3 和 Node.js 24。使用源码时先执行 `sh scripts/build.sh`。

```sh
python3 scripts/replay_airport_delivery.py
```

脚本只在临时目录中写入清单。它读取[保留表头的两期节选](../examples/holdout/delivery/)，机场表分别为 3,552、3,616 字节，跑道表都是 876 字节。节选收录两期中所有发生变化的记录。可按下面的顺序阅读输出。

| 步骤 | 应看到的结果 | 能确定什么 |
| --- | --- | --- |
| 依据文件大小报送 | `checks[0].reported` 仅有 `airports` | 已核对这一个文件。脚本要求工具明确返回 `selected` |
| 复核整个目录 | `checks[0].full_ok` 为 `false`，`runways.csv` 的原因为 `checksum` | 交付文件的内容与清单不符。底层命令应返回 1 |
| 补报跑道表并全量复查 | `checks[1].full_ok` 为 `true`，无剩余差异 | 两个文件均与更新后的清单一致 |
| 按 `id` 比较跑道表 | `modified` 为 7，`cells` 为 21 | 同一编号的记录发生了哪些具体变化 |

这些字段位于 `windows[0]`。脚本只有在上述过程和独立验证都符合预期时才返回 0。交付校验验证文件内容和范围，无法判断业务值是否准确。生产环境应独立保管可信回执，并在变更清单无完整性保证时做[全量复核](SHARD-INTEGRITY.md)。

## 沿着一行查到原文件

如果只想看改动，解压原生程序后直接运行下列命令。Windows 请将程序名换成 `.\moonfriction.exe`。

```sh
./moonfriction csv diff examples/holdout/delivery/before-runways.csv examples/holdout/delivery/after-runways.csv --key id
```

查找 `id=308751`。在两份节选中它都位于第 2 行。通过[物理行号映射](../examples/holdout/delivery/extracts.json)可查到原表第 32,530 行。字段 `le_heading_degT` 从 `57` 改为 `43`，起点经纬度也有变化。报告的 `old_lines` 和 `new_lines` 指输入文件中的物理行，完整回放还会给出 `source_old_lines` 和 `source_new_lines`。

## 用 14 期完整原表重放

[来源清单](../examples/holdout/sources.json)列出了从 2026 年 11 月 17 日至 30 日的 14 个 Git 提交和 28 个文件摘要。首次下载约 224 MiB，后续去掉 `--download` 只读缓存。将 `--native` 指向对应平台的独立程序即可使用同一套数据验证另一种实现。

```sh
python3 scripts/replay_airport_delivery.py --cache work/airport-cache --download > full.json
python3 scripts/replay_airport_delivery.py --cache work/airport-cache --native ./moonfriction > native.json
python3 -c "import json; a=json.load(open('full.json')); b=json.load(open('native.json')); c=json.load(open('docs/benchmarks/airport-delivery-2026-11.json')); assert a==b==c"
```

完整模式先逐个校验上游文件摘要，然后从第一对原始文件独立提取所有改变的行，检查节选的字节和原始行号。每对相邻快照各自重建初始状态，避免前一天遗漏的改动污染下一次比较。节选与整表的内容不同，因此它们的回执也不同。

[保存的完整结果](benchmarks/airport-delivery-2026-11.json)包含 13 个时间窗口。26 次文件比较中，有 25 次内容变化，其中 1 次仅看大小会漏报。11 月 20 日至 21 日的跑道表内容确实未变，完整验证也没有将其报为遗漏。这些计数描述同一段历史，不能用于推算其他数据源的漏报概率。

Python 根据文件摘要独立计算两个叶子、根和修订回执。每轮全量校验都检查实际读取文件数、字节、错误文件名和退出码。跑道表同时交给 Python CSV 读取器与 SQLite，按文本主键连接，逐条比较增删、字段值和物理行号。机场表用于交付完整性复核，逐字段复核只针对跑道表。

## 用 MoonBit 库核对同一份节选

在源码根目录执行 `moon run examples/delivery-consumer --target js`。示例需要 Node.js 24，使用主机提供的 SHA-256。它传入两份节选的实际内容摘要，用独立保存的上一期回执更新树，再通过 `index_of` 和 `entry_at` 取出跑道表，验证单文件证明。

预期输出的前三行是 `revised files: 2`、`verified: true` 和 `old receipt accepted: false`。第四行是新回执。该示例一次报齐两项变更，修订号从 1 变为 2。上面的漏报复验先报一项再补另一项，最终修订号为 3。即使文件最后完全相同，修订号不同也会产生不同的回执。测试脚本使用 Python 从文件字节单独计算两次交接的预期值。

[查看独立调用示例](https://github.com/Kleinrat/MoonFriction/tree/v0.44.7/examples/delivery-consumer)
