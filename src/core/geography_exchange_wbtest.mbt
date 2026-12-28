///|
test "geopoint boundaries are checked before binary floating point rounding" {
  for
    raw in [
      "180,90", "-180,-90", " 179.999999999999999999, -89.99999999999999999 ", "1.8e2,-9e1",
      "0,0", ".5,5.", "+.5,-5.",
    ] {
    assert_true(geopoint_text(raw) is Ok(_))
  }
  for
    raw in [
      "180.00000000000000001,90", "-180.00000000000000001,-90", "0,90.00000000000000001",
      "0,-90.00000000000000001", "1.800000000000000001e2,0", "NaN,1", "1,Infinity",
      "1,",
    ] {
    assert_true(geopoint_text(raw) is Err(_))
  }
}

///|
test "the geopoint JSON formats check preserved decimal literals" {
  for format in ["array", "object"] {
    let schema = parse_table_schema(
      "{\"fields\":[{\"name\":\"point\",\"type\":\"geopoint\",\"format\":\"" +
      format +
      "\"}]}",
    ).unwrap()
    let (valid, invalid) = if format == "array" {
      ("[180,90]", "[180.00000000000000000001,90]")
    } else {
      (
        "{\"lon\":180,\"lat\":90}", "{\"lon\":180,\"lat\":90.00000000000000000001}",
      )
    }
    assert_true(schema.validate("point", ["point"], [[valid]]).valid())
    let csv = schema.validate("point", ["point"], [[invalid]])
    assert_eq(csv.errors.map(e => e.code), ["type"])
    let rows = "[[" + valid + "],[" + invalid + "]]"
    let json = schema.validate_json(
      "point",
      input_from_json("point", rows).unwrap(),
    )
    assert_eq(json.errors.map(e => e.row), [2])
    assert_eq(json.errors.map(e => e.code), ["type"])
  }
}

///|
test "TopoJSON arc references require a containing topology and exact integer indexes" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"path","type":"geojson","format":"topojson"}]}
    ),
  ).unwrap()
  fn topology(index : String) -> String {
    "{\"type\":\"Topology\",\"objects\":{\"line\":{\"type\":\"LineString\",\"arcs\":[" +
    index +
    "]}},\"arcs\":[[[0,0],[1,1]]]}"
  }
  let line =
    #|{"type":"LineString","arcs":[42]}
  let rows = [
    [topology("0")],
    [topology("-1")],
    [line],
    [topology("42")],
    [topology("1")],
    [topology("-2")],
    [topology("1e-5000")],
    [topology("-0.999999999999999999999999")],
    [topology("-1.0000000000000000000001")],
    [topology("-100e-2")],
  ]
  let result = schema.validate("a", ["path"], rows)
  assert_eq(result.errors.map(e => e.row), [3, 4, 5, 6, 7, 8, 9])
  assert_true(result.errors.all(e => e.code == "type"))
  assert_eq(result.table.rows[1], result.table.rows[9])
  let text = "[" + rows.map(row => "[" + row[0] + "]").join(",") + "]"
  let input = input_from_json("a", text).unwrap()
  let inline = schema.validate_json("a", input)
  assert_eq(inline.errors.map(e => e.row), result.errors.map(e => e.row))
  assert_eq(inline.table.rows, result.table.rows)
}

///|
test "TopoJSON quantized coordinates keep exact signed 32 bit limits" {
  let template =
    #|{"type":"Topology","transform":{"scale":[1,1],"translate":[0,0]},"objects":{"p":{"type":"Point","coordinates":[X,0]}},"arcs":[]}
  for
    (raw, valid) in [
      ("2147483647", true),
      ("-2147483648", true),
      ("2147483648", false),
      ("-2147483649", false),
      ("2147483647.0000000001", false),
      ("-2147483648.0000000001", false),
      ("1e-5000", false),
    ] {
    let value = @json.parse(
      template.replace_all(old="X", new=raw),
      preserve_number_repr=true,
    )
    assert_eq(topojson_cell(value) is Ok(_), valid)
  }
}

///|
test "GeoJSON rejects conflicting definition members without outlawing extensions" {
  fn valid(raw : String) -> Bool {
    let value = @json.parse(raw, preserve_number_repr=true) catch {
      _ => return false
    }
    geojson_cell(value) is Ok(_)
  }
  let point =
    #|{"type":"Point","coordinates":[0,0],"id":"custom","station":5}
  let feature =
    #|{"type":"Feature","geometry":null,"properties":{"features":[],"coordinates":1},"station":{"type":"Point","geometry":null}}
  let collection =
    #|{"type":"FeatureCollection","features":[],"station":"A"}
  let geoms =
    #|{"type":"GeometryCollection","geometries":[],"station":"A"}
  assert_true(valid(point))
  assert_true(valid(feature))
  assert_true(valid(collection))
  assert_true(valid(geoms))
  // Foreign and property content is preserved, not stripped for validation.
  let original = @json.parse(feature, preserve_number_repr=true) catch {
    _ => abort("Invalid test JSON")
  }
  let output = geojson_cell(original).unwrap()
  guard output is StructuredValue(raw) else { abort("Unexpected test cell") }
  assert_eq(
    @json.parse(raw, preserve_number_repr=true) catch {
      _ => abort("Invalid output JSON")
    },
    original,
  )
  for key in ["properties", "geometry", "features", "geometries"] {
    assert_false(
      valid(point.replace_all(old="\"station\":5", new="\"" + key + "\":null")),
    )
  }
  for key in ["coordinates", "geometries", "features"] {
    assert_false(
      valid(feature.replace_all(old="\"station\"", new="\"" + key + "\"")),
    )
  }
  for key in ["coordinates", "geometries", "geometry", "properties"] {
    assert_false(
      valid(collection.replace_all(old="\"station\"", new="\"" + key + "\"")),
    )
  }
  assert_false(
    valid(geoms.replace_all(old="\"station\"", new="\"coordinates\"")),
  )
  assert_false(
    valid(
      (
        #|{"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"GeometryCollection","geometries":[{"type":"Point","coordinates":[0,0],"features":null}]},"properties":null}]}
      ),
    ),
  )
}
