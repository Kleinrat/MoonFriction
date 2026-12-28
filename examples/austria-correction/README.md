# 上游一次补回的 11 场比赛

打开网页，点击「运行复验」。浏览器会从 GitHub 下载下表所列两份原始 CSV（共约 6.25 MB），在本机校验 SHA-256，再由 MoonFriction 和 SQLite 分别计算。可以展开重复键说明、查看更正版的原始行号，并下载本次运行的 JSON。[一键复验](https://kleinrat.github.io/MoonFriction/austria/) · [最近一次部署时留存的浏览器结果](https://kleinrat.github.io/MoonFriction/austria/verified.json)

2021 年 2 月 7 日，国际男子足球赛果数据集的维护者提交了 “Added missing results for Austria”。该提交仅修改 `results.csv`，新增 11 行、删除 0 行。比赛日期横跨 1903–1948 年，其中 5 场在 1912 年的斯德哥尔摩举行。这里按当时的档案原样复验；项目未参与上游当年的发现与修订。[上游更正及逐行差异](https://github.com/martj42/international_results/commit/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65)

| 输入 | 原始行数（不含表头） | 原始 CSV 的 SHA-256 |
|---|---:|---|
| [父提交](https://raw.githubusercontent.com/martj42/international_results/3b7588c3890b28942c9bb96a422024d0ff0cf14d/results.csv) | 41,865 | `6606b64c578f28ef9021e015f22f95d208ca6bd1ed8188e67800a66f779d379e` |
| [更正提交](https://raw.githubusercontent.com/martj42/international_results/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65/results.csv) | 41,876 | `55bd5baad48e5a96e873f82ce1a89f791bc4687d6dab2991ef2b9c3bd3851a75` |

原始赛果由 Mart Jürisoo 维护的 [international_results](https://github.com/martj42/international_results) 提供。两次 2021 年提交均早于上游[加入 Unlicense](https://github.com/martj42/international_results/commit/49629246cff18c9cf3e47b16694d90666c0347fc)和[改用 CC0 1.0](https://github.com/martj42/international_results/commit/8b187434c2c147893729ceaff2cc1d7c5c18aa12)的时间。我们未确认后续许可适用于这两个旧版本，本版源码、网页与发行附件均不附两份原表或其压缩副本。[许可沿革与后续版本条款](DATA-LICENSE)

## 无法访问原表时

首次使用需要从上表两个固定链接获取原表，或准备已获准使用的相同文件。保存为同一目录下的 `before.csv` 和 `after.csv`，保留原始字节和换行。请将缓存放在发布目录之外。打开页面的「用已保存的两份 CSV 复验」，分别选择两份文件后再运行。文件只在浏览器内读取。已缓存的原表可以离线配合本地构建的网页，使用在线页面仍需先加载程序。

未准备文件且无法联网时，可以查看已发布的 [上次复验结果](https://kleinrat.github.io/MoonFriction/austria/verified.json)。该文件仅记录上次运行，首次全表复验需要两份真实输入。

## 两种比较方向

按真实时间顺序，维也纳增加 3 场，伦敦增加 1 场，布达佩斯增加 2 场，斯德哥尔摩增加 5 场。以场地所在国家和城市一起分组，2,151 个地点中其余 2,147 组计数相同。增长不会触发减少提醒。

在知道更正结果后，以更正版为完整基准来检查旧文件，4 个地点触发提醒。再以同一基准检查更正版，提醒归零。当年只持有旧文件时，这个比较无法凭空得知缺了哪几场。

## 怎么交叉核对

- MoonFriction 的分组计数接口核对两版行数，逐行比较接口再按日期、主队和客队定位增补记录。
- 独立的 Papa Parse 从原文解析 CSV。SQLite 将所有字段按文本入库，按国家和城市分组计数，再按九列完整内容统计每种记录在两版中的出现次数。程序比较两套结果，逐条核对新增记录的全部字段，同时检查是否有删除或替换。
- 全表中另有两组重复的日期和主客队组合，MoonFriction 将它们列为键冲突。SQLite 的整行次数对照确认这两组内容在两版之间没有变化；11 场补回的比赛均有唯一对应行。[可读的 SQL 和比较代码](replay.mjs)

新诊断接口会以更正版为基准，按日期与主客队追踪比赛编号。SQLite 独立查询只在更正版出现的比赛，核对原始行号、主客队、地点及各地点缺少的场数。程序先确认这两份固定快照每条记录只占一行。下载的 JSON 中可查看 `diagnosisAgainstCorrected`，其中 `old_lines` 指作为基准输入的更正版行号。

## 本地重跑

在仓库根目录准备 MoonBit、Node.js 24+、npm、Python 3.9+ 和 Chrome。

```sh
moon update
moon build --target js --release src/api
npm ci --prefix tests/browser --ignore-scripts --no-audit --no-fund
python3 scripts/build_austria_replay.py
node tests/browser/austria.mjs
```

最后一条命令让浏览器从上游读取两份原始 CSV，保存复验输出到 `work/trial/austria/verified.json`，并检查断网、只提供一份文件和指纹不符时的提示。要手动操作页面，可运行 `python3 -m http.server --bind 127.0.0.1 --directory work/trial 8000`，打开 `http://127.0.0.1:8000/austria/`。

已有上述缓存的用户可直接运行最后一行。需要由脚本准备缓存时，按以下步骤在仓库根目录操作。需 Python 3.9+、Node.js 24+、已安装的浏览器依赖及已构建的页面。

```sh
sh scripts/build.sh
python3 scripts/benchmark_public.py --download --cache work/austria-cache --report work/public-benchmark.json
node tests/browser/austria.mjs --cache work/austria-cache
```

追加 `--cache DIR` 的浏览器测试从缓存响应固定地址的请求，再断开上游访问并通过文件选择框读取缓存，验证两条路径及前后两份文件误选的情况。缓存中的文件与 [公开基准](../../docs/PUBLIC-BENCHMARK.md) 共用。
