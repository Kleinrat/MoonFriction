///|
test "TopoJSON geometry fragments retain external arc references and metadata" {
  for
    raw in [
      "{\"type\":\"LineString\",\"arcs\":[42]}",
      "{\"type\":\"MultiLineString\",\"arcs\":[[-1,2],[0]],\"properties\":null}",
      "{\"type\":\"Polygon\",\"arcs\":[[4,-1],[2]]}",
      "{\"type\":\"MultiPolygon\",\"arcs\":[[[4]],[[1,-2]]]}",
      "{\"type\":\"Point\",\"coordinates\":[1.5,-3,7],\"bbox\":[1,-3,6,2,0,7]}",
      "{\"type\":\"MultiPoint\",\"coordinates\":[[1,2],[3,4]]}",
      (
        #|{"type":"GeometryCollection","bbox":[0,0,5,5],"geometries":[{"type":"Point","coordinates":[5,0]},{"type":"LineString","id":"river","arcs":[42,-6],"bbox":[0,1,2,3],"properties":{"objects":"metadata"},"station":7}]}
      ),
    ] {
    let value = @json.parse(raw, preserve_number_repr=true)
    assert_true(topojson_cell(value) is Err(_))
    let cell = topojson_compatible_cell(value).unwrap()
    guard cell is StructuredValue(text) else { fail("Expected a geometry") }
    assert_eq(@json.parse(text), @json.parse(raw))
  }
}

///|
test "TopoJSON fragments require exact signed 32 bit arc indexes" {
  fn accepts(index : String) -> Bool raise {
    let value = @json.parse(
      "{\"type\":\"LineString\",\"arcs\":[" + index + "]}",
      preserve_number_repr=true,
    )
    topojson_compatible_cell(value) is Ok(_)
  }
  for index in ["-2147483648", "2147483647", "-100e-2", "0.0", "4.2e1"] {
    assert_true(accepts(index))
  }
  for
    index in [
      "-2147483649", "2147483648", "2147483647.0000000001", "-2147483648.0000000001",
      "1e-5000", "42.000000000000000001", "0.5", "\"42\"", "null", "true", "[42]",
      "",
    ] {
    assert_false(accepts(index))
  }
}

///|
test "TopoJSON fragments reject conflicting structures and invalid nested bounds" {
  for
    raw in [
      "null",
      "{\"type\":\"LineString\",\"arcs\":[42],\"objects\":{}}",
      "{\"type\":\"LineString\",\"arcs\":[42],\"coordinates\":[]}",
      "{\"type\":\"LineString\",\"arcs\":[42],\"properties\":[]}",
      "{\"type\":\"LineString\",\"arcs\":[42],\"bbox\":[3,0,1,2]}",
      "{\"type\":\"Point\",\"coordinates\":[1,2],\"arcs\":[]}",
      "{\"type\":\"Point\",\"coordinates\":[1,2],\"transform\":null}",
      "{\"type\":\"Point\",\"coordinates\":[1,2,3],\"bbox\":[0,0,2,3]}",
      "{\"type\":\"MultiPoint\",\"coordinates\":[[1,2],[3]]}",
      "{\"type\":\"MultiLineString\",\"arcs\":[[1],[]]}",
      "{\"type\":\"Polygon\",\"arcs\":[42]}",
      "{\"type\":\"MultiPolygon\",\"arcs\":[[[1]],[[2.5]]]}",
      "{\"type\":\"GeometryCollection\",\"geometries\":[null]}",
      (
        #|{"type":"GeometryCollection","geometries":[{"type":"Topology","objects":{},"arcs":[]}]}
      ),
      (
        #|{"type":"GeometryCollection","geometries":[{"type":"Point","coordinates":[1,2],"objects":{}}]}
      ),
      (
        #|{"type":"GeometryCollection","geometries":[{"type":"Polygon","arcs":[[1]],"bbox":[0,1,2]}]}
      ),
      (
        #|{"type":"GeometryCollection","bbox":[0,0,1,1],"geometries":[{"type":"LineString","arcs":[42]},{"type":"MultiPoint","coordinates":[[0,0],[2,1]]}]}
      ),
    ] {
    let value = @json.parse(raw, preserve_number_repr=true)
    assert_true(topojson_compatible_cell(value) is Err(_))
  }
  let mut nested = @json.parse("{\"type\":\"LineString\",\"arcs\":[42]}")
  for _ in 0..<63 {
    nested = { "type": "GeometryCollection", "geometries": [nested] }
  }
  assert_true(topojson_compatible_cell(nested) is Ok(_))
  assert_true(
    topojson_compatible_cell({
      "type": "GeometryCollection",
      "geometries": [nested],
    })
    is Err(_),
  )
}

///|
test "TopoJSON compatibility never falls back for a malformed complete topology" {
  let valid =
    #|{"type":"Topology","objects":{"road":{"type":"LineString","arcs":[0,-1]}},"arcs":[[[0,0],[1,1]]]}
  let value = @json.parse(valid)
  assert_eq(topojson_compatible_cell(value), topojson_cell(value))
  for
    raw in [
      "{\"type\":\"Topology\",\"arcs\":[42]}",
      valid.replace_all(old="[0,-1]", new="[0,42]"),
      valid.replace_all(old="[0,-1]", new="[0,0]"),
      valid.replace_all(
        old="\"LineString\",\"arcs\":[0,-1]",
        new="\"Polygon\",\"arcs\":[[0]]",
      ),
    ] {
    let invalid = @json.parse(raw)
    assert_true(topojson_cell(invalid) is Err(_))
    assert_eq(topojson_compatible_cell(invalid), topojson_cell(invalid))
  }
}
