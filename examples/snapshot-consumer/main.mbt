///|
/// Both callbacks receive the same storage key for logically equal input.
fn main {
  let manifest =
    #|{"resources":[{"name":"products","path":"p.csv","schema":{"fields":[{"name":"id","type":"integer"}]}},
    #|{"name":"orders","path":"o.csv","schema":{"fields":[{"name":"sku","type":"integer"}],
    #|"foreignKeys":[{"fields":"sku","reference":{"resource":"products","fields":"id"}}]}}]}
  let plan = @core.SnapshotPlan::new(@core.parse_mixed_descriptor(manifest).unwrap(), "products", ["id"]).unwrap()
  let saved : Map[String, Bool] = {}
  plan.project(plan.target, true, ["09007199254740993"], [""], 1,
    (_, key) => saved[key] = true, e => abort(e.message))
  for i, sku in ["9007199254740993", "9007199254740992", ""] {
    plan.project(plan.sources[0], false, [sku], [""], i+1,
      (field, key) => if !saved.contains(key) { println("orders row \{i+1}: missing \{field}") },
      e => abort(e.message))
  }
}
