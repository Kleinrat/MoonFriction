# MoonFriction 1.0 的调用与升级

## 获取 1.0.0

GitHub 提供固定标签和离线发行包。发行时 Mooncakes 服务端返回 HTTP 403，表示暂未开放主版本大于零的发布。该注册表上现有版本为 0.28.0。[GitHub Release](https://github.com/Kleinrat/MoonFriction/releases/tag/v1.0.0) · [MoonBit 官方模块版本说明](https://docs.moonbitlang.com/en/stable/toolchain/moon/module.html#name)

假设项目目录为 `app/`，其中已有 `moon.mod`。在它的父目录执行：

```sh
git clone --depth 1 --branch v1.0.0 https://github.com/Kleinrat/MoonFriction.git
moon work init app MoonFriction
```

父目录已有 `moon.work` 时用 `moon work use MoonFriction` 添加库，并确认 `app` 也是成员。在 `app/moon.mod` 的模块依赖 `import { ... }` 中加入 `"Kleinrat/frictionless@1.0.0"`。运行 `moon -C app tree` 可查看依赖解析到本地标签检出的目录。首次构建需要访问 Mooncakes 获取第三方依赖。[MoonBit 工作区说明](https://docs.moonbitlang.com/en/latest/toolchain/moon/workspace.html)

## 第一次检查一张表

在调用包的 `moon.pkg` 写入 `import { "Kleinrat/frictionless" }`。根包接受两个字符串，分别是 Table Schema JSON 和已经解码的 CSV 文本。可用可选参数 `resource="stock"` 指定数据源名称。[完整示例](../examples/check-csv/main.mbt) · [根包接口](../pkg.generated.mbti)

```moonbit
let schema = "{\"fields\":[{\"name\":\"sku\",\"type\":\"string\"}],\"primaryKey\":\"sku\"}"
let findings = @frictionless.check_csv(schema, "sku\n001\n1\n001\n", resource="stock")
```

这个输入有三个数据行。前两行的文本编号不同，第三行与第一行重复，返回一条诊断，`code` 为 `primary-key-duplicate`，`row` 为 3，`field` 为 `sku`。空数组表示规则和数据均通过。无效描述符优先返回规则诊断，引号不完整的 CSV 返回 `csv`。逻辑数据行从 1 开始，资料级错误可用 0。含换行的记录可能横跨多个物理行，需要文件行范围时使用流式 CLI 或 Action。

根包采用默认逗号方言，在内存中解析一张表。需要自定义方言、流式读入或跨表外键时，请使用 [高级 MoonBit API](../src/core/pkg.generated.mbti) 或对应 [命令行入口](../README.md)。格式规范的验证范围和已知差异由 [兼容性记录](COMPATIBILITY.md) 和 [符合性实测](CONFORMANCE.md) 逐项说明。

## 从 0.28.0 升级

1. 按上节将 1.0 标签源码加入工作区，在模块依赖中把版本改为 `1.0.0`，然后运行原有构建和测试。`Kleinrat/frictionless/src/core` 继续提供原调用入口。
2. 现有 CI 可以把 Action 的版本更新为 `Kleinrat/MoonFriction@v1.0.0`，继续传入 `csv`、`schema` 和可选的 `dialect`。希望固定精确源码时可以使用该标签对应的完整提交号。[Action 用例](ROW-RULES-CI.md)
3. 0.28.0 创建的索引可以用 `index verify` 检查，并在相同数据契约下继续 `validate` 和 `update`。目标规则发生变化时，按索引命令给出的提示重新建立。[索引契约与更早版本的迁移](INDEX-SNAPSHOTS.md)

1.0 同时修复了独立文件中的 CSV 方言引用。0.28.0 可用 `validate` 读取这类包，却可能在 `inspect` 或显式传入 JSON 数据的 `validate-json` 中误报；升级后这三个入口都能读取它。

## 1.x 的兼容约定

保留已文档化的根包和高级库调用方式、Action 输入，以及已文档化的 CLI 命令、退出码和机器可读字段语义。调用方按错误码和结构化字段作判断，容许新增可选输出字段；面向读者的消息文字可以修订。修复误报或漏报时，会在更新日志中说明对验证结果的影响。需要调用方修改原有源代码或改变已有字段含义的变更，安排到下一个主版本。宿主内部脚本、编译产物符号和 SQLite 内部表结构由实现维护。

## 如何复验

- 固定编译器生成公开接口，与提交的接口清单比较。根包样例和测试分别覆盖重复主键、前导零、无效描述符和破损 CSV。
- `python3 scripts/test_embedding.py --upgrade-from 0.28.0` 将同一组历史消费者程序分别连到已发布的旧包和当前候选版，再检查实际运行结果。需要 MoonBit 工具链和 Mooncakes 网络访问。
- 用 0.28.0 的 CLI 建立一个真实索引，1.0 直接读入。新增订单后应在 CSV 第 4 行报告缺失外键；补齐商品并更新旧索引后，三条订单应与重建索引的结果一致。[复验脚本](../scripts/test_stable_snapshot.py)
