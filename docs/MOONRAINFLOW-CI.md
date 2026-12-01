# 复验 MoonRainflow 的循环 CSV 导出

MoonRainflow 是独立维护的 MoonBit 雨流计数库，它把一串测量值转换为可导出的循环记录。我们向其现有 CI 提交了一份五列的 Table Schema，让接收文件的人可以检查索引、数值范围和半循环权重。原项目已有 Python 参考实现来核对计算结果与记录顺序。[导出说明](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/README.md#process-a-file) · [原项目的算法对照](https://github.com/Mr-Shi123/MoonRainflow/blob/8c22bca1c702183dfb978bae267b96ee71f2d4b1/scripts/check_reference.py)

## 接入状态

截至 2026-12-02，接入提案已提交至原仓 PR #1，等待维护者审阅。原仓此次工作流显示 `action_required`。下表是 Kleinrat fork 的实际运行结果。维护者的后续决定可在原仓 PR 查看。[上游 PR](https://github.com/Mr-Shi123/MoonRainflow/pull/1) · [上游工作流](https://github.com/Mr-Shi123/MoonRainflow/actions/runs/46690441557)

| 输入 | 预期和实测 | 运行记录 |
|---|---|---|
| CLI 读取原项目的 9 个反转点并导出 | 7 条记录，0 个错误，退出 0 | [通过的步骤](https://github.com/Kleinrat/MoonRainflow/actions/runs/46690052895/job/142794643398#step:9:1) |
| 同一输入，加 `--min-range 10` | 过滤后仅保留表头，0 条记录，退出 0 | [同一运行的第二个结果](https://github.com/Kleinrat/MoonRainflow/actions/runs/46690052895/job/142794643398#step:9:1) |
| 只改导出文件的物理第 4 行，将 `half_units` 从 2 改为 3 | 7 条记录中有 1 个 `enum` 错误，指向数据第 3 条、文件第 4 行的 `half_units`，退出 1 | [故意失败的步骤](https://github.com/Kleinrat/MoonRainflow/actions/runs/46689889816/job/142794058424#step:9:1) |

错误对照使用 fork 上单独的提交。它在工作流中临时改写生成的 CSV，上游 PR 只含正常接入。数值 1 表示半循环，2 表示整循环。这个检查能识别其他整数权重。记录端点之间的关系以及循环是否算对，仍由 MoonRainflow 的算法测试负责。[五列规则](https://github.com/Kleinrat/MoonRainflow/blob/48d559a4e6b729ffcb212dc6fc20f9785070df7d/examples/cycles.schema.json) · [错误注入的三行差异](https://github.com/Kleinrat/MoonRainflow/commit/981d9dd8c99486cbb97f0fbf1e994e9e4edefede)

## 本地复跑

准备 Git、Python 3、Node.js 24 及 MoonBit 工具链（此次 CI 使用 moonc 1.0.0-rc1）。从 MoonFriction 仓库根目录运行以下命令。首次运行需要网络，以下载公开源码和 MoonBit 依赖。

```sh
python3 scripts/replay_moonrainflow.py
```

程序在临时目录下载固定提交，运行原项目的 CLI，先将七条记录与上游样例逐行比对，再执行表中的三项校验。脚本自身只有在三项结果都符合预期时才退出 0，并把两次成功报告和一次拒绝报告写到标准输出。可加 `> replay.json` 保存结果。[复验脚本](../scripts/replay_moonrainflow.py)

| 组件 | 固定版本 |
|---|---|
| MoonRainflow 原仓基线 | [8c22bca](https://github.com/Mr-Shi123/MoonRainflow/tree/8c22bca1c702183dfb978bae267b96ee71f2d4b1) |
| 接入版本 | [48d559a](https://github.com/Kleinrat/MoonRainflow/commit/48d559a4e6b729ffcb212dc6fc20f9785070df7d) |
| MoonFriction 校验器 | [0.25.0 · c2f6409](https://github.com/Kleinrat/MoonFriction/tree/c2f640916f31ca87d3c07f0f266eaea86bbab12e) |
