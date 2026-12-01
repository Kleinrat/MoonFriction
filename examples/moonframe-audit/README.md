# 用 MoonFrame 复核 IANA 对账清单

这个独立模块使用 Mooncakes 上的 MoonFrame 0.9.0 读取 MoonFriction 命令行导出的问题 CSV。输入是仓库附带的 IANA tzdb 2025b 国家代码和时区归属表。MoonFrame 按问题分类计数，再筛选未被引用的台账编号，取出原始编号和对应的 CSV 起止行。[MoonFrame 0.9.0](https://mooncakes.io/docs/ihb2032/MoonFrame@0.9.0) · [IANA 输入来源](../iana-tzdb/README.md)

在仓库根目录运行，需要 MoonBit、原生编译环境、Node.js 和 Python 3。首次运行会从 Mooncakes 获取依赖。

```sh
sh scripts/build.sh
python3 examples/moonframe-audit/run.py
```

预期只有“尚无明细引用的台账编号”一类，共两条。BV 位于国家表第 35 行，HM 位于第 97 行。示例核对每条记录的原始编号、所属表和起止行，任一值不符就返回失败。脚本在临时目录中直接传递导出的字节，包括 UTF-8 BOM 和 CSV 内嵌的 JSON 引号。示例模块独立于 MoonFriction 主模块的依赖。
