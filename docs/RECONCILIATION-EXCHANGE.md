# 把对账结果交给下游工具

在生成报告以前，也可以直接在 MoonBit 程序里校验输入。[IANA 连接前检查](../examples/iana-gate/README.md)同时使用 MoonFriction 和 MoonFrame，验证一项漏计与一项重复相互抵消时是否还能发现错误。这是本仓库维护的集成示例，涉及的故障由脚本注入。

维护者准备合并一批 CSV 时，通常要回答两个问题。哪些记录需要回到源文件复核？同类问题有多少条？MoonFriction 的 `reconcile` 命令可把第一类任务交给读取 SARIF 2.1.0 的工具，把第二类任务交给读取 CSV 的分析库。两种输出共用 MoonBit 的编号匹配、分类和物理行号计算。

## 在公开数据上复查两处位置

仓库固定了 IANA tzdb 2025b 数据。国家台账有 249 条，时区归属表有 423 条，全部归属记录都能找到所属国家。BV 和 HM 在这份归属表中没有被引用。它们仍是有效国家代码，所以报告把这两项标为提示，命令退出码为 0。[输入来源与生成步骤](../examples/iana-tzdb/README.md)

在仓库根目录完成构建后运行：

```sh
moon update
sh scripts/build.sh
node scripts/cli.mjs reconcile examples/iana-tzdb/countries.csv examples/iana-tzdb/memberships.csv --key country country --format sarif > iana.sarif
```

| 外部工具 | 实际操作 | 可核对的结果 |
| --- | --- | --- |
| Microsoft sarif-tools 3.0.5 | 读取 SARIF 并导出位置表 | 两条 `note` 均指向 `examples/iana-tzdb/countries.csv`，第 35、97 行 |
| MoonFrame 0.9.0，原生后端 | 读取带 BOM 的问题 CSV，按问题分类分组，再筛选、选列和排序 | 一类、两条；原始编号为 BV 和 HM，起止行分别为 35–35 和 97–97 |

运行以下命令可独立重做这两项对照。建议在 Python 虚拟环境中安装阅读器。第一项产生 `iana.sarif` 和 `reader.csv`，第二项从 Mooncakes 安装固定版本的 MoonFrame 并在临时目录中核对两条记录。[Microsoft 阅读器](https://github.com/microsoft/sarif-tools) · [MoonFrame 接入示例](../examples/moonframe-audit/README.md)

```sh
python -m pip install sarif-tools==3.0.5
python scripts/verify_sarif_consumer.py work/interop
python examples/moonframe-audit/run.py
```

## 定位跨行问题

换用仓库里的设备表，编号 002 的一条借用记录对应两次台账登记。第一条登记的设备名称跨越两个物理行。SARIF 将借用记录第 3 行设为主位置，并在同一条结果中列出两处台账位置，第 3–4 行和第 5 行。维护者可以看到需要比较的两条登记。这个样例含错误，因此命令退出码为 1，同时输出完整报告。

```sh
node scripts/cli.mjs reconcile examples/equipment-audit/master.csv examples/equipment-audit/loans.csv --key 设备编号 设备号 --format sarif > equipment.sarif
```

## 输出约定

- 六类对账结果都有稳定的规则编号。未被引用的台账编号使用 `note`，其他五类使用 `error`。干净的数据会产生合法的空结果数组。`--max-examples` 仅控制 JSON 摘要的样本数，SARIF 和 CSV 均导出全部发现。
- 从两张表的共同上级目录运行可得到相对文件 URI，空格、中文和保留字符按路径段编码。工作目录之外的文件使用绝对 `file:` URI。分享报告前可核对路径。SARIF 记录规则、位置和关联行号，原始编号可在源文件或问题 CSV 中查看。
- 命令行将 CSV 或 SARIF 分块写入私有临时文件，校验正常完成后向标准输出传送，再删除临时文件。临时磁盘用量随报告大小增长。[逐块读取两表](EXPORT-MEMORY.md)仍需在内存中维护台账索引，每张输入表上限为 16 MiB。参数、读取或解析失败时退出 2，错误写入标准错误。
- 自动验证覆盖官方 OASIS Schema、六类规则、多行字段、同名文件位于不同目录、无问题和输入损坏。仓库在 Linux 上实际读回两种报告，Windows 上另测命令行及便携版。可在持续集成运行的 `iana-interoperability` 附件中下载公开数据样例的报告。[OASIS SARIF 2.1.0 标准](https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/sarif-v2.1.0-os.html) · [自动验证](../scripts/test_reconcile_sarif.py)


## 验证大报告

集中在一条字符串里的报告可能先碰到 JavaScript 引擎的单字符串上限。MoonBit 写入接口按顺序发送各条结果，调用方可以边接收边消耗。以下两项测的是不同的环节。

| 检查 | 输入与方法 | 本次实测 |
| --- | --- | --- |
| CLI 写出并读回 | 5 万条缺失明细，Node 旧生代堆上限设为 96 MiB | 从临时文件解析整份结果，逐条核对 50,000 条起止行 |
| MoonBit 写入接口 | 2,000,003 字节的明细，Node 24 的回调只统计结果数与片段长度 | 1,000,001 条问题，累计 694,779,580 字节，最大片段 1,289 字节。该输入产生 ASCII 报告，长度超过本机 536,870,888 个 UTF-16 码元的单字符串上限 |

第二项没有把约 695 MB 的报告写盘。可用以下命令在自己的机器复测。[命令行回归](../scripts/test_reconcile_sarif.py) · [大报告基准](../scripts/benchmark_sarif_output.mjs)

```sh
python scripts/test_reconcile_sarif.py --stress
node scripts/benchmark_sarif_output.mjs
```
