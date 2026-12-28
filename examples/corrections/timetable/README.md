# 合成时刻表中，三站为什么消失了？

虚构班次 `SIM-RIVER` 从 `SIM-D` 始发后，时刻表从六行变成三行。按 `trip_id` 和 `stop_sequence` 对齐，应当只看到序号 10、20、30 被删除。保留的三站仍使用 40、50、60。将它们重新编号会把保留的站点误报为替换。是否应当删站需要另外查阅调度安排。

## 复核方法

[rebuild.py](rebuild.py) 从 15:02 起按八分钟间隔生成六个虚构停站，再按新始发序号筛选。运行 `python3 rebuild.py` 可检查 [record.txt](record.txt) 的 SHA-256 和两张 CSV。加 `--write` 可重新生成文件。`--online` 兼容整组复验命令，本例始终离线执行。只需 Python 3 标准库。

[case.json](case.json) 将本例标为 `synthetic`。项目自制的样本与脚本按 MIT 许可提供。记录的班次、站点、时刻和数量均为虚构，不能用于出行。

## 历史背景

SEPTA 在 [v202601140 公告的 Regional Rail 部分](https://github.com/septadev/GTFS/releases/tag/v202601140)记录过 817 次列车的始发站更正。该链接只用来查证事件。此处的模拟结果无法证明历史数据具体删改了哪些行。

[SEPTA 门户许可](https://wwww.septa.org/license-agreement/)列出有限、可撤销的授权及商标、版权材料的使用限制。未确认历史附件可按项目许可改编和再分发。本例不下载或附带该机构的行程数据、公告原文或摘录。
