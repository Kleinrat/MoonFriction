///|
test "spill records sort by tuple before differently sized role and location suffixes" {
  let run = ExternalRun::new()
  for
    s in [
      "b\t0", "a\t1\t0000000002,1,3,3\t0", "a\t0", "c\t1\t0000000001,1,2,2\t0",
    ] {
    run.add(s)
  }
  let cursor = ExternalKeyCursor::new()
  let rows = []
  run.flush(line => cursor.feed(line, (_, loc, _) => rows.push(loc.row)))
  assert_eq(rows, [1])
  let empty = []
  run.flush(s => empty.push(s))
  assert_true(empty.is_empty())
}

///|
test "sorted merge skips empty runs and duplicate groups retain the earliest source span" {
  let lines = [
    ["a\t2\t0000000001,1,2,4\t0", "c\t0"],
    [],
    ["a\t2\t0000000010,2,11,11\t0", "c\t1\t0000000003,0,4,4\t1"],
  ]
  let positions = [0, 0, 0]
  let cursor = ExternalKeyCursor::new()
  let pairs = []
  merge_external_runs(
    3,
    i => {
      let offset = positions[i]
      if offset == lines[i].length() {
        return ""
      }
      positions[i] += 1
      lines[i][offset]
    },
    line => {
      cursor.feed(line, (_, here, prior) => {
        pairs.push((here.row, prior.unwrap().end_line))
      })
    },
  )
  assert_eq(pairs, [(10, 4)])
}

///|
test "disk key components preserve exact decimal equivalence, signed zero and logical variants" {
  assert_eq(
    spill_component(NumberValue(-0.0)),
    spill_component(NumberValue(0.0)),
  )
  assert_eq(
    spill_component(ExactNumberValue(decimal_value("12345678901234567890.10"))),
    spill_component(ExactNumberValue(decimal_value("123456789012345678901e-1"))),
  )
  assert_true(
    spill_component(TextValue("1")) != spill_component(IntegerValue(1L)),
  )
  assert_true(
    spill_component(TemporalValue("x")) != spill_component(StructuredValue("x")),
  )
}

///|
test "projection preserves incoming references and constraints even on text" {
  let text =
    #|{"resources":[
    #|{"name":"city","path":"city.csv","schema":{"fields":[
    #|{"name":"id"},{"name":"note"},{"name":"desc","constraints":{"minLength":1}},
    #|{"name":"required","constraints":{"required":true}},{"name":"unique","constraints":{"unique":true}},
    #|{"name":"quantity","type":"integer"},{"name":"tag","constraints":{"enum":["bus","tram"]}}]}},
    #|{"name":"routes","path":"r.csv","schema":{"fields":[{"name":"name"},{"name":"place"}],
    #|"foreignKeys":[{"fields":"place","reference":{"resource":"city","fields":"id"}}]}}]}
  let plan = ExternalPlan::new(parse_mixed_descriptor(text).unwrap()).unwrap()
  assert_eq(plan.needed_columns(0), [true, false, true, true, true, true, true])
  assert_eq(plan.needed_columns(1), [false, true])
  assert_eq(plan.needed_columns(2), [])
}

///|
test "temporary locations keep numeric row order, shard offsets and multiline spans" {
  let mut prev = ""
  for row in [1, 2, 9, 10, 99999, 100000, 1234567890, 2147483647] {
    for start in [1, row, 2147483647] {
      for finish in [start, 2147483647] {
        let loc : ExternalLocation = {
          row,
          file: 12,
          start_line: start,
          end_line: finish,
        }
        let record = loc.encode()
        assert_eq(decode_spill_location(record), loc)
        assert_true(prev.lexical_compare(record) < 0)
      }
    }
    prev = ExternalLocation::{ row, file: 0, start_line: 1, end_line: 1, }.encode()
  }
  let short : ExternalLocation = {
    row: 2,
    file: 0,
    start_line: 3,
    end_line: 3,
  }
  assert_eq(decode_spill_location(short.encode()), short)
  assert_eq(decode_spill_location("0000000002,0,3,3"), short)
}
