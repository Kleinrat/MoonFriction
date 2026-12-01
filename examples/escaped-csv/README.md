# 读取带转义符的测站记录

示例文件是三条虚构的测站记录。每条记录以竖线分隔各列。数据中的双引号写成 `\"`，实际的反斜杠写成 `\\`。S02 的备注同时包含竖线、换行和引号，在文件中占第 3–4 行。

从仓库根目录运行以下命令。

```sh
sh scripts/build.sh
node scripts/cli.mjs validate examples/escaped-csv/datapackage.json
python3 scripts/test_csv_escape.py
```

第一条校验应报告三条有效记录。Python 对照脚本还会读取这份 CSV 的各字段，与清单校验和不同字节分块大小的流式校验交叉核对。
