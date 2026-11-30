///|
test "graph components are iterative across a deep chain and a large cycle" {
  let n = 12000
  let forward : Array[Array[Int32]] = Array::makei(n, i => {
    if i + 1 < n {
      [i + 1]
    } else {
      []
    }
  })
  let reverse : Array[Array[Int32]] = Array::makei(n, i => {
    if i > 0 {
      [i - 1]
    } else {
      []
    }
  })
  let chain = relationship_components(forward, reverse)
  assert_eq(chain.length(), n)
  assert_eq(chain[0], [0])
  assert_eq(chain[n - 1], [n - 1])
  forward[n - 1].push(0)
  reverse[0].push(n - 1)
  let cycle = relationship_components(forward, reverse)
  assert_eq(cycle.length(), 1)
  assert_eq(cycle[0].length(), n)
}

///|
test "reusable plan preserves declared pairings, batches checks and rejects wrong layouts" {
  let raw =
    #|{"resources":[{"name":"items","path":"i.csv","schema":{"fields":[{"name":"x"},{"name":"y"}]}},
    #|{"name":"uses","path":"u.csv","schema":{"fields":[{"name":"a"},{"name":"b"}],
    #|"foreignKeys":[{"fields":["a","b"],"reference":{"resource":"items","fields":["x","y"]}},
    #|{"fields":["a","b"],"reference":{"resource":"items","fields":["y","x"]}}]}}]}
  let d = parse_descriptor(raw).unwrap()
  let plan = ValidationPlan::new(d).unwrap()
  let target = validate_table("items", d.resources[0].fields, ["x", "y"], [
      ["X", "Y"],
    ]).table
  let source = validate_table("uses", d.resources[1].fields, ["a", "b"], [
      ["X", "Y"],
      ["Y", "X"],
      ["", "Y"],
    ]).table
  let result = plan.validate([source, target])
  assert_eq(result.errors.map(e => e.row), [2, 1])
  assert_eq(result.work, plan.estimate({ "items": 1, "uses": 3 }).unwrap())
  assert_eq(result.work.indexes_built, 1)
  assert_eq(result.work.source_rows, 3L)
  assert_eq(result.work.probe_rows, 6L)
  let next = plan.validate([{ ..target, rows: [], }, source])
  assert_eq(next.errors.map(e => e.row), [1, 2, 1, 2])
  assert_true(plan.estimate({ "items": 1 }) is Err(_))
  assert_true(plan.estimate({ "items": -1, "uses": 1 }) is Err(_))
  assert_true(plan.estimate({ "items": 1, "uses": 1, "extra": 0 }) is Err(_))
  assert_eq(plan.validate([source]).errors[0].code, "resource-input")
  assert_eq(
    plan.validate([source, target, target]).errors[0].code,
    "resource-input",
  )
  assert_eq(
    plan.validate([
      source,
      { ..target, fields: [field("x", Integer), field("y", Text)], },
    ]).errors[0].code,
    "foreign-key-schema",
  )
  assert_eq(
    plan.validate([
      source,
      { ..target, fields: [field("y", Text), field("x", Text)], },
    ]).work.checked_rules,
    0,
  )
}

///|
test "bad relation schema is rejected by plan compilation" {
  let d = parse_descriptor(
    (
      #|{"resources":[{"name":"items","path":"i.csv","schema":{"fields":[{"name":"id"}]}}]}
    ),
  ).unwrap()
  let base = d.resources[0]
  for
    fk in [
      (
        { fields: ["id"], resource: "absent", reference_fields: ["id"], } :
        ForeignKey),
      { fields: ["id"], resource: "items", reference_fields: ["bad"], },
      { fields: ["id", "id"], resource: "items", reference_fields: ["id"], },
    ] {
    let invalid = { ..d, resources: [{ ..base, foreign_keys: [fk], }], }
    assert_true(ValidationPlan::new(invalid) is Err(_))
  }
  let p = ValidationPlan::new(d).unwrap()
  assert_eq(p.estimate({ "items": 2147483647 }).unwrap().indexes_built, 0)
}

///|
test "different source tables share one physical index and keep independent diagnostics" {
  let d = parse_descriptor(
    (
      #|{"resources":[{"name":"catalog","path":"c.csv","schema":{"fields":[{"name":"x"},{"name":"y"}]}},
      #|{"name":"orders","path":"o.csv","schema":{"fields":[{"name":"a"},{"name":"b"}],"foreignKeys":[{"fields":["a","b"],"reference":{"resource":"catalog","fields":["x","y"]}}]}},
      #|{"name":"returns","path":"r.csv","schema":{"fields":[{"name":"a"},{"name":"b"}],"foreignKeys":[{"fields":["a","b"],"reference":{"resource":"catalog","fields":["y","x"]}}]}}]}
    ),
  ).unwrap()
  let plan = ValidationPlan::new(d).unwrap()
  let tables = d.resources.map(r => {
    validate_table(r.name, r.fields, r.fields.map(f => f.name), [["X", "Y"]]).table
  })
  let result = plan.validate(tables)
  assert_eq(result.work.indexes_built, 1)
  assert_eq(result.work.checked_rules, 2)
  assert_eq(result.errors.map(e => (e.resource, e.field)), [("returns", "a, b")])
  // Changing the original descriptor does not mutate a previously compiled plan.
  d.resources[2].foreign_keys[0].reference_fields[0] = "missing"
  assert_eq(plan.validate(tables).errors, result.errors)
  assert_true(ValidationPlan::new(d) is Err(_))
}
