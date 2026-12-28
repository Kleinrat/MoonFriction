# 奥地利队的 11 场补录

2021 年 2 月 7 日，[Mart Jürisoo 维护的国际赛果库](https://github.com/martj42/international_results/commit/dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65)补录了 11 场比赛。这里仅核对 1948 年及以前奥地利队参赛的记录，以日期、主队和客队为键。

## 分发内容

- [licensed-2022.csv](licensed-2022.csv) 取自 [2022 年 4 月 13 日提交](https://github.com/martj42/international_results/tree/49629246cff18c9cf3e47b16694d90666c0347fc) 的 `results.csv`。保留表头和满足上述条件的全部 211 行九列，按原顺序写成 UTF-8 CSV，换行符为 LF。[该提交的 Unlicense](https://github.com/martj42/international_results/blob/49629246cff18c9cf3e47b16694d90666c0347fc/LICENSE)允许复制、修改、再分发。随附[原文](DATA-LICENSE)。
- 另两项由项目根据公开比赛事实填写，只保留测试所需字段。[1912 年 6 月 29 日奥地利与德国在斯德哥尔摩的比赛](https://www.olympedia.org/results/33553)比分 5 比 1，实际赛事为奥运会。`Friendly` 仅用于复现历史档案里的分类。[1937 年 3 月 21 日在维也纳对意大利的比赛](https://www.rsssf.org/tablesd/drgero4.html)在奥地利领先 2 比 0 时中止，该数值表示中止时的比分。两条链接供核对事实，未收录文章、网页表格或图片。
- [case.json](case.json) 中的 `additional_facts` 和 `added_keys` 分别给出这两项及 11 个补录键。将 211 行与两项事实按日期稳定排序得到 [after.csv](after.csv) 的 213 场，再去掉 11 个键得到 [before.csv](before.csv) 的 202 场。相同日期保留输入次序。

2021 年两次提交未附许可证。上游[后来采用的 CC0](https://github.com/martj42/international_results/commit/8b187434c2c147893729ceaff2cc1d7c5c18aa12)不作为这两份旧档的再分发依据。仓库仅记录其链接和整表摘要，完整文件由使用者按需从上游取得。

## 复核

在仓库根目录运行下列命令。第一条离线核对授权摘录、许可、说明的 SHA-256，重建并逐字节核对输出。第二条还从上游读取 2022 年授权原表、2021 年两份历史原表，核对各自的 SHA-256，并独立筛选奥地利记录，逐字节比较三份投影。脚本仅在内存读取上游整表。比赛细节通过上方两条独立来源人工复核。

```sh
python3 examples/corrections/austria/rebuild.py
python3 examples/corrections/austria/rebuild.py --online
```

两次均应输出 `Austria 202 / 213 reconstructed`。联网成功时另有 `all three upstream projections verified`。可加 `--write` 从本地授权摘录和事实重写两份 CSV。
