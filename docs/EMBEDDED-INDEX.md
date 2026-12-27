# 在 MoonBit 应用中用分页索引核对交付

一份清单有很多文件，每批只更正少量文件时，可以由应用自己保存 MFDI1 索引。应用负责读取文件、核实变更表和持久化字节。MoonBit 库负责按路径定位页、合并同一分支上的变更、提交新回执和重启恢复。应用进程可以直接调用这些接口，无需启动命令行程序。

## 先跑一笔订单补录

在仓库根目录运行下面的命令。第一条使用 MoonBit 工具链，第二条还需要 Python 3 与原生 C 编译环境。首次构建需要下载依赖。

```sh
moon test src/core/paged_index_wbtest.mbt --target js
python3 scripts/test_embedded_audit.py --local .
```

第一条在 257 项清单中更新首两项和最后一项。两项共享一个叶页，合计读取并追加 5 页，修订号从 9 变成 10。测试还覆盖旧句柄、写到一半的页或头、两次同步分别报错，以及被损坏的相邻分支。[测试代码](../src/core/paged_index_wbtest.mbt)用唯一标签检查结构。

第二条编译[独立消费者](../examples/embedded-audit/README.md)。其中的[存储适配器](../examples/embedded-audit/storage.mbt)使用真实 SHA-256，以两份内存数组模拟写缓存和持久层。第一次更新在同步时中断。丢弃缓存后，旧回执可以恢复索引。重新提交后，只有新回执能打开，读回结果应与从原始数据完整重建的清单一致。完整自检的 `report.failures` 应为空数组。

## 接入已有存储

在应用的 `moon.pkg` 导入 `"Kleinrat/frictionless/src/core"`，下文使用默认别名 `@core`。将宿主提供的四个同步函数依次传给 `@core.PageStore::new(size, read, write, sync)`。

| 回调 | 宿主提供的服务 |
| --- | --- |
| `size() -> Result[Int, String]` | 返回存储对象当前的字节数，含未提交尾部 |
| `read(offset, length) -> Result[Bytes, String]` | 自零起算的字节偏移，须恰好读满指定长度，短读应报错 |
| `write(offset, bytes) -> Result[Unit, String]` | 覆盖指定范围并按需扩展。首次写页从 8192 开始，空洞以零填充。短写应报错 |
| `sync() -> Result[Unit, String]` | 成功返回后，之前的写入均已按顺序持久化 |

所有回调都要访问同一个存储对象。应用应对整个读操作持有共享锁，对整个创建或更新操作持有独占锁，或用等效的事务隔离。库拒绝对同一个 `PageStore` 重入，并在读写前重新比较头部。跨进程、不同适配器之间的并发由宿主控制。使用异步文件接口时可直接复用 [MFDI1 编解码器](../src/core/index_codec.mbt)及[原生适配器](../native/index_pages.mbt)的校验顺序。

哈希回调 `sha` 接受文本，返回其 UTF-8 字节的 SHA-256 小写十六进制值。文件内容摘要须从文件原始字节计算。接收方须独立取得可信回执和完整的批准变更表，核实实际文件内容符合变更表后才能调用更新接口。

```moonbit
fn correct_file(
  store : @core.PageStore,
  expected : String,
  name : String,
  approved_digest : String,
  sha : (String) -> String,
) -> Result[@core.ShardUpdate, String] {
  let index = match @core.PagedIndex::open(store, expected, sha) {
    Ok(index) => index
    Err(message) => return Err(message)
  }
  index.apply(expected, [(name, approved_digest)])
}
```

- 首次建库时，在私有的空存储上调用 `@core.PagedIndex::create(store, tree, sha)`。输入为已核实的 `@core.ShardTree`。成功后再将存储交给其他读者。创建中断可以换一个空存储重建。
- `open` 用外部可信回执检查两份头部，立即读取根页。其余页在访问时核验。`digest(name)` 读取一条路径经过的页，返回清单登记的摘要。未知路径或损坏的页返回错误。
- `apply` 更新已有路径的内容摘要。返回值包含 `changed`、`branches`、`revision`、`root` 和 `receipt`。同一批中每个受影响的页最多追加一次。摘要全部不变时无写入，修订号保持不变。路径重复、未知或基线过期会被拒绝。
- `materialize()` 扫描全部可达页，检查路径顺序、清单长度和回执，返回独立的内存树。它不会遍历宿主目录。发现额外文件、漏报变更或别名仍需对目录做全量核对。

## 中断时选择哪个版本

提交先追加新页，再同步，然后交替写入两个 4096 字节头部之一并再次同步。更新时不会覆盖上一版仍在使用的页。若提交返回错误，应保留原件、丢弃该句柄、重新打开存储并使用独立可信回执核实结果。`receipt()` 返回句柄上最后确认成功的版本，不能据此推断失败写入的最终状态。

| 实际保留的字节 | 重开时的判断 |
| --- | --- |
| 新页写到一半、只有新页、或新头校验和不完整 | 旧头及相关页完整时可用旧回执恢复，后续更新从旧版末端覆盖未提交尾部 |
| 新头和页完整，第二次同步返回错误但数据实际保存成功 | 只接受新回执。不得自动回滚，也不要盲目重试旧计划 |
| 新头完整，根页被截断或损坏 | 即使用旧回执也拒绝打开，应由可信清单重建 |
| 某个未访问的叶页损坏 | 其他路径的局部查询可能成功。访问该页或调用 `materialize()` 会报错 |

## 兼容性和容量

库和原生程序使用相同的 MFDI1 页格式及 MFD1 回执。可打开 0.45.0 创建的索引。0.45.1 支持读取相邻修订路径数量不同的头部。旧版 0.45.0 会拒绝这样的双头组合，回退前请先导出便携清单并重新建库。嵌入式 `apply` 只改已有路径。需要增删或重命名时可使用[原生程序](DISK-INDEX.md)，也可将重新核实过的完整清单按新的修订号写到另一份空存储。

索引上限为 1 GiB，最多 100,000 条路径，单条路径最多 4096 个 UTF-8 字节，便携 JSON 清单最多 32 MiB。旧页占用空间。接近上限时，用 `materialize()` 读回已核实的树，在新存储中调用 `create`，再独立打开新存储并核对回执后切换。全量建库与物化均需要容纳整棵树的内存。故障注入覆盖软件回调行为，实际掉电耐久性取决于适配器、文件系统与硬件。
