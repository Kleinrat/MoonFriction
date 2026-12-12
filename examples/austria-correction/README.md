# 上游一次补回的 11 场比赛

打开网页，点击「运行复验」。MoonFriction 和 SQLite 会分别从两份完整的历史 CSV 计算结果，无需安装或登录。可以展开重复键说明、查看更正版的原始行号，并下载本次运行的 JSON。[一键复验](https://kleinrat.github.io/MoonFriction/austria/) · [最近一次部署时留存的浏览器结果](https://kleinrat.github.io/MoonFriction/austria/verified.json)

2021 年 2 月 7 日，国际男子足球赛果数据集的维护者提交了 “Added missing results for Austria”。该提交仅修改 `results.csv`，新增 11 行、删除 0 行。比赛日期横跨 1903–1948 年，其中 5 场在 1912 年的斯德哥尔摩举行。这里按当时的档案原样复验；项目未参与上游当年的发现与修订。[上游更正及逐行差异](https://github.com/martj42/international_results/commit/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65)

| 输入 | 原始行数（不含表头） | 原始 CSV 的 SHA-256 |
|---|---:|---|
| [父提交](https://raw.githubusercontent.com/martj42/international_results/3b7588c3890b28942c9bb96a422024d0ff0cf14d/results.csv) | 41,865 | `6606b64c578f28ef9021e015f22f95d208ca6bd1ed8188e67800a66f779d379e` |
| [更正提交](https://raw.githubusercontent.com/martj42/international_results/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65/results.csv) | 41,876 | `55bd5baad48e5a96e873f82ce1a89f791bc4687d6dab2991ef2b9c3bd3851a75` |

本目录的两个 gzip 文件保留了完整原始字节，运行时先解压并检查上述哈希。数据来自 Mart Jürisoo 维护的 international_results，附上游 CC0 1.0 许可。[数据源](https://github.com/martj42/international_results) · [数据许可证](DATA-LICENSE)

## 两种比较方向

按真实时间顺序，维也纳增加 3 场，伦敦增加 1 场，布达佩斯增加 2 场，斯德哥尔摩增加 5 场。以场地所在国家和城市一起分组，2,151 个地点中其余 2,147 组计数相同。增长不会触发减少提醒。

在知道更正结果后，以更正版为完整基准来检查旧文件，4 个地点触发提醒。再以同一基准检查更正版，提醒归零。当年只持有旧文件时，这个比较无法凭空得知缺了哪几场。

## 怎么交叉核对

- MoonFriction 的分组计数接口核对两版行数，逐行比较接口再按日期、主队和客队定位增补记录。
- 独立的 Papa Parse 从原文解析 CSV。SQLite 将所有字段按文本入库，按国家和城市分组计数，再按九列完整内容统计每种记录在两版中的出现次数。程序比较两套结果，逐条核对新增记录的全部字段，同时检查是否有删除或替换。
- 全表中另有两组重复的日期和主客队组合，MoonFriction 将它们列为键冲突。SQLite 的整行次数对照确认这两组内容在两版之间没有变化；11 场补回的比赛均有唯一对应行。[可读的 SQL 和比较代码](replay.mjs)

新诊断接口会以更正版为基准，按日期与主客队追踪比赛编号。SQLite 独立查询只在更正版出现的比赛，核对原始行号、主客队、地点及各地点缺少的场数。程序先确认这两份固定快照每条记录只占一行。下载的 JSON 中可查看 `diagnosisAgainstCorrected`，其中 `old_lines` 指作为基准输入的更正版行号。

## 本地重跑

在仓库根目录准备 MoonBit、Node.js 22+、npm、Python 3 和 Chrome，执行：

```sh
moon update
moon build --target js --release src/api
npm ci --prefix tests/browser --ignore-scripts --no-audit --no-fund
python3 scripts/build_austria_replay.py
node tests/browser/austria.mjs
```

最后一条命令用浏览器点击运行，保存真实输出到 `work/trial/austria/verified.json`，再交换输入文件验证 SHA-256 不匹配时会报错。也可以运行 `python3 -m http.server --directory work/trial 8000`，在浏览器打开 `http://localhost:8000/austria/`。生成页面和数据在同一站点提供，复验时无需访问上游。
