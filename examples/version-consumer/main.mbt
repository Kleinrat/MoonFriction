///|
fn main {
  let old_catalog = @core.LookupTable::from_csv(
    "products-before", "sku,name\n001,Filter\n1,Valve",
  ).unwrap()
  let catalog = @core.LookupTable::from_csv(
    "products-after", "sku,name\n1,Valve XL",
  ).unwrap()
  let diff = @core.compare_csv_versions(old_catalog, catalog, ["sku"]).unwrap()
  println(
    "catalog: \{diff.changed.length()} changed, \{diff.removed.length()} removed",
  )
  let orders = @core.LookupTable::from_csv("orders", "order,sku\nA,001\nB,1").unwrap()
  let impact = @core.compare_reference_impact(
    old_catalog,
    catalog,
    orders,
    orders,
    ["sku"],
    ["order"],
    ["sku"],
  ).unwrap()
  for finding in impact.findings {
    println("order \{finding.key[0]}: \{finding.reason}")
  }
}
