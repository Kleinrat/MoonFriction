///|
// A caller building a Field by hand can supply either normalized ISO
// literals or typed comparison keys. Parsed schemas already use keys.
fn enum_contains(values : Array[Cell], cell : Cell, kind : FieldType) -> Bool {
  if values.contains(cell) {
    return true
  }
  guard kind is Time && cell is TemporalValue(target) else { return false }
  values.any(v => {
    v is TemporalValue(s) && temporal_order("time", s, target) == Some(0)
  })
}

///|
fn enum_member_matches(cell : Cell, field : Field) -> Bool {
  let kind = field.kind
  match (cell, kind) {
    (TextValue(_), Text | Any)
    | (IntegerValue(_) | BigIntegerValue(_), Integer)
    | (BooleanValue(_), Boolean) => true
    (NumberValue(n), Number) => n.is_finite()
    (ExactNumberValue(_), Number) => true
    (SpecialNumber(token), Number) => ["NaN", "INF", "-INF"].contains(token)
    (TemporalValue(raw), Date | Time | DateTime | Year | YearMonth) =>
      temporal_domain_allows(field.format, raw) &&
      is_canonical_temporal(kind_label(kind), raw, format=field.format)
    (TemporalValue(raw), Duration) => cast_duration(raw) is Ok(_)
    (StructuredValue(raw), GeoPoint) => {
      let value = @json.parse(raw) catch { _ => return false }
      geopoint_json(value, "array") is Ok(_)
    }
    (StructuredValue(raw), GeoJson) => {
      let value = @json.parse(raw, preserve_number_repr=true) catch {
        _ => return false
      }
      if field.format == "topojson" || field.format == TopoObject {
        cast_topo_object(value, field.format) is Ok(_)
      } else {
        geojson_cell(value) is Ok(_)
      }
    }
    (StructuredValue(raw), ObjectValueType | ArrayValueType) =>
      cast_cell(raw, kind, []) is Ok(_)
    _ => false
  }
}

///|
fn parse_enum(
  value : Json,
  field : Field,
  resource : String,
  errors : Array[Diagnostic],
) -> Array[Cell]? {
  if value is Null {
    return None
  }
  if value is Array(items) && !items.is_empty() {
    let result = []
    for item in items {
      if cast_field_json(item, field, []) is Ok(cell) &&
        enum_member_matches(cell, field) {
        result.push(cell)
        continue
      }
      errors.push(
        issue(
          "descriptor",
          resource,
          0,
          field.name,
          "enum entry must match the field type",
        ),
      )
      return None
    }
    return Some(result)
  }
  errors.push(
    issue(
      "descriptor",
      resource,
      0,
      field.name,
      "enum requires a nonempty array",
    ),
  )
  None
}
