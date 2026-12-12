# SEPTA 817 次列车为什么少了五站

[SEPTA 的 v202601140 公告](https://github.com/septadev/GTFS/releases/tag/v202601140)明确说明，817 次列车应于 09:40 从 Wayne Junction 始发。`record.txt` 只摘录这句更正说明。

[上一版 v202512146](https://github.com/septadev/GTFS/releases/tag/v202512146) 从 Fox Chase（90815，09:25）列出九站，Wayne Junction（90009，09:40）排第六。更正后，原序号 1 至 5 的五条记录消失，6 至 9 的站号和发车时间保持不变。若将新表重新从 1 编号，会把保留的停站误判为替换。原始键能准确显示删去哪些记录，判定这五次删除有依据还需查看公告。

## 数据与复核

[case.json](case.json) 记录两个发布附件的固定链接、完整 ZIP 的 SHA-256 和本地摘录的 SHA-256。各版均选取 `gtfs_public.zip` 中 `google_rail.zip` 的 `stop_times.txt`，精确匹配 `trip_id=FOX817_20260105_SID185785`，按原顺序保留停站序号、站号和发车时间。以最小的停站序号确定始发站，按站号关联同版 `stops.txt` 核对站名。

- `before.facts.json` 记录旧版第 31736 至 31744 行的行程事实。
- `after.facts.json` 记录新版第 12061 至 12064 行的行程事实。
- 行号包括表头，从 1 开始计算。两表按 `trip_id` 和 `stop_sequence` 共同对齐，保留原文值。

在本目录运行 `python3 rebuild.py` 可离线校验公告摘录和两份行程摘录，再重建并逐字节核对两张 CSV。加 `--write` 可重新写入 CSV，加 `--online` 可额外从两份压缩包（合计约 53 MB）核验完整哈希、提取行号、时刻和始发站。仅需 Python 3 标准库。

原始数据归 Southeastern Pennsylvania Transportation Authority（SEPTA）所有，适用 [SEPTA License Agreement](https://wwww.septa.org/license-agreement/)，使用及再分发须遵守其条款，包括商标与版权材料的使用限制。本例仅列出核验历史更正所需的行程事实，不附完整数据包，不用于当前出行规划。
