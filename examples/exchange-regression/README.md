# 从其他工具来的包能否直接读取

这份[固定输入](cases.json)保留了 89 个在兼容性调查中选定的正反例，覆盖数字、时间、地理、字符串、相对路径和约束。它们有意集中在边界，多个例子可触发同一缺陷，不能据此估计一般数据的错误率。

## 运行

在 POSIX 系统的仓库根目录运行，使用 Python 3.9 至 3.12 的独立虚拟环境。文件名中有冒号，Windows 用户可在 WSL 的 Linux 文件系统中复验。

```sh
moon update
sh scripts/build.sh
python -m pip install -r scripts/requirements-reference.txt
python scripts/replay_exchange.py
python scripts/test_sharded_exchange.py
python scripts/test_temporal_exchange.py
python scripts/test_numeric_exchange.py
python scripts/test_geo_exchange.py
```

[回放程序](../../scripts/replay_exchange.py)每次在空目录里重新构造 CSV 和包描述符。78 个输入用 Python Frictionless 5.21.0 实时判定，另外 11 个输入含有冲突的 GeoJSON 定义成员。Frictionless 接受了它们，[RFC 7946 §7.1](https://www.rfc-editor.org/rfc/rfc7946#section-7.1) 明确禁止。每项都核对退出码与判定，错误数据不得在描述符阶段被拦下冒充行级失败。部分样例还规定诊断类别和行号。

## 复现 0.38.0 的问题

已有[性能实验的历史源码](../../docs/SAME-TASK.md#两版对账对照)时可跳过前两行。

```sh
git clone --depth 1 --branch v0.38.0 https://github.com/Kleinrat/MoonFriction.git work/baseline-038
(cd work/baseline-038 && moon update && sh scripts/build.sh)
python scripts/replay_exchange.py --baseline-cli work/baseline-038/scripts/cli.mjs > work/exchange.json
diff -u docs/benchmarks/exchange-regression-0.39.0.json work/exchange.json
```

[逐项结果](../../docs/benchmarks/exchange-regression-0.39.0.json)记录旧版 22 项误拒、12 项误收、15 项诊断不符。0.39.0 在相同检查下没有差异。复验脚本对当前版本产生差异时退出 1。

| 交付输入 | 判据 | 对应测试 |
| --- | --- | --- |
| `.5`、`5.`、带单位的整数上下限与等值重复 | [XML decimal](https://www.w3.org/TR/xmlschema-2/#decimal) 词法、Frictionless 和 Python Decimal。扩展指数写法单独核对 | [数值交换](../../scripts/test_numeric_exchange.py)和[XML 对照](../../docs/CONFORMANCE.md) |
| `%Y年%m月`、全角年份、带时区的时刻 | Python strptime、Frictionless、固定日期上的整数微秒比较。自定义格式省略的分量从 1900 年 1 月 1 日零时补齐 | [日期交换](../../scripts/test_temporal_exchange.py) |
| 经度 `180.00000000000000001`、嵌套 GeoJSON | 精确十进制范围与 RFC。普通扩展字段和属性值必须保留 | [地理边界](../../scripts/test_geo_exchange.py) |
| 副本分布在含中文、空格、点段和冒号的两个分片中 | [包内相对路径](https://specs.frictionlessdata.io/data-resource/#url-or-path)及外置方言、外置规则。有效输入导出后由两套工具重读，重复的闰日须返回两片的物理行 | [多分片交换](../../scripts/test_sharded_exchange.py) |

各专项测试与 89 项语料有交集，不能相加当作独立覆盖数。地理专项中，10 个数组或对象的精度边界和 57 个 GeoJSON 例子的参考工具行为与独立判据不一致。测试单独记录这些差异。未验证所有时区、地区语言、Unicode 版本或 GeoJSON 语义。详见[支持范围](../../docs/COMPATIBILITY.md)。
