# 2026 年 6 月的摩纳哥站积分勘误

[F1DB 问题 #136](https://github.com/f1db/f1db/issues/136) 指出，当时列第六的 Liam Lawson 应得 8 分而非 9 分，第七的 Arvid Lindblad 应得 6 分而非 8 分。`record.txt` 用本项目的文字概述积分变化，原始讨论见上述链接。[6 月 13 日的修复](https://github.com/f1db/f1db/commit/6231c114bff4119a28dd718e32a99bd67fe68702) 标题提到领奖台，实际差异在第六、七名的积分，见原文件第 84 和 98 行。

本例只回放 F1DB 的这次历史更正。[9 月的上诉裁决](https://www.formula1.com/en/latest/article/gasly-loses-monaco-podium-as-penalties-reinstated-following-mclaren-and-red-bull-appeal.2DvZIUbpmqhnBSGJuDNjlv) 又改变了名次，请以[赛事方公布的最终结果](https://www.formula1.com/en/results/2026/races/1286/monaco/race-result)为准。

## 复核方法

`before.source.yml` 和 `after.source.yml` 分别是修复提交的父版本与修复版本中的完整 `race-results.yml`。两份文件的原始下载链接和 SHA-256 均在 [case.json](case.json)。各自按原顺序选出名次 1 至 10，取车手标识、名次和积分，以 `driverId` 对齐。脚本只读取这两份已固定哈希的文件中的三个简单字段。

在本目录运行 `python3 rebuild.py` 离线校验原件、更正摘要和投影结果。加 `--online` 可与两个固定版本的原件逐字节比对，加 `--write` 可重建两张 CSV。仅依赖 Python 3 标准库。

原始数据来自 [F1DB](https://github.com/f1db/f1db/blob/6231c114bff4119a28dd718e32a99bd67fe68702/README.md#license)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 提供。本例将前十名的三个字段转为 CSV，积分原样保留。
