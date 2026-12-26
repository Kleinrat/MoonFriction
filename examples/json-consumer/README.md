# JSON batch input consumer

This example validates JSON rows against a standalone Table Schema without
creating a Data Package. It shows array rows, object rows with a different key
order, and the explicit `extra-property` diagnostic.

`scripts/test_embedding.py` compiles this example as a separate MoonBit
consumer together with `examples/standalone-consumer`.

依赖版本与接入方式见[稳定 API](../../docs/STABLE-API.md)。在仓库根目录执行
`python3 scripts/test_embedding.py` 可验证本地代码。加 `--published` 可验证
`moon.mod` 对应的 Mooncakes 发布版。
