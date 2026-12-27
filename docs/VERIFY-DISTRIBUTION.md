# 复验公开发行包

`scripts/verify_distribution.py` 先比较 Git 标签、GitHub 源码附件、Mooncakes 压缩包和实际安装目录。全部内容一致后，再从同版 GitHub 附件取出原生程序和离线 JS，分别校验同一批数据。成功会向标准输出写一份 JSON，检查失败则返回非零退出码，错误信息带渠道名或样例名。

## 从公开版本开始

在包含目标标签的 Git 仓库根目录操作。使用 Python 3.12、Node.js 24 和 Git。在线模式还需要 curl 及 MoonBit 工具链。原生包支持 Linux x64、macOS arm64 和 Windows x64。以下命令使用 POSIX shell。

```sh
python3.12 -m venv .venv-reference
. .venv-reference/bin/activate
python -m pip install -r scripts/requirements-reference.txt
git fetch origin --tags
python scripts/verify_distribution.py --download > distribution.json
```

默认版本来自仓库根目录的 `moon.mod`。用 `--version` 可以选其他已发布版本。这条命令下载对应的 SHA256SUMS.txt、源码 ZIP、当前平台的原生 ZIP 和 transit-replay ZIP。随后在临时目录执行 `moon update`、`moon add`、`moon check`，会更新本机的注册表缓存。已安装该版本时可加 `--installed` 指向模块目录，跳过这三个命令。

程序会执行下载的二进制和 JS。请使用可信发行来源。清单和附件来自同一发布页，只校验它们是否一致。若要固定版本和清单，可用独立保存的完整提交号和清单 SHA-256。以下示例在新版仓库中复验 0.45.0。

```sh
python scripts/verify_distribution.py --download --version 0.45.0 \
  --commit 1128fbe2a2f7cef30bcb9d08ef6e268c87d2c0d1 \
  --checksums-sha256 54d0d43576796c8525dee4a5aeddb890706c744d1ff183a7e7f59cb0f09923ac
```

## 使用本地附件离线复验

把发布页的四件附件放在同一目录，保留原文件名。源码应选 `MoonFriction-<版本>-source.zip`，GitHub 自动生成的源码快照目录结构不同。另准备一个已运行 `moon add Kleinrat/frictionless@<版本>` 和 `moon check --target js` 的独立消费者目录。下面假设它们分别位于 `../assets` 和 `../consumer`。

```sh
registry="${MOON_HOME:-$HOME/.moon}/registry"
python scripts/verify_distribution.py --assets ../assets --version 0.45.0 \
  --installed ../consumer/.mooncakes/Kleinrat/frictionless \
  --registry-zip "$registry/cache/Kleinrat/frictionless/0.45.0.zip" \
  --registry-index "$registry/index/user/Kleinrat/frictionless.index"
```

若缓存与安装使用相同的 `MOON_HOME`，最后两项可以省略。`--registry-index` 也接受单条索引记录的 JSON。脚本要求版本准确、未撤回、许可为 MIT、缓存 ZIP 的 SHA-256 与索引一致。所有 ZIP 和安装文件保持原状。Git 端始终读取标签对象，工作区的本地改动不参与内容比对。

| 检查 | 通过条件 |
| --- | --- |
| 来源 | Git 排除 `.github/`、`.gitignore`、`.moonignore` 和 `.gitattributes` 后，其余路径集合与三份副本相同，逐文件字节与 Git 对象一致。权限差异独立列在 `mode_differences`。 |
| 原生与 Node | 78 份描述符分别经过内存和外存校验，共 312 次。检查行数、退出码、错误分类、出错分片，以及重复主键首次和再次出现的物理位置。 |
| 反向导出 | 34 次 Node 导出。成功时检查 CSV 原始字节和描述符内容，并用 Frictionless 5.21.0 读回实际值。非法输入须拒绝且不留下导出目录。 |
| 单字节读取 | 60 次 Node 外存校验。仅在该子进程注入读取限制，逐块检查实际长度。成功或重复主键时要求读完全部字节。另有部分非法描述符在打开数据文件前就被拒绝。 |

UTF-16 大小端签名与显式声明冲突时，某些样本在参考工具中能通过但会丢行。本项目要求拒绝并指明对应分片。其他输入包括跨分片重复主键、跨缓冲区的字符、截断编码、带中文分隔符的 CSV、嵌套方言和显式 v2 声明。用例由 `scripts/distribution_cases.py` 生成，检查逻辑在 `scripts/distribution_exchange.py`。

0.45.0 的历史样本应有 942 个文件，`scripts/infer.mjs` 在源码附件中为 0644，在 Git 和 Mooncakes 中为 0755。其他版本按标签计算文件数。比较同一环境、同一模式下的 `exchange.results_sha256` 可发现逐次报告的变化。原生程序与编译后 JS 的摘要另列，行为一致不能证明构建产物逐字节一致。

## 发布前跑缩减测试

先用 `moon build src/api --release --target js` 构建当前 JS，令 `MF_BIN` 指向同版本已解压的原生程序。运行以下命令。

```sh
python scripts/test_verify_distribution.py
python scripts/verify_distribution.py --binary "$MF_BIN" --quick
```

第一条命令只在临时目录内构造内容篡改、额外文件、重复条目、非法路径和错误索引。第二条从 11 个类别各取一个描述符，跑四条路径、5 次反向导出、9 次单字节读取。去掉 `--quick` 可跑全量。该模式输出 `mode=candidate`、`channels=null`，只检查给定程序和本地构建的 JS。发布后仍需用公开包模式确认交付内容。
