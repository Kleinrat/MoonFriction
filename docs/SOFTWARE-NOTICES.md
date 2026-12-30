# 软件来源与再分发说明

MoonFriction 原创代码按 [MIT](../LICENSE) 授权，版权所有者为 Kleinrat（2026）。[OSI 认可的 MIT 文本](https://opensource.org/license/mit)要求分发副本或实质部分时保留版权和许可声明。各上游组件继续适用各自的条款。示例、历史数据和测试资产另见[数据来源](DATA-SOURCES.md)。

## 编译进程序或随发行包交付的组件

| 组件和来源 | 使用位置 | 再分发时保留的内容 |
| --- | --- | --- |
| [MoonBit 标准库](https://github.com/moonbitlang/core) 与工具链自带的 Native 运行时代码 | Action、原生 CLI 和编译生成的 JS。随库发布的 Action 使用 `1.0.0-rc3+59b6157b9` 构建 | [Apache-2.0](../action/notices/moonbit-core-LICENSE) 及 [NOTICE](../action/notices/moonbit-core-NOTICE) 全文，包括标准库所列的 fdlibm、V8、Go 等来源。运行时源文件及头文件另标有 Copyright 2026 International Digital Economy Academy |
| [NyaCSV 0.3.4](https://github.com/moonbit-community/NyaCSV) 和 [moonschema 0.2.0](https://github.com/moonbitstack/moonschema) | [库依赖](../moon.mod)提供 CSV 解析和自定义描述符检查。编译器可按入口裁剪 | 两个 Mooncakes 版本的 LICENSE 字节相同。[Apache-2.0 全文](../third_party/NyaCSV-APACHE-2.0.txt)适用于两者。moonschema 源码标有 Copyright 2026 Leo Cheng |
| [md5 0.20.3](https://github.com/gmlewis/moonbit-md5)、[sha256 0.18.3](https://github.com/gmlewis/moonbit-sha256)、[base64 0.16.15](https://github.com/gmlewis/moonbit-base64) | [原生模块](../native/moon.mod)依赖前两项，二者都声明 base64 依赖。独立嵌入示例还使用 sha256 | 原生包保留三个模块各自的 Apache-2.0 文本。三个模块均注明 Go 来源，另附 [Go BSD 三条款许可](../third_party/go-LICENSE)，保留作者、条件、免责和不得借名背书条款 |
| [simdutf](https://github.com/simdutf/simdutf/blob/master/LICENSE-MIT) | MoonBit 原生运行时的 UTF 转换加速。目标平台所用对象可能不同 | 各平台原生包一律附 [simdutf MIT 声明](../third_party/simdutf-LICENSE)，来自工具链 `CREDITS.md` 所指的上游文本。工具链未给出独立 simdutf 版本号 |
| [Unicode Character Database 16.0.0](../third_party/unicode/README.md) | Unicode 属性、数字类别、日期文字大小写映射表和基于 CPython 3.12 内置 Unicode 15.0 字符判定生成的正则差量表 | 提供 [Unicode License v3](../third_party/unicode/LICENSE)，保留版权和许可说明 |
| [Node.js 24.x](https://github.com/nodejs/node/blob/v24.x/LICENSE) | 仅 Windows 离线 Node CLI 包附带运行时。原生 Windows CLI 单独发行 | `runtime/VERSION` 标明实际补丁版，`runtime/LICENSE` 保留该版 MIT 和 Node 分发的第三方条款，包括 OpenSSL、V8、ICU 等。其他宿主自行提供 Node |

MoonBit 库和原生程序共引用五个不同的 Mooncakes 依赖（不含 MoonFriction 自身和标准库），均未随对应版本提供额外的 NOTICE 文件。项目按原包编译，未直接修改这些模块的源文件。再分发 Apache-2.0 代码时应保留许可和适用的声明，修改上游文件还须标明变更。参见 [Apache-2.0 第 4 节](https://www.apache.org/licenses/LICENSE-2.0#redistribution)。

源码归档和 Mooncakes 包含 [Action 的生成文件及说明](../action/NOTICE.md)。原生 ZIP 在 `notices/` 下保存许可，Windows 离线 Node 包在 `third_party/` 和 `runtime/` 下保存许可，公交离线包保留 `third_party/` 及 `action/notices/`。这些包的依赖集合不同，额外附带某份声明并不说明已链接该组件。

## 浏览器对照工具

单文件试验台和更正复验页在页面内保留各自所需的许可。奥地利复验页在相同目录提供 `NOTICE.md` 和各许可文件。网页构建时按以下来源取用组件。

- [Papa Parse 5.5.3](https://registry.npmjs.org/papaparse/5.5.3) 按 [npm 锁文件](../tests/browser/package-lock.json)安装，用于独立读取 CSV，附 Matthew Holt 的 MIT 许可。
- [sql.js 1.13.0](https://github.com/sql-js/sql.js/tree/v1.13.0) 的 JS 接口按 MIT 授权，附 [LICENSE](../third_party/sql.js/LICENSE) 与 [AUTHORS](../third_party/sql.js/AUTHORS)，保留 Makefile 的致谢。[SQLite 3.49.1 核心](https://sqlite.org/copyright.html)由作者置于公有领域。
- 旧版使用的[上游构建](https://github.com/sql-js/sql.js/blob/v1.13.0/Makefile)还链接了 [Liam Healy 提交的历史扩展](https://www.sqlite.org/contrib/)，其独立再分发许可未能确认。从 0.45.9 开始，[重建脚本](../scripts/rebuild_browser_sqlite.py)只编译 sqlite3.c，移除扩展绑定、注册和导出，未引入 extension-functions.c 或其对象。详见[构建步骤、输入与成品摘要](../third_party/sql.js/README.md)。通用 CLI 包不附浏览器引擎。
- 另附 Emscripten 系统库的 [compiler-rt 许可和 LLVM 例外](../third_party/sql.js/compiler-rt-LICENSE)。[dlmalloc 的来源说明](https://github.com/emscripten-core/emscripten/blob/4.0.5/system/lib/dlmalloc.c#L51-L55)标明 Doug Lea 将原代码置于公有领域。
- [sql.js 发布环境](https://github.com/sql-js/sql.js/blob/v1.13.0/.devcontainer/Dockerfile)固定 Emscripten 4.0.5。保留该版 [Emscripten 及 Node 路径代码许可](../third_party/emscripten-LICENSE)和 [musl 版权及许可](../third_party/musl-COPYRIGHT)。上游原文见 [Emscripten LICENSE](https://github.com/emscripten-core/emscripten/blob/4.0.5/LICENSE) 和 [musl COPYRIGHT](https://github.com/emscripten-core/emscripten/blob/4.0.5/system/lib/libc/musl/COPYRIGHT)。Emscripten 文本仅整理行尾空白。

## 单独安装的测试、示例和构建工具

这些工具在开发机或 CI 中运行。发行包不附带其完整安装目录。下表列出直接调用的对照工具和独立示例依赖，未将测试环境的间接依赖算作库的运行时依赖。

| 用途 | 上游、许可和边界 |
| --- | --- |
| 格式规范和字段行为 | 按 [Frictionless v1 规范](https://specs.frictionlessdata.io/)独立实现。[Python Frictionless 5.21.0](https://github.com/frictionlessdata/frictionless-py/tree/c08fa29cb0708427ae65bb689ded8e2691078a82/frictionless/fields/__spec__) 为独立对照。脚本从已安装的 wheel 读取参数，仓库保留指纹、结果和回归用例。分享包含上游参数的详细报告时一并附 [Open Knowledge Foundation 2020 的 MIT 许可](../third_party/frictionless-LICENSE) |
| Python 交叉读写和验证 | [datapackage 1.15.4](https://pypi.org/project/datapackage/1.15.4/)、[tableschema 1.21.0](https://pypi.org/project/tableschema/1.21.0/)、[jsonschema](https://pypi.org/project/jsonschema/) 采用 MIT。[isodate](https://pypi.org/project/isodate/) 采用 BSD 许可。[python-dateutil](https://pypi.org/project/python-dateutil/) 按所安装版本的许可运行，4.0.0 标明 BSD-3-Clause。上述辅助库实际解析版本以测试环境为准 |
| 独立计算和外部消费 | [DuckDB 1.3.2](https://pypi.org/project/duckdb/1.3.2/)、[Polars 1.32.3](https://pypi.org/project/polars/1.32.3/)、[dictdiffer 0.9.0](https://pypi.org/project/dictdiffer/0.9.0/) 和 [sarif-tools 3.0.5](https://pypi.org/project/sarif-tools/3.0.5/) 为 MIT，[csv-diff 1.2](https://pypi.org/project/csv-diff/1.2/) 为 Apache-2.0。Python、Ruby CSV、SQLite、xmllint 和浏览器由运行环境提供 |
| 独立 MoonBit 示例 | [MoonFrame 0.9.0](https://github.com/ihb2032/MoonFrame) 与 [moonbitlang/x 0.5.6](https://github.com/moonbitlang/x) 的清单标注 Apache-2.0。[geofield 固定版本](https://github.com/2515050243qyf/moonbit-geofield/blob/d83841bde9228159e64236457804795f653446a4/LICENSE) 为 Apache-2.0，测试仅在临时目录适配读取接口，发布的是[自拟测站](../examples/producer/export.mbt.in)的导出结果。[MoonRainflow 输出和 Apache-2.0 许可](../examples/row-rules/NOTICE.md)随相应示例提供 |
| 浏览器和流水线 | [Playwright Core 1.58.2](https://registry.npmjs.org/playwright-core/1.58.2) 为 Apache-2.0。浏览器、MoonBit SDK、系统编译器及 GitHub Actions 的构建和发布工具只在构建或测试环境安装 |

## 核对发行文件

在对应版本源码中执行 `npm ci --prefix tests/browser --ignore-scripts`。用 `python3 scripts/test_package_notices.py --pages work/trial` 核对已构建网站。用 `python3 scripts/test_package_notices.py --assets RELEASE_DIR` 核对下载的 ZIP 和单文件 HTML。后者只读取文件。发布维护者在计算外部校验和前，使用 `python3 scripts/package_notices.py --assets RELEASE_DIR` 给设备样例、机场回执示例和质量复验三个独立压缩包补入适用声明，并同步质量复验包的内部清单。
