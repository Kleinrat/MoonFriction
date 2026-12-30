# CSV 试用与反馈

[打开试验台](https://kleinrat.github.io/MoonFriction/)。首次使用可先点「运行时区样例」，看一条规则如何影响 312 条记录。要试自己的表，选择带表头、用逗号分隔的 UTF-8 CSV（最多 1 MiB），选一个字段和一条规则，再点「比较新旧规则」。网页在当前设备上运行 MoonBit 编译出的校验器。下载 [0.45.9 离线 HTML](https://github.com/Kleinrat/MoonFriction/releases/download/v0.45.9/MoonFriction-0.45.9-trial.html)，也可以断网打开。

在[两期条数](https://kleinrat.github.io/MoonFriction/#counts)点「试用门店缺失与关联诊断」，查看两条缺失流水和订单 A。展开「进一步诊断」可改用自己的记录编号、分组与关联表。[如何判断缺失与移组](CSV-DIAGNOSIS.md)

**想请同学帮忙试用时，可以转发这段话：**

> 可以帮我试一下这个 CSV 小工具吗？挑一张你熟悉的表，例如带编号的借用记录，先想想哪个字段应该必填或不能重复，再运行一次比较。告诉我结果和你预想的一不一样，以及哪一步最难懂就行。文件留在你自己的浏览器里。 https://kleinrat.github.io/MoonFriction/

试用后可点「下载试用记录」。文件包括版本、比较方向、规则种类和汇总数，可以自行补充预期与处理决定。愿意公开反馈的试用者可使用 [GitHub 反馈表](https://github.com/Kleinrat/MoonFriction/issues/new?template=trial.yml)，也可私下把体验告诉邀请人。无需提供 CSV。网页支持必填、唯一和文本长度规则，完整的表结构和跨表外键请用库或 CLI。

## 模拟试用记录 · 2026-12-01

执行者为项目开发助手。以下观察来自浏览器操作和自动化复测；外部使用者的体验需由本人另行提供。

| 试用任务 | 观察与改动 | 复测结果 |
| --- | --- | --- |
| 打开链接，查看时区样例，再交换新旧规则 | 原界面出现“恢复通过”和“超过字符上限”，没有写清是哪一版规则。表里只有行号，看不到对应数据。增加拒绝方说明及按需展开的原行。 | 正向 34 条新增失败，反向 34 条恢复通过。可展开第 3 行看到 Asia/Dubai 对应多个国家代码。 |
| 模拟借用记录维护者检查编号是否重复 | 合成 CSV 有三条记录，编号依次为 001、002、001，第一条备注跨两行。用“借阅编号 / 值不能重复”检查；同时核对下载后的字段类型。 | 一条新增失败。第 5 行的 001 首次出现在第 2–3 行。点「查看原行」可同时核对两条记录。交换后，同一条记录显示“旧规则拒绝，新规则通过”。下载规则保留字符串类型和唯一约束。 |
| 把结果交还维护者 | 下载试用记录后检查其中是否带出原始内容。随后切换规则、选择无效编码的文件，再重新运行样例。 | 记录仅含试用概要和空白反馈栏，不含文件名、列名或值。更改输入时清除旧报告，错误可恢复。 |

在 Chrome 中以 390 像素宽度复测。分别从 HTTP 页面和断网状态下的本地 HTML 运行；测试会拦截并检查额外 HTTP 请求。数据从浏览器文件选择器进入内存，页面策略禁止向服务器发起数据连接。自选表取前 100 条推断基础类型，再把选定的规则应用到全表。

## 从源码复验试验台

准备 MoonBit（建议使用 `moonc 1.0.0-rc3`）、Node.js 24、npm、Python 3.9+ 和 Chrome。在源码根目录运行以下命令。首次安装依赖需要联网。

```sh
moon update
npm ci --prefix tests/browser --ignore-scripts --no-audit --no-fund
sh scripts/build.sh
python3 scripts/build_trial.py
node tests/browser/trial.mjs
```

构建结果是 `work/trial/index.html`，内含 MoonBit 核心、样例、许可证和界面。可以直接在浏览器中打开这个文件。[浏览器回归脚本](../tests/browser/trial.mjs) · [影响分析的独立数据对照](SCHEMA-IMPACT.md)

## 两表对账试用

[打开两表对账](https://kleinrat.github.io/MoonFriction/#reconcile)，点「试用设备借用样例」。四条借用记录中，一条唯一匹配，另外三条分别为空编号、未知编号和重号。展开重号可跳读设备台账的两处行号。换成自己的 CSV 时，分别选择台账与明细，再指定对应列。需要多个字段共同确定一个编号时，可勾选「按两列组合匹配」。

「下载全部问题 CSV」可以交给维护者逐行处理。「下载 JSON 摘要」保留列名、比较方式、计数和每类前 5 个样本，两种文件都在本机生成。设备借用数据为合成样例。[比对方法与边界](RECONCILIATION.md)

## 两期记录数试用

[打开两期条数检查](https://kleinrat.github.io/MoonFriction/#counts)，点「运行公交缺站样例」。上期有 3 条 T1 停站记录，本期有 2 条，结果表会列出 T1 少了 1 条。把「至少减少几条」调到 2 后再比较，同一份数据会显示没有编号达到阈值。

点「运行门店样例」可以试两列分组。两期各有 6 条，商品 `001` 在北店从 3 条降到 1 条。勾选「同时查看增加和未达阈值的变化」就能看到南店从 1 条增至 3 条。清空第二列再比较，两家合计仍是 4 条。这个例子可以帮助判断应选哪几列。[样例文件](../examples/store-counts)

检查自己的导出时，选择上期、本期两份 CSV，填写业务编号列，需要细分时再选第二列，点「按编号比较条数」。两期按同名列匹配，列序可以不同。更换文件后，若已选列缺失，请重新选择或手动清空第二列。每份最多 1 MiB，编号按原文匹配。结果显示上期和本期的总条数，并列出最多 20 个达到阈值的编号。「下载完整结果 JSON」包含全部提醒和其他有变化的编号。分组编号为空或文件不完整时，页面显示原因，需修正后重新比较。文件超过网页上限或需要三列及以上分组时，可使用 `csv counts` 命令。

## 复验浏览器上的操作

在全新源码根目录准备 MoonBit、Node.js 24、npm 和 Python 3.9+。先用 npm 安装 Papa Parse 和 Playwright Core。奥地利赛果和历史更正两个页面使用[随源码提供的 SQLite 构建](../third_party/sql.js/README.md)，构建网页无需安装 Emscripten。首次安装浏览器需要联网。

以下命令适用于 Ubuntu，使用 WebKit 和 Firefox。macOS 可去掉 `--with-deps`。若要在 Mac 上复验 WebKit 和本机 Chrome，将安装命令末尾改为 `install webkit`，并将循环首行改为 `for engine in webkit chrome; do`。

```sh
(
  set -e
  moon update
  npm ci --prefix tests/browser --ignore-scripts --no-audit --no-fund
  sh scripts/build.sh
  python3 scripts/build_trial.py
  python3 scripts/build_austria_replay.py
  python3 scripts/build_corrections.py
  node tests/browser/node_modules/playwright-core/cli.js install --with-deps webkit firefox
  for engine in webkit firefox; do
    MF_BROWSER="$engine" node tests/browser/trial.mjs
    MF_BROWSER="$engine" node tests/browser/austria.mjs
    MF_BROWSER="$engine" node tests/browser/corrections.mjs
  done
)
```

每个引擎都应通过三个页面的检查。试验台和历史更正页分别从本地 HTTP 和文件入口运行，历史更正页核对 7 组公开更正和 1 组合成时刻表，共 24 次比较。奥地利赛果页使用本地 HTTP，核对补回的 11 场比赛和 4 个地点，并拒绝被替换的快照。该页默认从固定的上游提交读取原表。临时网络错误或服务器异常时会重试一次，摘要不匹配时直接停止。CI 在临时目录用 `python3 scripts/benchmark_public.py --prepare-only --download --cache DIR` 检查两份文件，浏览器再验证一次摘要，并模拟首次 HTTP 503、断网、错选和恢复。离线测试可用 `node tests/browser/austria.mjs --cache DIR`，见[缓存准备](../examples/austria-correction/README.md)。

不指定 `MF_BROWSER` 时使用本机 Chrome。WebKit 设置浏览器离线时连本地文件也会拒绝，因此本地页面检查改用拦截 HTTP 和 HTTPS 请求来隔离网络。桌面浏览器引擎和移动视口的结果只覆盖这些实验条件，不能替代真机测试。
