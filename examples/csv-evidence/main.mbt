///|
/// An approved SKU change can still leave an order behind.
fn main {
  let prior = @core.LookupTable::from_csv(
    "prior.csv", "sku,product_id\n002,P72\n003,P73",
  ).unwrap()
  let current = @core.LookupTable::from_csv(
    "current.csv", "sku,product_id\n005,P90\n004,P72",
  ).unwrap()
  let orders = @core.LookupTable::from_csv("orders.csv", "order,sku\nO1,002").unwrap()
  let report = @core.analyze_csv_evidence(
    prior,
    current,
    ["sku"],
    ["product_id"],
    [
      {
        kind: "rekey",
        before: ["002"],
        after: ["004"],
        identity: ["P72"],
        ticket: "CHANGE-12",
      },
      {
        kind: "retire",
        before: ["003"],
        after: [],
        identity: ["P73"],
        ticket: "RETIRE-15",
      },
    ],
    related={
      before: orders,
      after: orders,
      keys: ["order"],
      references: ["sku"],
    },
  ).unwrap()
  for item in report.cases {
    let old = item.before.map(row => row.key[0]).unwrap_or("-")
    let new_sku = item.after.map(row => row.key[0]).unwrap_or("-")
    println(
      "P\{item.priority} \{old} -> \{new_sku} \{item.kind} \{item.status}",
    )
    for check in item.order_checks {
      println("  \{check.key[0]} \{check.result}")
    }
  }
  println("clean = \{report.is_clean()}")
}
