# 十万个文件只改十个，怎样避免反复重写整份清单

只有交付内容的字节变动，路径集合固定且生产方能给出可信变更表时，可以用原生 `shards` 的本地索引。原有 JSON 仍是交换与备份格式。一个回执对应一版清单，接收方需要从独立的可信渠道取得回执。

## 用解压包里的四份 CSV 试一次

在 macOS 或 Linux 的解压目录里整段执行。命令会打印临时目录，只改其中的副本。这里用随包的 `new-products.csv` 模拟生产方批准的新版商品表。两版回执和新版文件的 SHA-256 仅适用于这四份原始样例。

```sh
(
set -eu
bin="$PWD/moonfriction"
src="$PWD/examples/csv-versions"
work=$(mktemp -d)
printf '临时目录 %s\n' "$work"
mkdir "$work/data"
cp "$src"/*.csv "$work/data/"
cd "$work"
before=4d0b3e321e4118be91de80f2a728da365431baf71e307d06d2a2850c23795f13
after=27d104677258f3d600f3a301c1376f96aff50a7f3e92b70892d513f32e2a8a51
digest=a3ed0607e5555ef7f47b3c919e3471a471321fac495bf27421db7b2a7ae12f7a

"$bin" shards build data base.json
"$bin" shards index data base.json --expect "$before" --out cache.mfdi
"$bin" shards verify-index data cache.mfdi --expect "$before"

printf '{"base":"%s","files":[["old-products.csv","%s"]]}\n' "$before" "$digest" > changes.json
printf '["old-products.csv"]\n' > paths.json
cp "$src/new-products.csv" data/old-products.csv
"$bin" shards update-index data cache.mfdi --trusted-changes changes.json
"$bin" shards verify-index data cache.mfdi --expect "$after" --paths paths.json
"$bin" shards verify-index data cache.mfdi --expect "$after"
"$bin" shards prove-index data cache.mfdi --expect "$after" --path old-products.csv > proof.json
"$bin" shards check-proof data/old-products.csv proof.json --expect "$after" --path old-products.csv
"$bin" shards export-index data cache.mfdi --expect "$after" --out next.json
"$bin" shards verify data next.json --expect "$after"
)
```

更新后应看到 `revision=2`、`changedFiles=1`。抽查只读 1 份文件，最后的全量核验应显示 `coverage="full"` 和 `checkedFiles=4`。接收方可以只拿文件、原路径、`proof.json` 和独立取得的新回执运行 `check-proof`。

**从 0.44.9 升级时**，已有原生 JSON 清单和可信回执就跳过 `build`。在 `index` 命令中填入实际数据目录、原清单路径和原回执。导入只核对清单，随后用 `verify-index` 核对整个目录。清单和索引放在数据目录外，首次输出使用新文件名。旧版可用最后一条 `verify` 命令回读导出的 `next.json`。

实际交付时，`changes.json` 由生产方提供，`base` 是原回执，`files` 列出每个变更的相对路径和已批准的新文件 SHA-256 小写十六进制摘要。不要从待验目录生成这份承诺。全量核验通过后再交付。缺少可信变更表或路径增删、改名时，重新审定快照并执行 `build`。

## 哪些内容获得了验证

- 更新只检查声明的文件与所经过的分支，局部校验只查指定路径。变更表漏填、未访问的分支损坏、目录额外文件需要全量验证。文件内容是否符合业务规则还要单独执行 [validate](NATIVE-VALIDATION.md)。
- 局部操作返回的 `portableBytes` 来自索引元数据。读取全部叶页或导出时才会重新计算并核对该长度。
- `MFDI1` 将 16 叉树保存在磁盘。更新 k 条路径只改写这些叶子和去重后的祖先，访问页数随路径数和树高变化，还需散列实际变动的文件。首次导入、导出及完整校验仍需读取全部元数据。完整校验另外核对文件内容。回执和证明与 [MFD1](SHARD-INTEGRITY.md) 兼容。
- 读操作用共享锁，更新用独占锁并检查基线回执。遇到忙或过期请重读可信回执，不能把旧计划直接改为新回执重放。输入文件须保持稳定，索引锁不锁定用户目录。
- 追加新页，先同步数据，再交替写入两个 4 KiB 头部之一并同步。中断可能留下未提交尾部。重新打开时用可信回执判定可用版本，残缺的最新头部不能证明本次提交成功。若新头完整而引用页被截断，会报告失败。保持旧版快照与清单备份，出现冲突时从已核实的版本重建。测试模拟截断、损坏和并发写入，未做硬件断电认证。
- 索引最多 1 GiB，最多 100,000 个路径，每个路径最多 4,096 个 UTF-8 字节。仍要满足 32 MiB 可交换清单上限。新旧页都计入 `committedBytes`，未提交尾部可能让实际文件更大。可导出至新的 JSON，重新导入另一文件并全量核对后再切换。

