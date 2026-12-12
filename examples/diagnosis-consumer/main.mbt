///|
/// A different shipment replaced the missing one. Counts alone would pass.
fn main {
  let prior = @core.LookupTable::from_csv(
    "shipments.csv", "id,region\n001,N\n1,N",
  ).unwrap()
  let current = @core.LookupTable::from_csv(
    "shipments-new.csv", "region,id\nN,1\nN,002",
  ).unwrap()
  let orders = @core.LookupTable::from_csv(
    "orders.csv", "order,shipment\nA,001",
  ).unwrap()
  let result = @core.diagnose_csv_versions(prior, current, ["id"], ["region"], related={
    before: orders,
    after: orders,
    keys: ["order"],
    references: ["shipment"],
  }).unwrap()
  println("group alerts: \{result.counts.alert_count}")
  for item in result.missing {
    for order in item.affected_keys {
      println(
        "missing \{item.key[0]} at line \{item.old_lines.0} affects order \{order[0]}",
      )
    }
  }
}
