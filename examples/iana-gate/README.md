# 先检查国家代码，再用 MoonFrame 统计时区

如果国家表少了 AD（安道尔），同时多了一条 AE（阿联酋），内连接仍会得到 423 条归属关系。安道尔却从统计中消失了，阿联酋的记录也被算了两次。这个独立的 Native MoonBit 示例在连接前用 MoonFriction 检查两张表，演示怎样拦下这类错误。

## 运行

在仓库根目录执行。需要 MoonBit、原生 C 编译环境和带 SQLite 的 Python 3。首次运行可能需要从 Mooncakes 下载依赖。

```sh
# 使用 Mooncakes 上的 Kleinrat/frictionless 0.41.0
python3 examples/iana-gate/run.py

# 使用本地模块，也可将点号换成解压后含 moon.mod 和 src 的目录
python3 examples/iana-gate/run.py --local .
```

两种方式都使用 [MoonFrame 0.9.0](https://mooncakes.io/docs/ihb2032/MoonFrame@0.9.0) 和 moonbitlang/x 0.5.6。脚本在临时目录创建 moon.work。指定本地模块时只复制其 moon.mod 与 src，编译、改动输入和运行检查都在临时目录完成。此示例由 MoonFriction 项目维护，用于复验两个库能否配合使用。

## 结果

输入来自仓库附带的 [IANA tzdb 2025b 国家表和时区归属表](../iana-tzdb/README.md)。下表三种错误均由脚本在副本中注入，原始数据通过检查。SQLite 独立读取相同 CSV，直接执行内连接，展示跳过检查后会得到的结果。

| 模拟改动 | SQLite 直接连接的关系数 | MoonFriction 检查结果 |
|---|---:|---|
| 删除 US | 394 | 29 条归属关系找不到国家代码 |
| 重复 US | 452 | 1 条国家主键重复 |
| 删除 AD 并重复 AE | 423 | 1 条外键错误和 1 条主键重复 |

[main.mbt](main.mbt) 只检查本次连接需要的两张表。国家代码为国家表主键，时区和国家代码组成归属表主键，归属表的国家代码还须引用国家表。这里没有核对第三张时区表。校验失败时，程序输出诊断 JSON 并以状态 1 退出。脚本核对错误代码、表名和记录序号。

校验通过后，程序把已经验证的文本单元直接交给 MoonFrame，按国家代码内连接，再按代码和名称计数。原始输入和恢复后的输入各有 423 条归属关系，覆盖 249 个国家或地区中的 247 个。BV 和 HM 没有对应归属记录，因此不会出现在内连接结果中。脚本逐组比较 MoonFrame 和 SQLite 输出的代码、名称和计数。另有一组合成输入验证文本编号 `001` 与 `1` 分别计为 1 条和 2 条。
