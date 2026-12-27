///|
test "inspection and CSV validation reject the same ambiguous descriptor" {
  let repeated =
    #|{"resources":[{"name":"items","path":"items.csv","schema":{"fields":[{"name":"id","type":"integer","type":"string"}]}}]}
  let valid =
    #|{"resources":[{"name":"items","path":"items.csv","schema":{"fields":[{"name":"id","type":"string"}]}}]}
  fn validate(raw : String) -> String {
    let bundle =
      #|{"descriptor":DESCRIPTOR,"resources":[{"name":"items","csv":"id\nx\n"}]}
    validate_json(bundle.replace_all(old="DESCRIPTOR", new=raw))
  }
  for
    check in [
      inspect_json, inspect_data_package_json, check_mixed_descriptor_json, validate,
    ] {
    assert_true(@json.parse(check(valid)) is { "ok": true, .. })
    assert_true(@json.parse(check(repeated)) is { "ok": false, .. })
  }
}

///|
test "profile and referenced schema or dialect documents reject duplicates" {
  let manifest =
    #|{"resources":[{"name":"items","path":"items.csv","schema":"schema.json","dialect":"dialect.json"}]}
  let docs =
    #|{"schema.json":{"fields":[{"name":"id"}]},"dialect.json":{"delimiter":","}}
  let repeated_schema =
    #|{"schema.json":{"fields":[],"fields":[{"name":"id"}]},"dialect.json":{"delimiter":","}}
  let repeated_dialect =
    #|{"schema.json":{"fields":[{"name":"id"}]},"dialect.json":{"delimiter":";","delimiter":","}}
  let profiles =
    #|{"inventory":{"type":"array","type":"object"}}
  assert_true(
    @json.parse(validate_profiled_tables_json(manifest, "{}", docs, ""))
    is { "ok": true, .. },
  )
  for
    result in [
      validate_profiled_tables_json(manifest, "{}", repeated_schema, ""),
      validate_profiled_tables_json(manifest, "{}", repeated_dialect, ""),
      validate_profiled_tables_json(manifest, profiles, docs, ""),
      validate_data_package_profiles_json(manifest, profiles),
    ] {
    assert_true(@json.parse(result) is { "ok": false, .. })
  }
}
