///|
test "snapshot self reference binds only the requested ordered key" {
  let raw =
    #|{"resources":[{"name":"nodes","path":"nodes.csv","schema":{"fields":[{"name":"id","type":"integer"},{"name":"parent","type":"integer"}],"foreignKeys":[{"fields":"parent","reference":{"resource":"","fields":"id"}}]}}]}
  let d = parse_mixed_descriptor(raw).unwrap()
  let p = SnapshotPlan::new(d, "nodes", ["id"]).unwrap()
  assert_eq(p.sources, [0])
  let keys = []
  for role in [true, false] {
    p.project(
      0,
      role,
      ["09007199254740993", "9007199254740993"],
      [""],
      1,
      (field, key) => keys.push((field, key)),
      e => abort(e.message),
    )
  }
  assert_eq(keys[0].1, keys[1].1)
  assert_eq(keys[1].0, "parent")
  assert_true(SnapshotPlan::new(d, "nodes", ["id", "id"]) is Err(_))
  assert_true(SnapshotPlan::new(d, "absent", ["id"]) is Err(_))
  let codes = []
  p.project(
    0,
    false,
    ["3", "null"],
    ["null"],
    2,
    (_, _) => abort("missing probe"),
    e => codes.push(e.code),
  )
  p.project(
    0,
    true,
    ["bad", ""],
    [""],
    3,
    (_, _) => abort("invalid reference"),
    e => codes.push(e.code),
  )
  p.project(2, true, ["3", ""], [""], 4, (_, _) => abort("unknown table"), e => {
    codes.push(e.code)
  })
  assert_eq(codes, ["type", "input"])
}
