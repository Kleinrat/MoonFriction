# Standalone Table Schema consumer

This example imports only `Kleinrat/frictionless/src/core` and parses a Table
Schema directly, without creating a Data Package. It is compiled as a separate
workspace consumer by `scripts/test_embedding.py`.

```sh
moon add Kleinrat/frictionless
```

Use `@core.parse_table_schema` and `@core.validate_table_schema`; a schema with a
cross-table foreign key is accepted by the parser but `validate_table_schema`
reports `foreign-key-scope` because one table cannot resolve other resources.

依赖版本与接入方式见[稳定 API](../../docs/STABLE-API.md)。在仓库根目录执行
`python3 scripts/test_embedding.py` 可验证本地代码。加 `--published` 可验证
`moon.mod` 对应的 Mooncakes 发布版。
