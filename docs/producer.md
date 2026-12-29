# 接收 moonbit-geofield 导出的测站 CSV

接收方拿到一批测站数据，想在合并前发现误填的坐标。示例调用外部 MoonBit 库 [moonbit-geofield 的 `samples_to_csv_safe`](https://github.com/2515050243qyf/moonbit-geofield/blob/d83841bde9228159e64236457804795f653446a4/formats_extended.mbt#L278-L294) 导出[三条合成记录](../examples/producer/export.mbt.in)。[原始 CSV](../examples/producer/stations.csv) 的第一条站名包含逗号，第二条中文站名包含双引号和换行，跨文件第 3–4 行。

[接收规则](../examples/producer/stations.schema.json)要求五列都有值，站名作为主键，纬度在 −90 至 90 度之间，经度在 −180 至 180 度之间，海拔和观测值为数字。这些规则由接收方为本例制定。这里仅验证文件交换和报错位置，不评估测量精度。测试由 MoonFriction 项目独立运行，没有上游采用或背书的含义。

## 离线复验

在 MoonFriction 源码根目录运行，先将 `BIN` 设为解压后的 [0.45.5 原生程序](NATIVE-CLI.md)路径。第一条检查命令只需要原生程序。第二条还需要 Python 3.9+ 标准库和 Node.js 24，直接在临时检出目录运行本地 [Action 入口](../action/index.mjs)，无需 GitHub 令牌。

```sh
BIN=/path/to/moonfriction
"$BIN" validate-schema examples/producer/stations.schema.json examples/producer/stations.csv
python3 scripts/test_producer.py --binary "$BIN"
```

[复验脚本](../scripts/test_producer.py)先核对列名和顺序、类型、必填约束、经纬度范围和主键。随后只在临时副本中把第二条的经度 `118.75` 误填到纬度列，再恢复为 `32.25`。原生程序同时检查内存模式和 `--external` 模式。Action 以上一轮副本作基线，第一轮与原始副本比较。

| 当前副本 | 原生程序两种模式的退出码 | Action 退出码（`fail-on: new`） | Action 报告 |
| --- | ---: | ---: | --- |
| 初始导出 | 0 | 0 | 无错误 |
| 纬度误填 | 1 | 1 | `introduced=1`，错误注解 |
| 保留误填值 | 1 | 0 | `persistent=1`，警告注解 |
| 恢复原值 | 0 | 0 | `absent=1` |

两次误填检查都定位到 `maximum`、字段 `lat`、第 2 条数据、物理行 3–4。第三轮的 Action 仍报告 `errors=1`。只拦截新增问题时，检查通过也可能有旧问题。要拦截全部当前错误，可改用 `fail-on: any`。最后一轮的 `absent` 表示旧问题本轮未再出现，本例另用原始字节恢复文件。

## 在自己的仓库检查 PR

将[双检出模板](../examples/producer/check-changes.yml)复制到 `.github/workflows/check-changes.yml`，按仓库目录修改 `csv`、`baseline` 和 `schema`。待审 CSV 的路径从仓库根目录写起。旧 CSV 和规则文件须已存在于目标分支，两条路径都保留 `.moonfriction-base/` 前缀。

第一次检出默认从 GitHub 为这次 PR 生成的合并结果中读取待审 CSV。第二次按事件中的 `github.event.pull_request.base.sha` 检出目标分支的对应提交，用其中的规则检查两份 CSV。若使用自定义 CSV 方言，在 MoonFriction 步骤的 `with` 中加上 `dialect`，路径也要指向 `.moonfriction-base/` 下的方言文件。

同一 PR 连续推送时，只要目标分支的基线未变，第一次引入且仍保留的误填就会继续计为 `introduced`。上表第三轮的 `persistent` 来自本地脚本逐轮更新基线。

若 PR 首次新增 CSV，目标分支还没有这份旧文件，可用目标分支已有的规则单独检查新文件。省略 `baseline`，将 `fail-on` 改为 `any`，这样任一当前错误都会导致检查失败。保留 `new` 却缺少基线会报错。

## 从上游重新导出

[上游模块](https://github.com/2515050243qyf/moonbit-geofield/blob/d83841bde9228159e64236457804795f653446a4/moon.mod)标注版本 0.2.0，采用 [Apache-2.0](https://github.com/2515050243qyf/moonbit-geofield/blob/d83841bde9228159e64236457804795f653446a4/LICENSE)。脚本固定提交 `d83841bde9228159e64236457804795f653446a4`，只在临时目录中编译。仓库保留本例调用程序、输出和规则，不收录上游实现。

需额外安装带 wasm-gc 后端的 MoonBit 工具链。实测使用 `moon 0.1.20261126`、`moonc v1.0.0-rc1+3c0520448`。以下命令任选一条。第一条联网下载，第二条读取已缓存的[同一份源码归档](https://codeload.github.com/2515050243qyf/moonbit-geofield/legacy.tar.gz/d83841bde9228159e64236457804795f653446a4)。

```sh
python3 scripts/test_producer.py --binary "$BIN" --regenerate
python3 scripts/test_producer.py --binary "$BIN" --archive /path/to/geofield.tar.gz
```

脚本先校验归档 SHA-256，仅读取根包构建所需的源文件与清单。为适配上述工具链，在临时副本里把 `moon.pkg` 的 `core/strconv` 导入换为 `core/string`，把 `io.mbt` 和 `coefficients.mbt` 中的旧版 `@strconv.from_str` 分别换为 `@string.parse_double` 和 `@string.parse_int`。这两个输入解析器均未参与导出。CSV 写入和转义代码保持原样。脚本运行 `moon run --target wasm-gc --frozen` 导出，先逐字节对比输出，再复验上表四轮结果。校验失败时停止，不会覆盖仓库里的样本。

| 文件 | SHA-256 |
| --- | --- |
| 上游归档 | `1ced8feceb1e2102b476903157ddbd67721325e32e06e91e8c208760ca7d0dd5` |
| 导出 CSV（UTF-8、LF，135 字节） | `c0a886d1d50b00191576f88f1768c8801ec46c451c5d0ade4096fb366bfc5fe0` |
