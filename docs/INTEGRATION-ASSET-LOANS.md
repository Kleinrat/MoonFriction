# 独立接入记录：物资借用检查工具

这是维护者完成的工程接入验证，不是外部用户试用，也不是正式库存应用。历史 0.2.1 与当前发布版 0.30.3 均做过独立注册表消费；0.30.4 候选保留在发布清单中，发布前不把未解析的版本写入依赖。

## 接入方式

独立目录 `examples/asset-loans` 自带 moon.mod、moon.pkg 和 Node 主机；当前固定依赖公开注册表 `Kleinrat/frictionless@0.30.3`。自动检查将它复制到仓库外临时目录，不创建 moon.work，不借用父仓库源文件或构建产物，重新安装、检查和构建。

## 可复现流程与结果

- 从合成物资/借用CSV生成两表规则草稿：前导零编号保留文本，采样提示保留在元数据中。
- 用明确编写的 `reviewed-rules.json` 演示人工补全必填、主键、数量下限及物资引用；不是推断器自动猜出业务规则。
- 正确包通过；不存在的物资、重复借用编号、数量0分别得到 foreign-key、primary-key-duplicate、minimum；无效包禁止导出。
- 在临时副本修复后通过，导出字节与规则文件一致，导出包重新校验及官方Frictionless读取通过。
- JSON申请字段检查：数量0失败；物资999和较大数量仍可能通过字段检查，输出scope明确不代表物资存在、库存可用或借用编号唯一。
- 已有输出目标拒绝覆盖；原合成数据不变。

## 接入中明确的限制

| 卡点 | 处理与剩余范围 |
|---|---|
| 草稿缺主外键和业务约束 | 由人确认并补充规则，提供对照模板 |
| JSON仅有单表入口 | 本应用只提供申请字段检查，跨表关联继续走CSV包；不冒充JSON包级校验 |
| 数据完整读入 | 单文件16MiB上限；采样不等于流式读取，不用于大文件服务 |
| 通用校验不等于业务库存引擎 | 不扣库存、不处理归还/预约/并发，也不判断历史借用数量之和 |

运行验证：`python scripts/test_asset_consumer.py --reference`（需要Node22+、MoonBit和Frictionless5.21.0）；CI安装参考工具后执行。核心原有51项测试继续通过。

## 跨版本独立消费实测（2026-12-04）

同一份应用源码在 `moon.work` 之外复制到临时目录，分别把 `moon.mod` 固定到已发布版本，执行 `moon update`、`moon fmt --check`、`moon check --target js`、`moon build --target js --release`，再跑 draft / check / check-request / export / check-export，并用 Frictionless 5.21.0 读回导出包。

| 依赖 | update | fmt | check | build | app 闭环 | Frictionless 读回 |
|---|---:|---:|---:|---:|---:|---:|
| `@0.2.1` | 0 | 0 | 0 | 0 | 0 | 0 |
| `@0.30.3` | 0 | 0 | 0 | 0 | 0 | 0 |

0.30.3 首次尝试时暴露了 `FieldType` 新变体导致的 `partial_match`（应用源码只匹配 Text/Integer/Number/Boolean）；应用源码加入跨版本通配分支后，两版都通过。0.30.4 尚未发布，因此不把 `@0.30.4` 写入依赖；另用 `moon.work` 本地工作区（不是注册表）对 0.30.4 候选跑了 check/build 与完整 app 闭环，退出均为 0。发布后把 `examples/asset-loans/moon.mod` 升到 0.30.4 并重跑 `scripts/test_asset_consumer.py --reference`，才算 0.30.4 注册表证据。

## 真实试用待办

邀请实际处理物资表格的人，在干净环境照应用README操作，填写 `examples/asset-loans/FEEDBACK.md`。耗时、实际工作需求、卡点及继续使用意愿目前均未测量。优先根据反馈决定是否实现JSON包级校验；不能仅凭这次内部接入宣称需求已验证。

模拟试用后修正：1/2样本不再误报只有0/1；JSON字段输出新增field_validation、business_validation与中文notice；教程使用显式临时目录模板，自动完整运行两次以检查重复运行不冲突。
