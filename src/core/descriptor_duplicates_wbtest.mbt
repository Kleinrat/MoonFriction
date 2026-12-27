///|
test "package readers reject duplicate members before resolving a descriptor" {
  let repeated =
    #|{"resources":[{"name":"items","path":"items.csv","schema":{"fields":[{"name":"id","type":"integer","t\u0079pe":"string"}]}}]}
  for
    errors in [
      parse_descriptor(repeated).unwrap_err(),
      parse_data_package(repeated).unwrap_err(),
      parse_mixed_descriptor(repeated).unwrap_err(),
      parse_profiled_mixed_descriptor(repeated, Map([]), Map([])).unwrap_err(),
    ] {
    assert_eq(errors.map(e => e.code), ["json"])
  }
  let hidden =
    #|{"resources":[{"name":"items","path":"items.csv","path":".private/items.csv"}]}
  let valid =
    #|{"resources":[{"name":"items","path":".private/items.csv"}]}
  assert_true(bind_hidden_files(valid, [".private/items.csv"]) is Ok(_))
  assert_true(bind_hidden_files(hidden, [".private/items.csv"]) is Err(_))
}

///|
test "a referenced schema cannot silently replace a field type" {
  let manifest =
    #|{"resources":[{"name":"items","path":"items.csv","schema":"items.json"}]}
  let item = parse_data_package(manifest).unwrap().resources[0]
  let repeated =
    #|{"fields":[{"name":"id","type":"integer","type":"string"}]}
  assert_true(
    item.resolve_schema(_ => Ok(@utf8.encode(repeated)), _ => {
      Err("unexpected URL")
    })
    is Err(_),
  )
}
