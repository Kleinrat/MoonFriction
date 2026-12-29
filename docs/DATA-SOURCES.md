# 示例、试验台和基准数据的来源

[MIT](../LICENSE) 适用于 MoonFriction 原创程序。下列数据沿用各自许可。复制样例、离线包或公开展示结果时，请同时保留适用的来源、许可、修改说明和必要署名。涉及第三方数据的数值仅用于复验历史输入，数据提供者未为本项目背书。依赖、移植和参考实现另见 [NOTICE](../NOTICE.md) 和[软件许可清单](SOFTWARE-NOTICES.md)。

## 更正案例和网页

[更正页](CORRECTIONS.md)使用七组历史变化和一组合成时刻表。每组目录的 `case.json` 标明适用许可、选取方法和摘要，`before.csv`、`after.csv` 是实际比较输入。`record.txt` 是更正线索或本项目摘要，来源页面见 `record_url`。网页可显示和下载投影，导出的 JSON 含对应元数据。[逐例核对结果](benchmarks/corrections-0.45.2.json)保留来源和许可。

### 英国统计与气象

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). 以下三组按该许可保留出处和指定引用，可复制、改编及再分发。英国政府标志及另有权利人的内容不在该许可范围内。各组的 `*.source.csv` 为行摘录，完整原档由使用者按需下载。

