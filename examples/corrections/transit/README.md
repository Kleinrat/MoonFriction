# 罗斯托克车站父站编号错列

[Trainline EU 在 2024 年 1 月 4 日的更正](https://github.com/trainline-eu/stations/commit/270673ae12e783ed0f27e97f41d647845ccbe3dc)指出，Rostock-Marienehe Sporthalle 的父站编号写错了列。`record.txt` 概述本次更正，原始标题见提交链接。站点 74282 原来将 15461 填在 `sncf_tvs_id`，修复后该值位于 `parent_station_id`。另两行可沿父站关系查到 Rostock-Marienehe（15461）和 Rostock（29007）。本例核对站点归属，不涉及时刻或班次。

## 复核方法

[case.json](case.json) 提供修复前后的完整 `stations.csv` 链接和 SHA-256。两份原表各 15,771,199 字节。本目录的 `before.source.csv`、`after.source.csv` 只保留各自的第 1、13584、26858、70141 物理行，包含原始表头、分号和换行。摘录有独立的 SHA-256。脚本按原行序提取 `id`、`name`、`parent_station_id` 和 `sncf_tvs_id`，空字段保留为空，以 `id` 对齐。

在本目录运行 `python3 rebuild.py` 离线校验原始摘录、更正摘要和两份 CSV。加 `--online` 可下载并校验完整原表，逐字节比对相应行。加 `--write` 可重建两张 CSV。仅依赖 Python 3 标准库。

原始摘录与转换后的车站数据均按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。来源为 [Trainline EU Stations](https://github.com/trainline-eu/stations/blob/270673ae12e783ed0f27e97f41d647845ccbe3dc/README.md#licence)，上游列出的数据来源包括 [OpenStreetMap 贡献者](https://www.openstreetmap.org/copyright)、SNCF OpenData、GeoNames、Digitraffic.fi、OpenTransportData.swiss 和 admin.ch。

两个版本的三行摘录、四列投影和重建脚本可从[版本目录](https://github.com/Kleinrat/MoonFriction/tree/v0.45.2/examples/corrections/transit)免费取得。[原许可](https://github.com/trainline-eu/stations/blob/270673ae12e783ed0f27e97f41d647845ccbe3dc/LICENCE.txt)适用于车站数据库。发布衍生数据库时请保留来源、ODbL 链接及相同许可，提供完整的机器可读数据或可重建的变更，并在公开结果中注明来源和许可。Trainline 未在该版本单独声明 DbCL。示例只涉及车站名称、位置、标识和关联等事实。
