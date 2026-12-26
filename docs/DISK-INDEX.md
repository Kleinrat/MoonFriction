# 十万个文件只改十个，怎样避免反复重写整份清单

只有交付内容的字节变动，路径集合固定且生产方能给出可信变更表时，可以用原生 `shards` 的本地索引。原有 JSON 仍是交换与备份格式。一个回执对应一版清单，接收方需要从独立的可信渠道取得回执。

## 从解压目录开始

以下命令在每次输出后手工代入对应的 `receipt`。首次输出文件须使用新路径，放在数据目录外。用副本练习，避免修改原样例。

```sh
./moonfriction shards build examples/csv-versions base.json
./moonfriction shards index examples/csv-versions base.json --expect RECEIPT --out cache.mfdi
./moonfriction shards verify-index examples/csv-versions cache.mfdi --expect RECEIPT
./moonfriction shards prove-index examples/csv-versions cache.mfdi --expect RECEIPT --path old-products.csv
```

`index` 从清单构建索引，并核对清单回执。之后的完整 `verify-index` 核对整个目录。`prove-index` 的结果可以交给原有 `shards check-proof`，接收方无需接触索引文件。

假设生产者只改动 `old-products.csv`。收到的 `changes.json` 应包含变更前的回执和修改后文件内容的 SHA-256 小写十六进制摘要。

```json
{"base":"RECEIPT","files":[["old-products.csv","SHA256"]]}
```

```sh
./moonfriction shards update-index examples/csv-versions cache.mfdi --trusted-changes changes.json
./moonfriction shards verify-index examples/csv-versions cache.mfdi --expect NEW_RECEIPT --paths paths.json
./moonfriction shards verify-index examples/csv-versions cache.mfdi --expect NEW_RECEIPT
./moonfriction shards export-index examples/csv-versions cache.mfdi --expect NEW_RECEIPT --out next.json
```

`paths.json` 可写为 `["old-products.csv"]`。`NEW_RECEIPT` 取自已核实的新版本。局部操作返回的 `portableBytes` 来自索引元数据。读取全部叶页或导出时才会重新计算并核对该长度。完整核验通过后再交付 `next.json`。没有变更清单、路径增删或改名时，请对新快照重新 `build`。不要用待验目录临时计算的摘要去替代生产方承诺。

## 哪些内容获得了验证

- 更新只检查声明的文件与所经过的分支，局部校验只查指定路径。变更表漏填、未访问的分支损坏、目录额外文件需要全量验证。文件内容是否符合业务规则还要单独执行 [validate](NATIVE-VALIDATION.md)。
- `MFDI1` 将 16 叉树保存在磁盘。更新 k 条路径只改写这些叶子和去重后的祖先，访问页数随路径数和树高变化，还需散列实际变动的文件。首次导入、导出及完整校验仍需读取全部元数据。完整校验另外核对文件内容。回执和证明与 [MFD1](SHARD-INTEGRITY.md) 兼容。
- 读操作用共享锁，更新用独占锁并检查基线回执。遇到忙或过期请重读可信回执，不能把旧计划直接改为新回执重放。输入文件须保持稳定，索引锁不锁定用户目录。
- 追加新页，先同步数据，再交替写入两个 4 KiB 头部之一并同步。中断可能留下未提交尾部。重新打开时用可信回执判定可用版本，残缺的最新头部不能证明本次提交成功。若新头完整而引用页被截断，会报告失败。保持旧版快照与清单备份，出现冲突时从已核实的版本重建。测试模拟截断、损坏和并发写入，未做硬件断电认证。
- 索引最多 1 GiB，最多 100,000 个路径，每个路径最多 4,096 个 UTF-8 字节。仍要满足 32 MiB 可交换清单上限。新旧页都计入 `committedBytes`，未提交尾部可能让实际文件更大。可导出至新的 JSON，重新导入另一文件并全量核对后再切换。

## 同机对照

以下结果来自本地 0.45.0 候选构建，程序指纹见原始记录。发布 ZIP 由各平台 CI 另行编译。

在 Apple 芯片 Mac 上生成 100,000 份文件，10 份变更，记录独立进程的五轮中位数。轮换调用顺序，预备相同基线的拷贝不计时，未主动清空系统缓存。旧版取自发布 ZIP。校验三条路径所得回执相等，再做完整核验。[输入摘要、程序指纹和每轮读数](benchmarks/native-index-0.45.0.json)

| 路径 | 10 份文件更新 | 更新进程峰值 RSS 中位数 |
| --- | ---: | ---: |
| 0.44.9 读取和写出 JSON | 199.273 ms | 51.938 MiB |
| 0.45.0 读取和写出 JSON | 199.840 ms | 51.984 MiB |
| 0.45.0 局部更新磁盘索引 | 22.671 ms | 5.016 MiB |

本例 JSON 为 9,290,049 字节。局部更新读、写各 32 页，索引逻辑读写量分别为 81,409 和 77,327 字节。该计数不包含业务文件、系统缓存及磁盘块放大。首次导入 396.016 ms，导出 488.982 ms，全目录校验一次 9,644.697 ms。一次性核对可直接用 JSON。持续小批更新才有机会摊薄导入成本。

请回到源码根目录，将 `BIN` 设为解压后原生程序的绝对路径。

```sh
python3 scripts/test_native_index.py --binary "$BIN"
python3 scripts/benchmark_native_index.py --binary "$BIN" --previous-archive "$OLD_ZIP" --rounds 5 --all-files
```

`OLD_ZIP` 是本机平台的 [0.44.9 原生压缩包](https://github.com/Kleinrat/MoonFriction/releases/tag/v0.44.9)。省略 `--all-files` 时仍生成十万项元数据，但只创建实际访问的十份文件，适合跨平台 CI 核查局部路径。该模式不测全目录校验。
