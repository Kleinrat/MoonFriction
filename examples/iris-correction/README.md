# 150 条样本都在，为什么聚类得分变了？

2018 年 5 月 22 日，scikit-learn 合并了 [Iris 更正 #11082](https://github.com/scikit-learn/scikit-learn/pull/11082)。[同一提交](https://github.com/scikit-learn/scikit-learn/commit/399f1b27615aa0f4b0901e7164fe043c7f5ecf5b)还调整了聚类评估示例的预期得分。这里复验两次 Git 修订的完整 CSV，保留所有观测。

| 核对口径 | 更正前 | 更正后 |
| --- | --- | --- |
| 总行数 | 150 | 150 |
| 各类样本数 | 50、50、50 | 50、50、50 |
| 类别及四项测量值的不同组合数 | 147 | 149 |
| 与第 10 条观测完全相同的记录，含自身 | 10、35、38 | 10 |
| 另一组相同观测 | 102、143 | 102、143 |
| 独立复算的 Calinski–Harabasz 得分 | 560.399924247 | 561.627756630 |

按类别分组没有提醒。把四项测量也加入分组后，原有组合从 3 条变成 1 条，另有两个新组合各出现 1 条。MoonFriction 提醒复核减少的那一组。按原始样本序号检查，148 条未变，另外两条与 [UCI 勘误](https://archive.ics.uci.edu/dataset/53/iris)逐格一致。

| 样本序号 | CSV 行号（含表头） | 字段 | 更正前 → 更正后（厘米） |
| --- | --- | --- | --- |
| 35 | 36 | 花瓣宽度 | 0.1 → 0.2 |
| 38 | 39 | 花萼宽度 | 3.1 → 3.6 |
| 38 | 39 | 花瓣长度 | 1.5 → 1.4 |

这次减少源于有依据的更正。如果看到报警就拒收，反而会留下旧错误。记录完全相同也不足以认定重复采样，擅自去重会丢失观测。

## 复验

从仓库根目录运行，使用 Python 3.9 及以上、Node.js 24 和 MoonBit。首次构建需要下载依赖，之后可断网复验。

```sh
moon build --target js --release src/api
python3 examples/iris-correction/run.py --check
```

离线复验从本地两份 Git 原件重算输入，检查与 UCI 两份数据逐行逐字段相同，校验归档、原件、说明、许可和标准化 CSV 的 SHA-256，再由 Python csv 和 SQLite 独立核对 MoonFriction 的完整报告及退出码。正向、反向、更正后自比各有类别计数、五列组合计数和逐样本比较，共九项。脚本遇到不符会抛出错误。联网复验还下载 UCI 归档、两版 CSV、两版 COPYING、两版聚类文档，核对摘要和示例得分前缀。两条命令均静默返回 0 代表与固定结果一致。

去掉 `--check` 可读完整 JSON。加 `--online` 可用 curl 重取上游原件并核对摘要。将本目录复制到单独位置时，可用 `--cli /路径/scripts/cli.mjs` 指定构建好的工具。

也可以在本示例目录逐条比较。

```sh
node ../../scripts/cli.mjs csv counts before.csv after.csv --group class
node ../../scripts/cli.mjs csv counts before.csv after.csv --group class --group sepal_length --group sepal_width --group petal_length --group petal_width
node ../../scripts/cli.mjs csv diff before.csv after.csv --key sample
```

第二条命令预期退出码为 1，JSON 中 complete 为 true，表示比较完成且有一条提醒。前后两条命令预期返回 0。

## 来源和边界

- [更正前 CSV](https://raw.githubusercontent.com/scikit-learn/scikit-learn/7db0ca4081fc85c654dce5dcb4b2e386902a15c1/sklearn/datasets/data/iris.csv)和[更正后 CSV](https://raw.githubusercontent.com/scikit-learn/scikit-learn/399f1b27615aa0f4b0901e7164fe043c7f5ecf5b/sklearn/datasets/data/iris.csv)在本目录以各自完整 Git 提交号命名。scikit-learn 项目的 BSD 三条款许可保留在 [COPYING](COPYING)。两版首行包含行数、特征数、类别名。本实验将其替换为表头，依首行类别顺序把 0、1、2 映射到 UCI 名称，保留原有顺序和测量值文本，加入从 1 开始的 sample。这个序号只适用于勘误明确指定样本位置且顺序一致的两版数据，原始数据没有独立的标本编号。
- Fisher, R. (1936). [Iris](https://doi.org/10.24432/C56C76) [Dataset]. UCI Machine Learning Repository. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。本地 [iris.zip](iris.zip) 是[官方归档](https://archive.ics.uci.edu/static/public/53/iris.zip)的完整副本。iris.names 第 4 节载有勘误。iris.data 与 bezdekIris.data 是同一归档内的两个版本，不能据此推断其发布时间。全部固定摘要见 [case.json](case.json)。
- 得分由独立 Python 实现的 Lloyd 迭代计算，仅用四列原始测量值，初始中心固定取样本 1、51、101，按平方欧氏距离分配至最近中心，迭代到中心稳定。组间平方和除以 2，再除以组内平方和与 147 的比值。两版簇大小均为 50、62、38。结果与[原文档](https://github.com/scikit-learn/scikit-learn/blob/7db0ca4081fc85c654dce5dcb4b2e386902a15c1/doc/modules/clustering.rst)和[修订文档](https://github.com/scikit-learn/scikit-learn/blob/399f1b27615aa0f4b0901e7164fe043c7f5ecf5b/doc/modules/clustering.rst)的得分前缀一致。这里未运行历史版 scikit-learn，其他初始化可能产生不同得分。MoonFriction 执行分组和逐样本比较，聚类仅用于量化下游影响。
- 这是已记录的历史更正。样本序号用于匹配这两份顺序固定的文件，换成其他数据前须核对键和行序。复验脚本独立计算分数，未运行历史版本的 scikit-learn。没有证据表明数据提供者或 scikit-learn 项目使用 MoonFriction。
