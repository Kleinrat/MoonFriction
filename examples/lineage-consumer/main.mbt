///|
/// A price copy went stale. The invoice depends on that quote, but a
/// two-snapshot comparison cannot establish whether its total is wrong.
fn main {
  let catalog : @core.TraceTableInput = {
    name: "catalog",
    before: @core.LookupTable::from_csv("old.csv", "sku,price\n001,10").unwrap(),
    after: @core.LookupTable::from_csv("new.csv", "sku,price\n001,12").unwrap(),
    keys: ["sku"],
  }
  let orders = @core.LookupTable::from_csv(
    "orders.csv", "id,sku,quote\nA,001,10",
  ).unwrap()
  let invoices = @core.LookupTable::from_csv(
    "invoices.csv", "id,order_id,total\nI1,A,30",
  ).unwrap()
  let report = @core.trace_csv_lineage(
    [
      catalog,
      { name: "orders", before: orders, after: orders, keys: ["id"], },
      { name: "invoices", before: invoices, after: invoices, keys: ["id"], },
    ],
    [
      { parent: "catalog", child: "orders", references: ["sku"], },
      { parent: "orders", child: "invoices", references: ["order_id"], },
    ],
    [
      { relationship_index: 0, source: "price", target: "quote", mode: "copy", },
      {
        relationship_index: 1,
        source: "quote",
        target: "total",
        mode: "dependency",
      },
    ],
  ).unwrap()
  for root in report.roots {
    let origin = report.cells[root.cell]
    if !root.changed {
      continue
    }
    for effect in root.affected {
      let target = report.cells[effect.target]
      println(
        "\{origin.record.table}.\{origin.field} -> \{target.record.table}.\{target.field} (\{effect.hops}): \{effect.kind}",
      )
    }
  }
}
