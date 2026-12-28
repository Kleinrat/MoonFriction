# 英格兰中部日均气温更正

英国气象局在 [HadCET v2.1.0.0 发布说明](https://www.metoffice.gov.uk/hadobs/hadcet/releases/HadCET_v2_1_0_0_release_notes.pdf)第 1–3 页说明，计算区域气温时使用的部分站点均温曾被截断到一位小数。`record.txt` 概述第 1 页载明的变更，原始说明见上述链接。[版本历史](https://www.metoffice.gov.uk/hadobs/hadcet/releases/cet_releases.html)列出相邻两版 v2.0.1.0 和 v2.1.0.0。这里复查发布方已更正的数据。

取站点均温直接更正期（1853–2020）的最后一个完整月份，避开年度新增数据。HadCET 是由多站观测计算并调整的区域序列。两版 BADC-CSV 的物理第 24 行为表头，第 90940–90970 行为 2020 年 12 月的全部 31 天。`*.source.csv` 原样保留这 32 行。日期 `date` 作键，`value` 为摄氏度，输出与摘录字节相同。逐日比较有 18 天上调 0.1°C，13 天不变。

**核查范围**　发布说明第 2 页报告截至 2023 年底有 50,246 个日均值变化。按日期对齐两份 CEDA 归档文件，逐字比较 92,041 个共同日期的 `value`，可见 14,204 处差异。两种计数的差异原因尚未核实。本例只核验上述 31 天，不据此推算完整序列的改动总数。

在本目录运行 `python3 rebuild.py` 可离线校验摘录和两张输出表。加 `--write` 可从摘录重建输出，加 `--online` 可下载完整版本并按 `case.json` 校验 SHA-256 和原始行。

## 数据引用与许可

Met Office, © Crown copyright. 两条 CEDA 记录均列明 [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)。2025 年的归档日期与 Met Office 的版本发布日期不同。

- Met Office (2025): Daily Mean, Minimum and Maximum Central England Temperature (HadCET) series v2.0.1.0. NERC EDS Centre for Environmental Data Analysis, 05 June 2025. [doi:10.5285/4b541f71524244c5a19f7d8321b5563d](https://doi.org/10.5285/4b541f71524244c5a19f7d8321b5563d).
- Met Office (2025): Daily Mean, Minimum and Maximum Central England Temperature (HadCET) series v2.1.0.0. NERC EDS Centre for Environmental Data Analysis, 05 June 2025. [doi:10.5285/fe998c05ca854715b48bac53dc0e9998](https://doi.org/10.5285/fe998c05ca854715b48bac53dc0e9998).
