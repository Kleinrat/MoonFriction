///|
fn main {
  let columns = [@core.field("sku", Integer)]
  let master = @core.validate_table("catalog",columns,["sku"],[["01"],["02"]])
  guard master.valid() else { return }
  let index = @core.ForeignKeyIndex::new(master.table,["sku"]).unwrap()
  for (name, batch) in [("orders",[["1"],["3"]]),("shipments",[["2"],["4"]])] {
    let input = @core.validate_table(name,columns,["sku"],batch)
    guard input.valid() else { continue }
    for e in index.validate(input.table,["sku"]) {
      println("\{e.resource} \{e.row} \{e.field} \{e.code}")
    }
  }
}
