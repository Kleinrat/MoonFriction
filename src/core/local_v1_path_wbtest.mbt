///|
test "local v1 locators preserve hidden directories without changing the general policy" {
  let schema : Json = {
    "fields": [{ "name": "day", "type": "date", "format": "%Y年%m月%d日" }],
  }
  for
    path in [
      ".hidden/events.csv", "data/.hidden/events.csv", "./data//.a/./.b/甲.csv",
      ".data/events:2024.csv",
    ] {
    assert_true(local_v1_resource_path(path))
    assert_false(safe_resource_path(path))
    let doc : Json = {
      "resources": [{ "name": "events", "path": path, "schema": schema }],
    }
    let raw = doc.stringify()
    assert_eq(parse_descriptor(raw).unwrap().resources[0].path, path)
    assert_eq(parse_data_package(raw).unwrap().original.stringify(), raw)
    assert_eq(parse_mixed_descriptor(raw).unwrap().resources[0].path, path)
  }
  for
    path in [
      "./.hidden.csv", "data/.hidden.csv", "./data/events.csv", "./events:2024.csv",
    ] {
    assert_true(local_v1_resource_path(path))
    assert_true(safe_resource_path(path))
  }
  let rules = Map([
    (".rules/s.json", schema),
    ("data/.rules/d.json", ({ "delimiter": ";" } : Json)),
  ])
  let raw =
    #|{"resources":[{"name":"events","path":".data/甲.csv","scheme":"multipart","extrapaths":["data/.hidden/乙.csv"],"schema":".rules/s.json","dialect":"data/.rules/d.json"}]}
  for
    policy in [
      FieldPolicy::StrictV1,
      FieldPolicy::Frictionless5,
      FieldPolicy::Reference5,
    ] {
    let r = policy.parse_data_package(raw).unwrap().resources[0]
    assert_true(
      r.location is LocalPaths([".data/甲.csv", "data/.hidden/乙.csv"]),
    )
    let tables = policy
      .parse_profiled_mixed_descriptor(raw, Map([]), rules)
      .unwrap()
    assert_eq(tables.resources[0].fields[0].name, "day")
  }
  let v2 =
    #|{"$schema":"https://datapackage.org/profiles/2.0/datapackage.json","resources":[{"name":"events","path":".hidden/data.csv","schema":{"fields":[{"name":"id"}]}}]}
  assert_eq(parse_data_package(v2).unwrap_err()[0].code, "unsupported")
  assert_eq(parse_descriptor(v2).unwrap_err()[0].code, "unsupported")
}

///|
test "hidden references reject unsafe paths before host I/O even when explicitly bound" {
  for
    path in [
      "../.hidden/a", ".hidden/../a", ".hidden/.", ".hidden/", ".hidden\\a", "/.hidden/a",
      "C:foo/.hidden/a", "C:/.hidden/a", "//server/.hidden/a", "file:///.hidden/a",
      ".hidden/\u0000", ".hidden/\n", ".hidden/\u007f", ".git/config", "data/.GiT/HEAD",
      ".hidden/.ssh/id", ".hidden/.env", ".ENV", ".env.production", ".aws/credentials",
      ".gnupg/keys", ".hidden/.netrc",
    ] {
    assert_false(local_v1_resource_path(path))
    let raw : Json = {
      "resources": [
        { "name": "a", "path": path, "schema": path, "dialect": path },
      ],
    }
    let errors = parse_data_package(raw.stringify()).unwrap_err()
    for field in ["path/data", "schema", "dialect"] {
      assert_true(errors.any(e => e.field == field))
    }
    assert_true(bind_hidden_files(raw.stringify(), [path]) is Err(_))
    let direct : DataResource = {
      name: "a",
      location: LocalPaths(["first.csv", path]),
      metadata: { "schema": path },
    }
    let unexpected = fn(_path) { abort("unexpected I/O") }
    assert_true(direct.read(unexpected, unexpected) is Err(_))
    assert_true(direct.resolve_schema(unexpected, unexpected) is Err(_))
  }
  let mixed =
    #|{"resources":[{"name":"items","path":[".a/item.csv","https://example.org/data.csv"]}]}
  assert_true(parse_data_package(mixed) is Err(_))
}
