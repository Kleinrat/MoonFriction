# 时刻表更新后，旧站点索引还能用吗？

本实验检查一个外键关系：每条停靠记录里非空的 `stop_id`，都应出现在同一期站点表里。编号按文本比较，保留前导零。检查范围限于这两张表之间的引用；线路、行车时间等其他 GTFS 规则需要另外检查。

## 一分钟跑完三期小样

下载并解压 [MoonFriction-0.45.4-transit-replay.zip](https://github.com/Kleinrat/MoonFriction/releases/download/v0.45.4/MoonFriction-0.45.4-transit-replay.zip)。准备 Python 3.9+ 和 Node.js 24，进入含有 `scripts` 和 `examples` 的解压目录。包中已包含编译好的校验器和三期样例，可断网运行。Windows 可将 `python3` 换为 `py -3`。

如果使用源码，请先在项目根目录执行 `moon update` 和 `sh scripts/build.sh`，再运行同一条命令。

```sh
python3 scripts/test_transit_replay.py
```

原始文件位于 [examples/transit-replay](../examples/transit-replay)。第一期存在车站 `001` 和 `1`。第二期撤销 `001`，时刻表仍引用它：应报一处错误，位于第 2 条数据、物理第 4 行。第三期把引用改成 `010`，应再次通过。你可以用文本编辑器查看三期文件。要试自己改过的文件，用下一条命令直接打印结果。

```sh
python3 scripts/replay_transit.py examples/transit-replay/week-1 examples/transit-replay/week-2 examples/transit-replay/week-3
```

## 一个班次可能少交了一站

第 1 周的班次 T1 有 3 条停靠记录。[漏站样例](../examples/transit-replay/missing-stop/stop_times.txt)从它的副本中去掉第 2 站，剩下的两个站点仍然能在站点表中找到。解压后运行 `python3 scripts/test_csv_counts.py` 可核对外键仍然全部匹配，并查看按班次统计的减少提醒。[阈值与完整性检查](CSV-COUNTS.md) · [0.30.2 两期计数历史结果](https://github.com/Kleinrat/MoonFriction/releases/download/v0.30.2/MoonFriction-0.30.2-csv-counts-evidence.json)

## 五期公开数据

选取 2025 年 1 月的全部五个周五；每期使用 MBTA 官方历史目录中有效区间覆盖该日的归档。一个归档可能覆盖多天，历史数据也可能包含运营方后来补入的修改。清单记录抽样日、实际有效区间、发布方的版本标识、下载地址和 SHA-256。[档案选取清单](benchmarks/transit-replay-manifest.json) · [MBTA 历史档案说明](https://github.com/mbta/gtfs-documentation/blob/master/reference/gtfs-archive.md) · [数据使用条款](https://github.com/mbta/gtfs-documentation/blob/master/developers-license-agreement.pdf)

本机五期共扫描 **8,310,268 条**停靠记录。两种索引对每份原档均报告 0 个失效站点引用，与 SQL 逐行一致。

| 抽样日 | 停靠记录 | 站点新增 / 移除 / 保留编号但属性变动 | 原档失效引用 | 准备索引毫秒，沿用 / 重建 |
|---|---:|---|---:|---:|
| 1 月 3 日 | 1,641,764 | 首次建表 | 0 | 127 / 126 |
| 1 月 10 日 | 1,646,031 | 0 / 5 / 0 | 0 | 101 / 126 |
| 1 月 17 日 | 1,676,839 | 0 / 0 / 3 | 0 | 101 / 126 |
| 1 月 24 日 | 1,677,374 | 18 / 1 / 0 | 0 | 101 / 123 |
| 1 月 31 日 | 1,668,260 | 0 / 0 / 2 | 0 | 101 / 122 |

1 月 10 日和 24 日的独立测试文件分别引用已撤销的 `15795` 和 `8973`，沿用索引和重建索引都检出了错误。1 月 17 日和 31 日只改变了部分站点属性，站点编号集合相同。五个站点文件的内容各不相同，四次更新都要重新读取本期站点表，更新只改写有差异的键。每次校验仍需扫描当期所有停靠记录。准备索引的单次观测受磁盘缓存和约 20 毫秒的进程退出轮询间隔影响，不足以推出稳定的加速比例。

## 完整复跑

在已解压的复验包内可直接执行。若使用 Git 仓库源码，先在项目根目录执行 `moon update` 和 `sh scripts/build.sh`。下载约 70 MiB，运行还需要解压两张表、暂存 SQLite 数据库的磁盘空间。缓存已存在时，下载器先核对指纹。以下命令适用于 bash/zsh。

```sh
python3 scripts/fetch_transit_replay.py --cache work/transit-replay
python3 scripts/replay_transit.py work/transit-replay/202501{03,10,17,24,31}.zip > replay.json
python3 scripts/compare_transit_replay.py docs/benchmarks/transit-replay-0.28.0.json replay.json
```

每一期都用三种方式回答同一个问题。

1. **沿用索引。** 第一期用 MoonFriction 建索引。后续保留上期索引、执行更新，再扫描本期全部停靠记录。如果站点表头变化，回放器为这一期重新建索引，并在报告中标明。
2. **全量重建。** 每期从相同原始表重新创建一个空索引，再校验相同的停靠记录。两条路径逐期轮换先后顺序。
3. **独立 SQL。** 用 Python 标准库读取原档，再由 SQLite 用 `NOT EXISTS` 找出未知站点。逐条比对错误数量、字段、逻辑行和物理行范围；报告保留错误样例及完整预期错误集合的摘要。[回放实现与 SQL](../scripts/replay_transit.py)

此外，每期单独创建一份名为 `probe.txt` 的单记录文件。若上期有车站被撤销，就选取其中一个编号；否则生成确定不在站点表中的测试编号。这是对校验器的受控测试，单列报告，原始档案保留原样。

JSON 的 `ms` 和 `peak_rss_mib` 是单次 Node 子进程的耗时与峰值常驻内存。索引准备、原档扫描和主动测试分别计量；准备时间含进程启动，不含下载、解压和独立 SQL。macOS、Linux 用 wait4 记录 RSS，其他不支持的平台记为空。比较器只核对可重复的结果，运行时间和内存随机器变化。[0.28.0 本机基准](benchmarks/transit-replay-0.28.0.json) · [0.30.2 Linux 历史结果](https://github.com/Kleinrat/MoonFriction/releases/download/v0.30.2/MoonFriction-0.30.2-transit-replay-linux.json) · [GitHub 完整回放与 Linux 报告](https://github.com/Kleinrat/MoonFriction/actions/workflows/transit-replay.yml)
