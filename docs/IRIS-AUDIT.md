# 仅凭 Iris 旧表，哪些观测值得复核？

在全部 150 条观测中，MoonFriction 找到 5 条与同组其他记录完全相同的观测。[scikit-learn 的这次修订](https://github.com/scikit-learn/scikit-learn/commit/399f1b27615aa0f4b0901e7164fe043c7f5ecf5b)改了其中 2 条，其余 3 条保持原样。若把复核提示当作删除指令，会误删观测。

这个案例是在知道更正后选择的。以下实验检验一条规则在这次历史修订上能缩小多少复核范围。它没有经过盲测或预注册，也没有证据表明上游采用过 MoonFriction。

## 离线复验

需要 Node.js 24 和 Python 3.9+ 标准库（含 SQLite）。从源码运行时先执行 `moon update` 和 `moon build --target js --release src/api`。使用预编译的 transit-replay 压缩包时可以直接在解压根目录运行。

```sh
python3 scripts/audit_iris.py --freeze-only
python3 scripts/audit_iris.py
```

第一条只需要旧表及程序。第二条重新生成同一批决定，再核对标签和[固定报告](../examples/iris-correction/audit.json)。两条都应退出 0。若输入摘要、CLI 报告、返回码、勘误、修订或保存的结果不符，完整复验会失败。

### 第一步　从旧表生成复核名单

[审计脚本](../scripts/audit_iris.py)把同一份 [before.csv](../examples/iris-correction/before.csv) 同时交给 `csv diff` 两侧。将除序号外的全部字段作为临时复合键。任意两条记录的五列原文都相同，就把整组交给人复核。没有按花的类别、具体数值、样本号或组大小筛选。手动查看可运行以下命令。

```sh
node scripts/cli.mjs csv diff examples/iris-correction/before.csv examples/iris-correction/before.csv --key sepal_length --key sepal_width --key petal_length --key petal_width --key class
```

[MoonBit 实现](../src/core/csv_versions.mbt)保留冲突键两侧的所有行号。这里预期退出 1，`complete=true`，`report.conflicts` 中的两组 `duplicate_key` 位于 CSV 第 11、36、39 行和第 103、144 行。表头占一行，每条观测占一行，故样本号分别为 **10、35、38** 和 **102、143**。脚本还用 Python 读旧表并在 SQLite 按五列分组，核对整个 CLI 输出。相同规则的 SQL 得到同一份名单。

`--freeze-only` 输出旧表摘要、规则、分组和 `decisions_sha256`。摘要覆盖旧表摘要、样本数、规则、五列顺序、冲突分组及每种策略的入选编号。样本全集固定为 1 到 150，补集即未入选者。摘要只能复核决定是否一致，无法证明实验时间。

### 第二步　从外部记录核对每条观测

[源文件清单](../examples/iris-correction/case.json)固定了两个 Git 版本和 UCI 归档。复用[原复验脚本](../examples/iris-correction/run.py)校验摘要、原始 CSV 与 UCI 两份数据的逐字段对应，再执行两项核对。

1. 从 [UCI Iris](https://archive.ics.uci.edu/dataset/53/iris) 的 `iris.names` 第 4 节提取勘误中的样本号和完整更正值。仅凭这份勘误，35、38 为已知正例，另外 148 条未知，其中 3 条被选中。`errata_only` 没有已知反例，不能估算真实错误的误报率。
2. 比较 scikit-learn [更正前](https://github.com/scikit-learn/scikit-learn/blob/7db0ca4081fc85c654dce5dcb4b2e386902a15c1/sklearn/datasets/data/iris.csv)和[更正后](https://github.com/scikit-learn/scikit-learn/blob/399f1b27615aa0f4b0901e7164fe043c7f5ecf5b/sklearn/datasets/data/iris.csv)全部 150 条观测。第 35 条改了花瓣宽度，第 38 条改了花萼宽度和花瓣长度。每条更正后的五列必须与勘误相符，其他位置也不得多出变更。两份证据描述同一次更正，不能累计成四个正例。

## 这次修订的复核代价

下表以**该行在指定修订中发生变化**为阳性，每条观测只计一次。TP 和 FP 分别是选中后有变化和无变化的条数，FN 和 TN 是未选中时对应的条数。这里全部可比，未知为 0。样本顺序仅用于这两个已核对的版本，不能替代其他数据的稳定主键。

| 旧表策略 | 复核条数 | TP | FP | FN | TN |
| --- | ---: | ---: | ---: | ---: | ---: |
| 五列冲突组全部成员 | 5 | 2 | 3 | 0 | 145 |
| 每组跳过第一条 | 3 | 2 | 1 | 0 | 147 |
| 每组跳过最后一条 | 3 | 1 | 2 | 1 | 146 |
| 仅按样本序号查重 | 0 | 0 | 0 | 2 | 148 |
| 全部复核 | 150 | 2 | 148 | 0 | 0 |

复核 5 条时，查准率为 2/5，召回率为 2/2。第 10、102、143 条均未改动。跳过每组首条在这份旧表上用更少的复核量得到相同召回率。跳过末条则会漏掉第 38 条。五列都相同的记录之间缺少判断谁应更正的依据。两条更正还集中在同一组，样本不足以估计其他表上的效果。建议查看原始凭证，保留所有样本。

[OurAirports 时间留出实验](HOLDOUT.md)仍保留原有负结果。完整窗口内 30 条提示和 85 条未提示事件都没有观察到回退，另有 31 条观察期不足。这个回退指标与 Iris 的指定修订不同，两组结果分开报告。可运行 `python3 scripts/holdout.py` 单独复核。

数据来自 Fisher, R. (1936), [Iris](https://doi.org/10.24432/C56C76)，采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。scikit-learn 的 [BSD 三条款许可](../examples/iris-correction/COPYING)和[原始数据到样本编号的转换说明](../examples/iris-correction/README.md)随示例保留。