## 同机对照

在磁盘上实际创建 100,000 份 CSV，修改其中 10 份。旧版取自 0.44.9 的 macOS arm64 发布 ZIP，脚本会核对压缩包 SHA-256 和程序版本。0.45.0 的两种更新方式共用同一程序。每轮从相同的原清单出发，轮换三种更新的顺序，每次启动新进程。准备索引副本不计时。[输入输出摘要、程序指纹和逐轮读数](benchmarks/native-index-0.45.0.json)

五轮共 15 次更新。每次核对 10 个文件、合计 220 字节。三种方式得到的树根和回执均与 Python 独立计算的结果一致，写出或从索引导出的清单也与预期 JSON 逐字节相同。最后再对更新后的索引做一次全目录核验。

| 更新方式 | 用时中位数 | 最短至最长 | 峰值 RSS 中位数 |
| --- | ---: | ---: | ---: |
| 0.44.9 读取和写出 JSON | 439.265 ms | 387.494–487.481 ms | 51.953 MiB |
| 0.45.0 读取和写出 JSON | 431.642 ms | 379.292–820.232 ms | 52.016 MiB |
| 0.45.0 局部更新磁盘索引 | 66.899 ms | 44.215–102.124 ms | 5.078 MiB |

本例 JSON 为 9,290,049 字节。局部更新读、写各 32 页，索引逻辑读写量分别为 81,409 和 77,327 字节。该计数不包含业务文件、系统缓存及磁盘块放大。表中只计更新过程，另测的五轮导入、抽查 10 份文件、导出耗时中位数分别为 850.361、55.149、1,222.878 ms。全目录校验只测一次，耗时 24,365.296 ms。一次性交付可直接用 JSON，持续小批更新才有机会摊薄导入成本。

测量时间为 2026-12-27 13:31:32–13:32:47 UTC。Apple 芯片 Mac 当时还有其他任务运行，未清空系统缓存。RSS 取自 macOS 的 `wait4`。本地 0.45.0 候选版由 `moonc 1.0.0-rc3` 编译，程序 SHA-256 以 `4c7cc09506a4` 开头。测量早于最后一次 UTF-16 字节序修订，结果仅适用于这次本地构建和负载，不能推断最终发布包或 Windows、Linux 的性能。

**快速复核记录**可在源码根目录用 Python 3.9 或更高版本运行，无需安装依赖或创建十万个文件。

```sh
python3 scripts/check_native_bench.py docs/benchmarks/native-index-0.45.0.json
```

应见 `"ok": true`、`"rounds": 5`、`"full_verifications": 1`。脚本按 MFD1 规则重新计算两份清单的 SHA-256 和新回执，按索引布局核算各层涉及的页数（10、10、9、2、1）和逻辑读写量，再从读数重算中位数。复核记录不会重新测量时间和内存。

**重新测量**请在源码根目录将 `BIN` 设为解压后原生程序的绝对路径。

```sh
python3 scripts/test_native_index.py --binary "$BIN"
python3 scripts/benchmark_native_index.py --binary "$BIN" --previous-archive "$OLD_ZIP" --rounds 5 --all-files
```

`OLD_ZIP` 是本机平台的 [0.44.9 原生压缩包](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.44.9)。省略 `--all-files` 时仍生成十万项元数据，但只创建实际访问的十份文件，适合跨平台 CI 核查局部路径。该模式不测全目录校验。
