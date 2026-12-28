# 在 MoonBit 应用内核对一笔补录订单

仓库漏交了商品 `north / 001`，订单 102 的备注又跨了两行。这个独立模块从应用进程直接调用 `Kleinrat/frictionless/src/core`，验证订单位置、补录历史和索引恢复。示例由 MoonFriction 项目维护，订单和故障均为合成数据。

## 在干净目录复验

需要 MoonBit（`moonc 1.0.0-rc3` 或更高）、原生 C 编译环境与 Python 3。首次构建需要从 Mooncakes 下载依赖。在 MoonFriction 仓库根目录选择一条命令。

```sh
# 在临时工作区把本地库和消费方作为两个不同模块编译
python3 scripts/test_embedded_audit.py --local .

# 安装并核实注册表的 Kleinrat/frictionless 0.45.2
python3 scripts/test_embedded_audit.py --registry
```

脚本把消费方编译为原生程序，在空目录中清空 `PATH` 后直接运行。应用无需安装 MoonFriction CLI。Python 用 `csv.reader.line_num` 核对记录起止行，用 `hashlib` 从两份 CSV 文本重算更新前后的 MFD1 回执。检查成功时，输出的 `report.failures` 是空数组。两种安装方式的来源和实际依赖版本在输出中分别标注。

## 只运行 MoonBit

将整个 `examples/embedded-audit` 目录复制到独立位置，在其中执行以下命令。这里直接使用 `moon.mod` 指定的注册表依赖。

```sh
moon test . --target native
moon run main --target native
moon run main --target native -- --expect-start 4
```

前两条应通过。最后一条故意将起始行改为 4，程序应返回 1，失败列表包含 `got 3-4`，另两项仍有完整结果。参数错误返回 2。作为库使用时，和 [main](main/main.mbt) 一样导入 `"example/embedded_audit" @audit`，调用 `@audit.run_conformance()` 并检查 `report.failures`。这个自检入口随示例提供。

## 逐项核对

- [订单定位](audit.mbt)保留文本编号 `1` 与 `001` 的差别。缺少的组合键应在订单表第 3–4 行。把编号留空时应归类为空编号，补回商品后两单都匹配。
- [历史修订](revision.mbt)先记录九期，在第三期后保留锚点。取消修订后原记录必须不变。重试时补录第三期，复用前三批并重放后六批。故意少报一批的修订回执应被拒绝。逐期报告需与顺序重建一致，恢复修订后的检查点还能继续处理第十期。
- [分页索引](storage.mbt)用两份内存字节数组分别模拟写缓存与已持久化内容。首次更新在同步时中断，丢弃缓存后只能用旧回执打开。重试成功后只能用新回执打开，物化结果与完整重建一致。此实验验证回调约定，实际掉电行为取决于宿主的存储实现。
