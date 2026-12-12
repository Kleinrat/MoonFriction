# 英国原油出口统计更正

英国国家统计局在 [MRET 版本记录](https://www.ons.gov.uk/economy/nationalaccounts/balanceofpayments/datasets/tradeingoodsmretsallbopeu2013timeseriesspreadsheet/current)中，将 2026 年 7 月 16 日 12:51 替换的 v147 标为 Correction。展开该条可见两个受影响的序列代码。`record.txt` 摘录自该条，方括号表示省略。选择 [v147](https://www.ons.gov.uk/file?uri=/economy/nationalaccounts/balanceofpayments/datasets/tradeingoodsmretsallbopeu2013timeseriesspreadsheet/current/previous/v147/mret.csv) 和更正后的 [v148](https://www.ons.gov.uk/file?uri=/economy/nationalaccounts/balanceofpayments/datasets/tradeingoodsmretsallbopeu2013timeseriesspreadsheet/current/previous/v148/mret.csv)，避开随后 8 月 13 日的例行更新。

`*.source.csv` 逐字节保留两版文件的第 2、1170–1174 行。第 2 行列出序列代码，随后是当时已公布的 2026 年全部五个月份。按原始列号从 1 起计，提取第 1、33、72 列，改首列表头为 `period`。BOQM 对应出口吨数，BPBN 对应每吨平均价值，保留原始数值及量级。全表逐格核对发现只有 5 月这一行的两项变化，分别为 21552.37 → 2.15 和 0 → 877。这里复查发布方已更正的记录。

在本目录运行 `python3 rebuild.py` 可离线校验摘录和两张输出表。加 `--write` 可从摘录重建输出，加 `--online` 可下载完整版本并按 `case.json` 校验 SHA-256 和原始行。

Source: Office for National Statistics, UK trade time series (MRET), July 2026, v147 and v148. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). © Crown copyright 2026.
