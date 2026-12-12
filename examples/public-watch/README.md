# OurAirports 离线样本

三个压缩 CSV 分别取自 2026 年 12 月 10、11、12 日公开的 [OurAirports 机场目录](https://ourairports.com/data/)。保留 `iso_region` 等于 `US-AR` 或 `UZ-QR` 的所有记录、全部 19 列和原始顺序。选择这两个地区是为了在小样本中复查小型机场数量不变、组内编号发生变化的实例。样本不代表全量分布。

文件用 Python 的 `csv.reader` 读入，由 `csv.writer` 以 UTF-8、最少引号和 LF 换行写出，再用 gzip 压缩。切片行号与完整文件不同。[来源清单](sources.json)中的 `sha256` 属于上游完整 CSV，`sample_sha256` 属于解压后的切片。上游按公共领域发布，保留[原许可证](DATA-LICENSE)。

在仓库根目录构建后运行下面两条命令。第二条会从锁定的完整目录重新筛选，校验切片摘要，首次需要联网。

```sh
python3 scripts/public_watch.py --sample --output work/regional-sample
python3 scripts/public_watch.py --pinned --output work/regional-verification
```

[全量实测、每日监测与故障排查](../../docs/PUBLIC-WATCH.md)
