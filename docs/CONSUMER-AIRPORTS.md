# 从仓库外核对两次机场目录交付

一张按 `id` 更新的机场名录，怎样找到总数看不出来的成员变动？取 [OurAirports](https://ourairports.com/data/) 三天的原始 `airports.csv`，逐次比较全部 19 列，挑出进入和离开 `small_airport` 的编号。消费端只拿到原生程序、[单个脚本](../scripts/consumer_airports.py)和 CSV，运行时不依赖源码树、MoonBit 工具链或第三方 Python 包。

这是项目维护者做的接入实验。数据是公开历史记录，复核规则由本实验指定。目录变化不等于上游录错，也不能据此判断机场的现场状态。没有证据表明 OurAirports 或其他团队在生产中使用本项目。

## 复核原生程序

在源码根目录用 Python 3.12 和已解压的原生程序运行以下命令。第一条离线检查输出批次、跨行文本、冲突、末尾坏行和正则模式。第二条还下载三份锁定版本的公开 CSV 并核对哈希，用 SQLite 复算差异，再逐字节对照 0.45.5 的两份 JSON。已有缓存可去掉 `--download`。

```sh
python3 scripts/test_release_diff.py --binary /path/to/moonfriction --synthetic-only
python3 scripts/test_release_diff.py --binary /path/to/moonfriction --cache work/airport-snapshots --download
```

预期两次比较分别涉及 9 和 17 个编号。各系统的内存统计口径不同，单次耗时与峰值只供本机观察。下方的 0.45.5 数据保留为历史基线。

## 先看两次交付

| UTC 发布日 | 两版记录数 | 新增 | 移除 | 修改 | 未变 | 小型机场进出 |
|---|---|---:|---:|---:|---:|---|
| [12 月 10 日](https://github.com/davidmegginson/ourairports-data/commit/c1720553ddbf2cb743b1ddc01b5092f9a0e59a79) → [11 日](https://github.com/davidmegginson/ourairports-data/commit/b025de815aa02d2f0e4de740fb469f73d130e5ce) | 86,505 → 86,508 | 3 | 0 | 6 | 86,499 | 无 |
| [11 日](https://github.com/davidmegginson/ourairports-data/commit/b025de815aa02d2f0e4de740fb469f73d130e5ce) → [12 日](https://github.com/davidmegginson/ourairports-data/commit/921b4612fbd9266d07851c8f959ccb7da37b51b3) | 86,508 → 86,517 | 9 | 0 | 8 | 86,500 | 各 1 个 |

2026 年这三天的目录里都有 **42,810 个小型机场**。11 日到 12 日，编号 `16383` 在两份原表的物理第 11,149 行，`type` 从 `small_airport` 改为 `closed`。编号 `613521` 在新表第 81,156 行加入 `small_airport`。单看分类数量会漏掉这一进一出。两次交付中另有 24 个编号发生变化，都不符合这条复核规则。

## 0.45.5 全量实测

2026 年 12 月 29 日，在 macOS arm64 上用本地构建的原生 CLI、Python 3.12.16 和 SQLite 3.55.0 跑了两组。第一组将程序、脚本和数据复制到独立目录运行，第二组直接用同一程序和本地缓存复跑。每组对每次交付各跑三轮。下表每格依次列出[独立目录](benchmarks/consumer-airports-0.45.5/report.json)和[复跑](benchmarks/consumer-airports-0.45.5/replay.json)的三轮中位数。

| 方法 | 10 → 11 日耗时（ms） | 峰值 RSS（MiB） | 11 → 12 日耗时（ms） | 峰值 RSS（MiB） |
|---|---:|---:|---:|---:|
| Python 字典按键差分 | 226.1 / 357.3 | 116.8 / 116.3 | 303.4 / 347.3 | 116.9 / 117.1 |
| SQLite 内存表 | 453.3 / 675.7 | 57.5 / 57.6 | 802.5 / 823.5 | 57.4 / 57.5 |
| MoonFriction 原生 CLI | 297.4 / 435.5 | 184.6 / 184.6 | 394.3 / 440.9 | 184.6 / 184.6 |

三种方法每轮都找齐了 9 个和 17 个变动编号，定位到相同的行和字段。对照原始行差异，变动编号和小型机场进出两种口径的误报、漏报均为 0。重复跑同一批输入不会增加独立样本数。两期没有整行删除，也没有重复主键，无法用这组结果评估这些情况。

在这两次交付上，Python 字典耗时最短，SQLite 占用内存最少。MoonFriction 用时处于两者之间，峰值 RSS 最高。它的接入价值在于一条命令直接给出行号和字段前后值，消费端只需筛选进出事件。各轮耗时波动明显，例如首次实验第二次交付的 CLI 耗时为 366.5–839.8 ms。SQLite 每轮包含 Python 导入和建表开销，已有索引的长期数据库不在比较范围内。

保留[第一次交付](benchmarks/consumer-airports-0.45.5/pair-1-1-moonfriction.json)和[第二次交付](benchmarks/consumer-airports-0.45.5/pair-2-1-moonfriction.json)的首轮 CLI 原始输出。两组中同一方法对同一对输入的输出逐字节一致。两份报告列出所有原始文件的 SHA-256，可在复跑目录核对。CLI 摘要标识本次本机构建，不要求其他平台的可执行文件与它逐字节相同。

## 在新目录离线运行

使用 macOS 或 Linux、Python 3.12（含 sqlite3）和支持 `diff -U0` 的系统工具。Linux 还需 GNU `/usr/bin/time`。从 [发行页](https://github.com/Kleinrat/MoonFriction/releases)取相同版本的源码与对应平台原生包，按 `SHA256SUMS.txt` 核对后解压。下例从源码根目录开始，将第一行换为解压后程序的实际路径。也可用本机编好的原生程序。

```sh
cli=/path/to/MoonFriction/moonfriction
evidence="$PWD/docs/benchmarks/consumer-airports-0.45.5"
work=$(mktemp -d)
cp "$cli" "$work/moonfriction"
cp scripts/consumer_airports.py "$work/"
cp -R examples/public-watch "$work/sample"
cd "$work"
./moonfriction --version
python3 -I consumer_airports.py --cli ./moonfriction --sample sample --output regional
```

[两地区样本](../examples/public-watch/README.md)只有 `US-AR` 和 `UZ-QR` 的记录。第一对 797 条都没变，第二对新增和修改各 1 条。三天的小型机场数量均为 446。转出和加入的行号分别是 228 和 798。切片用于检查接入流程，全量比较需继续下一步。

## 独立取回三份原表

在同一临时目录中运行。下载只访问上游固定提交，约 38 MB。已有按提交号命名的原表时，直接用 `--data` 指向该目录即可离线重跑。两种模式都不会在文件缺失时改用另一种输入。

```sh
mkdir full
for rev in c1720553ddbf2cb743b1ddc01b5092f9a0e59a79 b025de815aa02d2f0e4de740fb469f73d130e5ce 921b4612fbd9266d07851c8f959ccb7da37b51b3
do
  curl --fail --location --output "full/$rev.csv" \
    "https://raw.githubusercontent.com/davidmegginson/ourairports-data/$rev/airports.csv" || exit 1
done
python3 -I consumer_airports.py --cli ./moonfriction --data full --output measured
for pair in 1 2
do
  file="pair-$pair-1-moonfriction.json"
  cmp "$evidence/$file" "measured/$file" || exit 1
done
```

脚本内固定的提交和 SHA-256 可对照[来源清单](../examples/public-watch/sources.json)。全量模式还从原表按地区重建切片，逐份核对解压后 CSV 的摘要。SHA-256 用来确认字节一致，不能代替上游签名。数据由 OurAirports 按公共领域发布，[原声明](../examples/public-watch/DATA-LICENSE)与[来源说明](DATA-SOURCES.md)保留在源码中。这里的输出仅用于数据核查。

## 验证和计量方法

- 先校验输入、表头、主键唯一性和一条记录恰占一行这一前提。独立执行 `diff -U0`，按原始行差异得到新旧行号，再解码发生变化的记录。遇到只换行序或只换引号的记录会拒绝比较。这个参照只适用于本次固定快照。
- 每种方法都读相同的两份原始 CSV，按文本 `id` 比对全部列，输出相同内容的 JSON。Python 字典保留旧表，逐行读新表并移除已匹配的键。SQLite 通过 Python 的 CSV 读取器导入两张内存表，以文本主键连接。MoonFriction 执行 `moonfriction csv diff OLD NEW --key id`，解析和比对由 MoonBit 完成。
- 比较时只统一顺序。所有新增、删除的完整记录，修改的字段及前后值，物理起止行号和汇总数量都必须一致。再由同一消费规则读取每份输出，按 `type` 识别进出。变化误报和漏报按编号计，成员误报和漏报按方向与编号计。键对了但字段或行号错误也判失败。
- 两次交付各轮换三次执行顺序，每次开新进程。墙钟耗时包含启动、CSV 读取、建表或建索引、比对、JSON 写出和进程退出。下载、解压、摘要核对、原始行对照、输出校验和业务筛选都在计时外。macOS 按 `wait4` 的字节数换算峰值 RSS，Linux 从 GNU time 读取 KiB 后换算，计时包含该工具启动。未清空文件系统缓存。
- `measured/report.json` 记录 CLI 与脚本摘要、输入来源、每轮原始 JSON 的文件名和摘要、耗时、峰值 RSS、误报与漏报名单。查看 `pair-2.diff` 可独立核对第二次交付的原始行。每次使用新的输出目录。退出 0 表示全部对照一致。输入被篡改、命令失败、结果不完整或任何明细不一致都会非零退出，不生成成功报告。