| 目录 | 原件和署名 | 处理 |
|---|---|---|
| [population](../examples/corrections/population/case.json) | Office for National Statistics (ONS), [Mid-2014 population estimates](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/datasets/populationestimatesforukenglandandwalesscotlandandnorthernireland/mid2014), MYEB1 v2、v3，© Crown copyright | 提取 Dumfries and Galloway 的 182 行，保留地区、性别、年龄和 2013 年值，去掉数字千位分隔符。 |
| [trade](../examples/corrections/trade/case.json) | ONS, [UK trade time series (MRET)](https://www.ons.gov.uk/economy/nationalaccounts/balanceofpayments/datasets/tradeingoodsmretsallbopeu2013timeseriesspreadsheet/current), v147、v148，© Crown copyright 2026 | 提取 2026 年 1 至 5 月，投影时间及 BOQM、BPBN 两列。该组和人口组的更正文字摘录沿用 OGL。 |
| [weather](../examples/corrections/weather/README.md) | Met Office, © Crown copyright，见下列 CEDA 归档 | 只取 2020 年 12 月 31 个日均值。更正说明由本项目概述，未收录发布说明 PDF。 |

- Met Office (2025). Daily Mean, Minimum and Maximum Central England Temperature (HadCET) series v2.0.1.0. NERC EDS Centre for Environmental Data Analysis, 05 June 2025. [doi:10.5285/4b541f71524244c5a19f7d8321b5563d](https://catalogue.ceda.ac.uk/uuid/4b541f71524244c5a19f7d8321b5563d/).
- Met Office (2025). Daily Mean, Minimum and Maximum Central England Temperature (HadCET) series v2.1.0.0. NERC EDS Centre for Environmental Data Analysis, 05 June 2025. [doi:10.5285/fe998c05ca854715b48bac53dc0e9998](https://catalogue.ceda.ac.uk/uuid/fe998c05ca854715b48bac53dc0e9998/).

### 法国市镇、车站和时刻表

- [geography](../examples/corrections/geography/case.json) 来自 [data.gouv.fr / DGCL 的 découpage administratif français](https://github.com/datagouv/decoupage-administratif/blob/98976e5f29e66b8449cf64eaf3e2be0b8d9e7d85/README.md#licence)。`sources/epcicom.xlsx` 两版文件的更新日分别为 [2025-03-04](https://github.com/datagouv/decoupage-administratif/commit/db0e5280feb8df10b5b84c7b5414e507a901bc15)和 [2026-11-23](https://github.com/datagouv/decoupage-administratif/commit/9d0cf07628ebba703ee49e72325fb3cb55bd5e0b)（UTC）。`*.source.csv` 保留 45 项变化与一项对照的行号及原值，再投影为 3 列。数据按 [Licence Ouverte](https://github.com/etalab/licence-ouverte/blob/master/LO.md) 提供，允许摘录、转换、分发，须注明来源及最后更新日期。上游程序的许可另计。
- [transit](../examples/corrections/transit/README.md) 含 [Trainline EU Stations](https://github.com/trainline-eu/stations/blob/270673ae12e783ed0f27e97f41d647845ccbe3dc/README.md#licence) 的三站摘录和四列投影，遵循 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。上游另列 SNCF OpenData、GeoNames、Digitraffic.fi、OpenTransportData.swiss 和 admin.ch。无法逐行判定其原始供稿方，保留完整来源名单。Trainline 对该版数据库声明 ODbL，没有另行声明 DbCL。仅涉及车站事实和标识。更正摘要由项目撰写。[免费取得机器可读摘录、投影及重建程序](https://github.com/Kleinrat/MoonFriction/tree/v0.45.2/examples/corrections/transit)。
- [timetable](../examples/corrections/timetable/README.md) 为项目生成的 SIM-RIVER 六站变三站样例，按 MIT 发布。[SEPTA 公告](https://github.com/septadev/GTFS/releases/tag/v202601140)仅作背景。未确认旧版附件的改编、转发权限，本版不附该机构行程数据或公告原文。下述 MBTA 另有授权。

### 足球与赛车

- [austria](../examples/corrections/austria/README.md) 由 Mart Jürisoo 的 [2022-04-13 版本](https://github.com/martj42/international_results/tree/49629246cff18c9cf3e47b16694d90666c0347fc)独立重建。分发 211 行 `licensed-2022.csv`，附[该版本的 Unlicense](../examples/corrections/austria/DATA-LICENSE)。另补两场事实，分别核对 [1912 年奥运会](https://www.olympedia.org/results/33553)和 [1937 年中止的比赛](https://www.rsssf.org/tablesd/drgero4.html)，保留历史测试值。按 11 个补录键重建 202 和 213 行。两份投影可与 2021 年两版原表独立逐字节核对。
- [整表复验](../examples/austria-correction/README.md)涉及 [2021 年更正](https://github.com/martj42/international_results/commit/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65)前后两份完整赛果。当时提交未附许可，完整文件只从上游按需读取。本版不再提供其压缩副本。上游 [2023 年改用 CC0](https://github.com/martj42/international_results/commit/8b187434c2c147893729ceaff2cc1d7c5c18aa12)，不推断对旧文件追溯授权。
- [pair-audit](../examples/pair-audit/README.md) 的 `prior.csv`、`fixed.csv`、`goals.csv` 是 Mart Jürisoo 的 [international_results](https://github.com/martj42/international_results/blob/e2d26545024fa84c45b5d74d878f0a2632307428/LICENSE) 单场赛果和进球明细，按 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) 公开。保留原值，统一 LF。[更正和摘要](../examples/pair-audit/change.json)、[月度快照清单](../examples/pair-audit/cuts.json)涵盖 2024 年以后的对照。比赛报道仅作事实核对。
- [sports](../examples/corrections/sports/README.md) 的两份 `*.source.yml` 为 [F1DB](https://github.com/f1db/f1db/blob/6231c114bff4119a28dd718e32a99bd67fe68702/README.md#license) 2026 年 6 月摩纳哥站历史原件，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 复制，取前十名三个字段转成 CSV。另一个 [Grand Prix 示例](../examples/pair-audit/grand-prix/README.md)从[锁定版本](https://github.com/f1db/f1db/blob/969b1fd603d5c4788cebb36c103ef5a85dd757a7/LICENSE)的 2025 和 2026 年主赛 YAML 提取前十名，添加赛季、站次写入 `races.csv`。请保留 F1DB 署名、源链接、许可和修改说明。`schedule.csv` 为项目按 FIA 规则列出的十个名次及对应积分。仅链接规则与申诉资料，未收录媒体手册、赛事图片或报道原文。

## 地理、交通和航班

- [IANA tzdata2025b](https://data.iana.org/time-zones/releases/tzdata2025b.tar.gz) 的 [zone1970.tab](https://github.com/eggert/tz/blob/2025b/zone1970.tab)、[iso3166.tab](https://github.com/eggert/tz/blob/2025b/iso3166.tab) 和 [leapseconds](https://data.iana.org/time-zones/tzdb/leapseconds) 文件头标明公有领域。[iana-tzdb](../examples/iana-tzdb/README.md)生成 312 条时区、249 个国家或地区、423 条关联。试验台、IANA 接入和 MoonFrame 示例复用这些投影。日期校验只用历史闰秒日期。
- [OurAirports](https://ourairports.com/data/) 将机场和跑道数据置于公有领域，不保证精度。[public-watch](../examples/public-watch/README.md) 提供三天的地区切片与[上游许可](../examples/public-watch/DATA-LICENSE)。[holdout](../examples/holdout/sources.json)固定 14 版文件摘要，`pairs.json.gz` 保存变化，`hohhot/` 与 `delivery/` 为机场、跑道摘录。监控和按大小生成的清单属于实验。CSV 中的网页地址仅为字段值，未收录链接目标内容。
- [OpenFlights](https://openflights.org/data.php) 机场与航线数据库 © OpenFlights contributors，航线来源 Airline Route Mapper，机场来源含 OurAirports、DAFIF。[三张衍生表](../examples/openflights/README.md)保留两版机场和 719 个端点，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 公开，单项内容按 [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) 提供。未收录航空公司或飞机目录。[数据声明](../examples/openflights/DATA-LICENSE)及[免费取得机器可读表和重建程序](https://github.com/Kleinrat/MoonFriction/tree/v0.45.2/examples/openflights)。
- MassDOT（Massachusetts Department of Transportation）是 MBTA 历史 GTFS 数据的提供方。[MassDOT 开发者协议](https://github.com/mbta/gtfs-documentation/blob/master/developers-license-agreement.pdf)第 2、3、4、6 节规定使用即接受条款，授予有限、可撤销的使用、复制及分发权，须明确注明 MassDOT，禁止冒充、误述、使用标志及作出相关保证。[五期清单](benchmarks/transit-replay-manifest.json)保留上游下载地址和摘要。仅提供实验结果、计数和少量诊断键，不随包分发 GTFS 整档。[三期小样](../examples/transit-replay/)为自制虚构记录。项目未获 MassDOT 背书，不对数据作担保。
- 纽约航班来自美国交通统计局，经 [nycflights13](https://nycflights13.tidyverse.org/reference/flights.html) 和 Michael Chow 发布的 [Python 数据包 0.0.3](https://pypi.org/project/nycflights13/0.0.3/)整理，后者声明 CC0。仅保存[规则和档案指纹](benchmarks/archive-watch-rule.json)、[统计结果](benchmarks/archive-watch.json)及少量例子。按需从 PyPI 下载，未附原档。

**ODbL 再分发。** 对上面的 Trainline 与 OpenFlights，保留相应来源、权利通知与许可链接。公开衍生数据库按相同许可提供，公开结果注明所用数据库和 ODbL。向接收者免费提供机器可读衍生数据库或足以重建的修改，不附加使用限制。两组数据独立存放，适用 [ODbL 第 4 节](https://opendatacommons.org/licenses/odbl/1-0/)。OpenFlights 的 DbCL 仅适用于其声明的内容。

## Iris 观测与勘误

Fisher, R. (1936). [Iris](https://doi.org/10.24432/C56C76) [Dataset]. UCI Machine Learning Repository. [数据页与许可](https://archive.ics.uci.edu/dataset/53/iris)为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。[iris-correction](../examples/iris-correction/README.md) 附完整 `iris.zip` 和两份以 Git 提交号命名的 scikit-learn CSV，保留 © 2007–2018 The scikit-learn developers 的 [BSD 三条款声明及免责条款](../examples/iris-correction/COPYING)。比较输入展开类别名并添加顺序号。请保留原作者、源链接、许可、修改说明和 BSD 声明，不以项目或贡献者名义背书。只核对文档中的得分前缀，未打包历史版 scikit-learn。

## 其他文件及复核方法

- [frictionless-import](../examples/frictionless-import/datapackage.json) 的一条演示记录把 Frictionless 5.21.0 的 [datetime 第 15 行](https://github.com/frictionlessdata/frictionless-py/blob/c08fa29cb0708427ae65bb689ded8e2691078a82/frictionless/fields/__spec__/test_datetime.py#L15)和 [geojson 第 33 行](https://github.com/frictionlessdata/frictionless-py/blob/c08fa29cb0708427ae65bb689ded8e2691078a82/frictionless/fields/__spec__/test_geojson.py#L33)两个测试输入组合成 CSV。字段名、打包方式及描述符由本项目编写。© 2020 Open Knowledge Foundation，随附 [MIT 许可](../third_party/frictionless-LICENSE)。[复验说明](UPSTREAM-V1.md)
- [row-rules/cycles.csv](../examples/row-rules/NOTICE.md) 为 [MoonRainflow 的七行输出](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/examples/mathworks-nine.cycles.csv)，原件和随附 [Apache-2.0](../examples/row-rules/MoonRainflow-LICENSE.txt) 均保留。网页额外嵌入故意改动第 4 行终点索引的错误副本。保留许可与通知并标明改动。未收录 MathWorks 的实现、文档或图像。
- CI 按锁定提交下载 Chinook SQLite 样例库到临时目录，仅用于 CSV 往返和导入检查。[该版本的 MIT 许可](https://github.com/lerocha/chinook-database/blob/4a944a942426e1f3263fe539155fb7ef92b04b4a/LICENSE.md)标明 © 2008–2024 Luis Rocha，再分发副本或实质部分须保留版权和许可。仓库未附该库，报告保存指纹、计数和个别差异示例。该许可不构成任何外部媒体内容的授权。
- [公共基准](../examples/public-benchmark/README.md)内的项目生成面板、合成变异及标签按 CC0 1.0 公开。其余借用、库存、门店、订单、设备、传感器和格式校验小样由项目构造。试验台内置 IANA、MoonRainflow 及项目样例，无需上传用户 CSV。`tests/browser` 为浏览器测试和依赖锁文件。工具及捆绑库的许可另见 [NOTICE](../NOTICE.md)。
- `docs/benchmarks` 的 JSON 和 JSONL 为本项目运行记录、清单或规则。含摘录、事实键或衍生结果时，`corrections-*` 对应上方逐例来源，`event-*` 对应足球案例，`grand-prix` 对应 F1DB，`mbta-*`、`diagnosis-mbta-*`、`monitor-transit-*`、`transit-replay-*` 及外存压力测试中的 MBTA 项对应 MassDOT，`openflights-*` 对应 OpenFlights，机场交付、留出、血缘、地区监测和 `consumer-airports-*`对应 OurAirports，`archive-watch*` 对应纽约航班，`public-*` 为多组来源。历史指标的版本号保留原义。
- 在仓库根目录运行 `python3 examples/corrections/austria/rebuild.py --online` 可独立比较三份原表。其他历史更正可在各自目录运行 `python3 rebuild.py` 核对本地投影，添加 `--online` 逐项比对上游。构建后运行 `python3 scripts/replay_corrections.py` 进行 SQLite 交叉检查。另见 [Iris 复验](../examples/iris-correction/README.md)、[OpenFlights 复验](../examples/openflights/README.md)和 [IANA 重建](../examples/iana-tzdb/README.md)。
