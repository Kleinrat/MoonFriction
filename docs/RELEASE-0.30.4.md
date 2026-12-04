# MoonFriction 0.30.4

包内路径的导入与导出共用 MoonBit 校验规则。资源、分片、外置 schema 和 dialect 的路径经过隐藏目录时会报错。普通点文件和当前目录段 `./` 可以使用。POSIX 系统可以导入并原样导出 `data/events:2024.csv`。Windows 读取这类文件时会提示宿主文件名限制。

日期约束回归以 Python 的日历运算核对闰日、上下限和越界值。Frictionless 5.21.0 在自定义日期格式搭配 ISO 边界时会抛异常。可运行以下命令复核本次改动。

```sh
sh scripts/build.sh
python3 scripts/test_path_policy.py --reference
python3 scripts/test_reference.py
python3 scripts/conformance.py --check
```

参考工具版本见 [requirements-reference.txt](../scripts/requirements-reference.txt)。版本标签会触发全量外部校验、固定 MBTA 数据回放及 Windows 测试。JS 导出列表保留旧工具链所需的写法，其链接器仍会打印弃用提示。[兼容性报告](CONFORMANCE.md) · [物资借用示例](INTEGRATION-ASSET-LOANS.md)
