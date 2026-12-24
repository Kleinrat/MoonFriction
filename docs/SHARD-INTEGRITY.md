# 一批文件只改了几片，怎样交接和复核

另有[单文件工具与内存分片树](https://github.com/Kleinrat/MoonFriction/blob/v0.44.7/docs/NATIVE-CLI.md)，可与本页的 Node 工具交换 MFD1 回执与证明。数据库和 JSON 清单各有格式。

适用于文件名固定、按期替换部分文件的本地交付。例如商品目录、订单、描述文件与字段规则一起分发，发货方这一轮只改了商品。MFD1 用 SHA-256 将相对路径和原始字节绑定到一棵树。接收方可以核对整个目录，也可以仅取某个文件和它的证明进行复查。

**先确定可相信的来源。** 首次在已审定的目录上建库，把 `receipt` 存入独立、可信且能确认最新版本的发布记录。后续更新由生产方提供完整的变更清单，每项附上已批准的新文件 SHA-256。将待验文件、自报摘要和回执放在同一份未认证的压缩包里，无法证明来源或防止整包回退。工具不提供签名、身份认证或外部版本管理。

| 操作 | 成功时能确认的事实 |
|---|---|
| `build` | 记录目录当下所有常规文件的内容与路径。由操作者确认首份基线可信。 |
| `verify` | 对照独立回执，检查 SQLite 完整性、整棵树、完整文件集合及所有文件字节。 |
| `verify --paths` | 检查指定文件和连接到根的路径。未检查其他文件或其他子树内部。 |
| `update --trusted-changes` | 旧回执及受影响路径通过校验，列出的文件与预先批准的摘要一致。完整性仍取决于清单是否漏报。 |
| `prove` / `check-proof` | 指定逻辑路径和实际文件字节属于可信回执对应的集合。可以脱离数据库验一片。 |

局部操作成功时输出 `coverage: "selected"`。有漏报、未列出的文件损坏或未遍历子树的内部元数据损坏，局部操作可能照常通过。**清单不可靠时直接执行全量 `verify`，发布前和恢复后也建议全量复核。** 增删、改名或更换路径编码后，重新审定文件集合，用新的数据库文件名执行 `build`。工作目录里额外出现的普通文件也会被全量检查发现。

## 在商店样例上运行

需要 Node.js 22.13 以上、MoonBit 以及支持 SQLite 锁和硬链接的本地文件系统。在仓库根目录用 POSIX shell 执行。所有数据库、回执、证明和清单都放在交付目录之外。

```sh
set -e
moon update
sh scripts/build.sh
work=$(mktemp -d)
cp -R examples/shop "$work/shop"
data="$work/shop"
db="$work/files.sqlite"
tool=scripts/shard-integrity.mjs
node "$tool" build "$data" "$db" > "$work/initial.json"
before=$(node -p 'require(process.argv[1]).receipt' "$work/initial.json")
node "$tool" verify "$data" "$db" --expect "$before"
```

在发货端准备一份已批准的新版商品文件。这里单独保留发货端文件，使用其字节计算期望值，随后才把文件拷给接收端。

```sh
cp "$data/products.csv" "$work/approved.csv"
printf '3,铅笔\n' >> "$work/approved.csv"
hash=$(node -p 'require("node:crypto").createHash("sha256").update(require("node:fs").readFileSync(process.argv[1])).digest("hex")' "$work/approved.csv")
printf '{"base":"%s","files":[["products.csv","%s"]]}\n' "$before" "$hash" > "$work/changes.json"
cp "$work/approved.csv" "$data/products.csv"
node "$tool" update "$data" "$db" --trusted-changes "$work/changes.json" > "$work/updated.json"
after=$(node -p 'require(process.argv[1]).receipt' "$work/updated.json")
printf '["products.csv"]\n' > "$work/paths.json"
node "$tool" verify "$data" "$db" --expect "$after" --paths "$work/paths.json"
node "$tool" verify "$data" "$db" --expect "$after"
```

`base` 是先前的可信回执。`files` 是非空数组，每个元素为 `["相对路径","64 位小写十六进制 SHA-256"]`。`--paths` 只接受非空的相对路径数组。重复路径、未知路径、过期回执或未获批准的新字节均会被拒绝。两种清单都必须是 UTF-8 JSON 常规文件，每个上限 16 MiB。工具在开启 SQLite 事务前读取清单，拒绝软链接文件、命名管道及超限内容。重复核对未变内容保留原版本。接收方应检查退出码并在成功后保存新回执。完整性检查只处理原始文件，如需验证 CSV 类型、主键和外键，可另运行 `node scripts/cli.mjs validate "$data/datapackage.json"`。[既有 SQLite 外键索引](INDEX-SNAPSHOTS.md)及其 MFS1 全量校验路径保持独立。

## 只交付一个文件

```sh
node "$tool" prove "$data" "$db" --expect "$after" --path products.csv > "$work/proof.json"
node "$tool" check-proof "$data/products.csv" "$work/proof.json" --expect "$after" --path products.csv
```

最后一步只需要本地文件、证明、预期逻辑路径和独立取得的回执。验证器只使用证明中的 `proof` 字段，重新计算文件摘要，不采信包装对象中自带的成功标志、文件名或回执。证明必须是 UTF-8 JSON 常规文件，上限 64 KiB。`--path` 是原交付中的逻辑路径，待验文件可以另取本地文件名。POSIX 下如 `Catalog/events:2024.csv` 这样的嵌套文件名可以直接核验。退出码 0 表示操作成功，1 表示扫描发现文件不符，2 表示输入、证明、存储或并发条件阻止操作。文件差异报告包含 `errors` 总数和最多 32 个 `mismatches` 样本。树损坏时错误消息指向层和节点位置。

## 格式与运行边界

- 路径用 `/` 分隔，使用 UTF-8 原始字节排序，不做 Unicode 正规化。工具先按文件系统规则解析交付根目录和数据库父目录，检查数据库位置并始终在核对过的目录中打开或发布。交付目录内部沿用 MoonBit 本地路径规则，同时拒绝空段、`.`、软链接、硬链接文件和特殊文件。只记录常规文件，不记录空目录、权限和所有者。路径集合固定。文件数和修订号范围均为 1 到 2,147,483,647。
- SHA-256 输出均为 64 位小写十六进制。叶输入是 UTF-8 字符串 `mfd1/leaf/<文件摘要>/<相对路径>`。每层从左到右每 16 个子摘要组成一组，尾组不补位。父节点输入是 `mfd1/node/<层>/<组号>/<按序直接拼接的子摘要>`。层从 1 起，组号从 0 起，十进制无前导零。只有一个文件时也生成第 1 层。唯一顶层摘要为 `root`。
- `receipt` 的输入是 `mfd1/receipt/<文件数>/<修订号>/<root>`。从头建库从修订号 1 开始。相同路径和字节重建得到相同的 `root`，修订号不同时回执不同。每个证明带文件总数、修订号、从 0 起的叶序号及自底向上的兄弟摘要列表。每层按原序排除当前节点。MoonBit 的 [ShardProof.verify](../src/core/shard_integrity.mbt) 检查层数、每组宽度、路径与回执。调用方提供对 UTF-8 字符串执行 SHA-256 的函数。
- SQLite 缓存每个文件的路径和摘要以及内部节点。局部复核只读取相关子组的数据库元数据，共享祖先只计算一次。在文件系统中，局部复核、出具证明和更新会逐段核对真实目录项的字节，即使在忽略大小写的卷上也会发现所选路径的大小写改名。每次命令只枚举每个涉及的目录一次，缓存开销随这些目录中的名称总量增长。读取目录项不会校验其他文件的内容。更新先认证旧路径，再计算实际变化涉及的节点。`branches` 统计两阶段计算的内部节点次数。全量校验遍历目录和树，内存会随路径数增长。文件内容按 128 KiB 分块读取。
- 使用稳定的本地目录或只读快照。文件时间戳、设备和文件标识仅辅助发现读取期间的变化，每个被复查的文件都会重读。该检查无法冻结目录或防御能在检查过程中任意替换本地路径的写入者。把 SQLite 缓存放在受保护的目录，不要直接打开未知来源的数据库。
- 首次建库通过临时文件和独占硬链接发布。更新在 SQLite `BEGIN IMMEDIATE` 事务内核对旧回执，提交前退出时数据库回滚，输入文件由调用方管理。若提交成功但新回执丢失，先从可信发布记录找回，无法确认时重新审定完整目录并在新位置建库。

## 复验

```sh
node scripts/test_shard_integrity.mjs
node scripts/benchmark_shard_integrity.mjs --shards 100000 --changes 10 --rounds 3
```

[自动回归](../scripts/test_shard_integrity.mjs)用独立的 JavaScript 树实现逐项对照，检查单片和多层尾组、等长同时间戳修改、漏报、伪造证明、节点损坏、读后改写、提交前 SIGKILL 及两个写入者争用同一回执。路径回归另检查文件或父目录仅改大小写、SQLite 内非法 UTF-8 路径字节、超限清单，以及 POSIX 下软链接后跟 `..` 的解析和命名管道拒绝。十万文件实验使用单独的临时目录，需预留足够的文件系统空间。

2026-12-17 在 macOS arm64、Node.js 24.24.0 上运行三轮。每轮新建 100,000 个实际 CSV 文件，每个 22 字节，分布在 100 个子目录中，等间隔替换其中 10 个。局部复核会枚举根目录与涉及的 10 个子目录，表内读取文件数和字节数仅统计实际计算内容摘要的文件。下表给出中位数，每次操作使用新进程，包含启动和 SQLite 提交。数据生成在计时外，系统缓存未清空。[逐轮时间和校验结果](benchmarks/shard-integrity-100000.json)

| 操作 | 读取文件数 | 文件字节数 | 计算内部节点次数 | 耗时 |
|---|---:|---:|---:|---:|
| 初始建库 | 100,000 | 2,200,000 | 6,669 | 2,938.08 ms |
| 增量更新 | 10 | 220 | 64 | 61.66 ms |
| 局部复核 | 10 | 220 | 32 | 53.74 ms |
| 全量复核 | 100,000 | 2,200,000 | 6,669 | 2,920.70 ms |
| 从头重建 | 100,000 | 2,200,000 | 6,669 | 2,935.87 ms |

三轮中，更新后局部复核、全量复核与从头重建的内容根均相同。该实验测量大量小文件的目录完整性检查。各操作的覆盖范围不同，不能据此推断 CSV 解析吞吐量、大文件性能或外键索引校验速度。

命令行读取本功能的 JSON 配置时拒绝重复属性名、未配对的 Unicode 代理码和超过 64 层的嵌套。转义后相同的属性名也视为重复。
