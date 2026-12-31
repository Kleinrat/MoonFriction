# 独立日期消费者

把本目录的 `moon.mod`、`moon.pkg`、`main.mbt` 复制到工作区以外的空目录。
该程序只使用 `Kleinrat/frictionless/src/core` 的公开 API。安装 MoonBit
1.0.0-rc3 或更高版本和 Node.js 后，在该目录运行。

```sh
moon update
moon tree
moon run . --target js
```

也可以在 MoonFriction 仓库根目录使用 Python 3.12 脚本。第一条命令把本地核心库和
消费者复制到临时工作区。第二条只复制消费者，要求依赖来自 Mooncakes 且版本为
0.46.0。两种模式都核对依赖图和实际安装的模块清单，再以 `--frozen` 执行。

```sh
python scripts/test_date_consumer.py
python scripts/test_date_consumer.py --published
```

默认运行 JS、Wasm-GC、Native。Native 需要本机 C 编译器，在 Windows 上使用
Visual Studio 开发者终端。加 `--target js` 可以只运行 JS。脚本每次新建项目目录，
沿用当前 SDK 的注册表缓存。要检查首次下载，请在全新 SDK 下先执行 `moon update`。

程序分别按 `Frictionless5`、`Reference5` 读取七组数据。每组第一行核对
`TemporalValue`，第二、三行必须在 `day` 字段报告 `type`。每个后端输出七行，
任一断言失败都会以非零状态结束。

| 输入类别 | 第一行应得到的日期 | 额外检查 |
| --- | --- | --- |
| É / é、ГОД / год、ß / ẞ、Ö / ö | 2024-02-29 | 不接受非法闰日、去重音、替换字母或将 ß 展开成 SS |
| `%U` 读取 `05` | 1900-01-01 | 第一行恰有一次 `date-week-ambiguous` |
| `%G-W%V-%u %W` 读取 `2024-W09-4 11` | 1900-03-15 | 第一行恰有一次 `date-week-ambiguous` |
| `%Y-%m-%e` 读取 `2024-02- 9` | 2024-02-09 | 仅验证 C 风格日期的读取 |

两个 1900 年日期展示参考解析器的歧义处理。应用可以在导入时检查告警，
也可以使用 `StrictV1`。本例核对该策略在模式解析时对这两种周格式均返回
`unsupported`。示例由项目维护，用于复验库的外部调用方式。
