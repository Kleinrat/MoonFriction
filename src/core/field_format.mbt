///|
#derive(Debug)
pub(all) struct NumericFormat {
  bare : Bool
  decimal : String
  group : String?
}

///|
#derive(Debug)
pub(all) struct BooleanTokens {
  truthy : Array[String]
  falsy : Array[String]
}

///|
fn boolean_tokens(
  entry : Json,
  kind : FieldType,
  resource : String,
  name : String,
  errors : Array[Diagnostic],
) -> BooleanTokens? {
  let true_values = prop(entry, "trueValues")
  let false_values = prop(entry, "falseValues")
  if true_values is Null && false_values is Null {
    return None
  }
  fn read(value : Json, default : Array[String]) -> Array[String] {
    match value {
      Null => default
      Array(_) =>
        match strings(value) {
          Some(tokens) if !tokens.is_empty() => tokens
          _ => []
        }
      _ => []
    }
  }
  let truthy = read(true_values, ["true", "True", "TRUE", "1"])
  let falsy = read(false_values, ["false", "False", "FALSE", "0"])
  if kind != Boolean ||
    truthy.is_empty() ||
    falsy.is_empty() ||
    truthy.any(value => falsy.contains(value)) {
    errors.push(
      issue(
        "descriptor", resource, 0, name, "Expected disjoint, nonempty boolean token arrays",
      ),
    )
    None
  } else {
    Some({ truthy, falsy, })
  }
}

///|
// Only fold these sign variants for unit-bearing fields. Normalizing the
// entire string would turn e.g. a superscript in a unit into another digit.
fn numeric_sign(c : Char) -> Char {
  match c {
    '−' | '－' | '﹣' => '-'
    '＋' | '﹢' => '+'
    _ => c
  }
}

///|
fn valid_numeric_separator(raw : String, strip_units : Bool) -> Bool {
  raw.iter().count() == 1 &&
  raw
  .iter()
  .all(c => {
    unicode_decimal(c) is None &&
    !['+', '-', 'e', 'E'].contains(c) &&
    (!strip_units || numeric_sign(c) == c)
  })
}

///|
fn numeric_format(
  entry : Json,
  kind : FieldType,
  resource : String,
  name : String,
  errors : Array[Diagnostic],
) -> NumericFormat? {
  let bare = prop(entry, "bareNumber")
  let decimal = prop(entry, "decimalChar")
  let group = prop(entry, "groupChar")
  if bare is Null && decimal is Null && group is Null {
    return None
  }
  // A producer may serialize its default empty grouping separator.
  let group_string = if group is String("") { None } else { json_text(group) }
  let decimal_string = json_text(decimal).unwrap_or(".")
  let valid = bare is (Null | True | False) &&
    (decimal is Null || (kind == Number && decimal is String(_))) &&
    (group is Null || (kind == Number && group is String(_))) &&
    numeric_kind(kind) &&
    valid_numeric_separator(decimal_string, bare is False) &&
    (
      group is Null ||
      (kind == Number && group is String("")) ||
      (
        group_string is Some(s) &&
        valid_numeric_separator(s, bare is False) &&
        s != decimal_string
      )
    )
  if !valid {
    errors.push(
      issue("descriptor", resource, 0, name, "Invalid numeric format options"),
    )
    return None
  }
  Some({ bare: !(bare is False), decimal: decimal_string, group: group_string, })
}

///|
fn normalize_physical_number(
  raw : String,
  format : NumericFormat,
) -> Result[String, String] {
  // Trim before grouping. A declared decimal mark takes precedence:
  // with decimalChar = " ", " 5" represents a fraction.
  let raw = match format.decimal {
    " " | "\t" | "\r" | "\n" => raw
    _ => trim_numeric_padding(raw)
  }
  let chars = raw.to_array()
  let decimal = format.decimal.to_array()[0]
  let group = format.group.map(value => value.to_array()[0])
  let mut start = 0
  let mut end = chars.length()
  fn digit(c : Char) -> Bool {
    c >= '0' && c <= '9'
  }
  if !format.bare {
    while end > 0 && chars[end - 1].is_whitespace() {
      end -= 1
    }
    let suffix_end = end
    // Exact Table Schema number tokens contain no digits. Unit stripping
    // must not erase the whole token. The integer cast still rejects them.
    if end == 3 || end == 4 {
      match raw.to_upper() {
        "INF" | "-INF" | "+INF" | "NAN" => return Ok(raw)
        _ => ()
      }
    }
    // A decimal digit at either edge belongs to the number, even when the
    // other digits are ASCII. Normalize before trimming, never via Double.
    for i in 0..<end {
      let c = chars[i]
      if c.to_int() > 127 && c != decimal && group != Some(c) {
        chars[i] = match unicode_decimal(c) {
          Some(d) => (48 + d).to_char().unwrap()
          None if c == '．' && decimal == '.' => '.'
          // Do not turn a trailing minus into an ASCII unit hyphen.
          None if numeric_sign(c) == '-' &&
            i > 0 &&
            digit(chars[i - 1]) &&
            i + 1 < end &&
            chars[i + 1].is_ascii_alphabetic() =>
            return Err("Ambiguous trailing minus sign")
          None => numeric_sign(c)
        }
      }
    }
    // Declared separators belong to the number. Preserve a leading dot
    // even in comma locales: stripping it could turn a fraction into 5.
    fn separator(c : Char) -> Bool {
      c == decimal || (group == Some(c) && !c.is_whitespace())
    }
    fn mark(c : Char) -> Bool {
      separator(c) || c == '.' || c == '．'
    }
    while start < end && !digit(chars[start]) {
      let c = chars[start]
      // Treat a period ending an alphabetic prefix as unit punctuation
      // ("Rs.95"). Currency symbols can precede a fraction ("$.95").
      let prefix_dot = start > 0 &&
        (c == '.' || c == '．') &&
        chars[start - 1].is_ascii_alphabetic() &&
        start + 1 < end &&
        digit(chars[start + 1])
      if c == '+' ||
        c == '-' ||
        (
          mark(c) &&
          !prefix_dot &&
          start + 1 < end &&
          (digit(chars[start + 1]) || mark(chars[start + 1]))
        ) {
        break
      }
      start += 1
    }
    while end > start && !digit(chars[end - 1]) {
      let c = chars[end - 1]
      if end > start + 1 {
        let before = chars[end - 2]
        if (c == '+' || c == '-') && before.is_whitespace() && end == suffix_end {
          return Err("Dangling sign after number")
        }
        // A hyphen can join a quantity to its unit (95-kg). Never
        // swallow a dangling sign or an incomplete exponent (1e-kg).
        let unit_join = c == '-' &&
          digit(before) &&
          end < suffix_end &&
          chars[end].is_ascii_alphabetic()
        // An undeclared period after the last digit is unit punctuation.
        // The scan stops at that digit, preserving any interior marks.
        if (separator(c) && (digit(before) || mark(before))) ||
          (
            (c == '+' || c == '-') &&
            !unit_join &&
            (
              digit(before) ||
              before == 'E' ||
              before == 'e' ||
              before == decimal
            )
          ) ||
          (
            (c == 'E' || c == 'e') &&
            digit(before) &&
            (end == suffix_end || chars[end].is_whitespace())
          ) {
          break
        }
      }
      end -= 1
    }
  }
  let normalized = StringBuilder()
  let mut integer_part = true
  for index = start; index < end; index = index + 1 {
    let c = chars[index]
    if group == Some(c) {
      if !integer_part ||
        index == start ||
        index + 1 == end ||
        unicode_decimal(chars[index - 1]) is None ||
        unicode_decimal(chars[index + 1]) is None {
        return Err("Invalid numeric grouping")
      }
      continue
    }
    if c == '.' && decimal != '.' {
      return Err("Value uses a different decimal separator")
    }
    if c == decimal || c == 'e' || c == 'E' {
      integer_part = false
    }
    normalized.write_char(if c == decimal { '.' } else { c })
  }
  Ok(normalized.to_string())
}

///|
fn supported_field_format(kind : FieldType, format : String) -> Bool {
  format == "default" ||
  kind == Any ||
  (temporal_kind(kind) && supports_temporal_format(kind_label(kind), format)) ||
  (kind == GeoJson && (format == "topojson" || format == TopoObject)) ||
  (kind == GeoPoint && ["array", "object"].contains(format)) ||
  (kind == Text && ["email", "uri", "binary", "uuid"].contains(format))
}

///|
fn text_format_matches(raw : String, format : String) -> Bool {
  match format {
    "default" => true
    "uuid" =>
      re"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$".execute(
        raw[:],
      )
      is Some(_)
    "binary" => valid_base64(raw)
    "email" => valid_email(raw)
    "uri" => valid_uri(raw)
    _ => false
  }
}

///|
fn cast_topo_object(value : Json, format : String) -> Result[Cell, String] {
  if format == TopoObject {
    return topojson_compatible_cell(value)
  }
  if !(prop(value, "type") is String("Topology")) &&
    topojson_compatible_cell(value) is Ok(_) {
    return Err(
      "Standalone TopoJSON geometry. Strict validation requires a complete Topology with an arc table",
    )
  }
  topojson_cell(value)
}

///|
fn cast_topo_field(
  value : Json,
  f : Field,
  warn : ((Field) -> Unit)?,
) -> Result[Cell, String] {
  let result = cast_topo_object(value, f.format)
  if f.format == TopoObject &&
    result is Ok(_) &&
    !(prop(value, "type") is String("Topology")) &&
    warn is Some(emit) {
    emit(f)
  }
  result
}

///|
fn cast_field_text(
  raw : String,
  f : Field,
  missing : Array[String],
  warn? : (Field) -> Unit,
) -> Result[Cell, String] {
  if missing.contains(raw) {
    return Ok(Missing)
  }
  if f.kind == Date &&
    f.format is (ImportDate | ImportAnyDate) &&
    warn is Some(emit) {
    let date = normalize_import_date(raw, f.format, on_fallback=fn() { emit(f) })
    return date.map(value => TemporalValue(value))
  }
  if temporal_kind(f.kind) && f.format != "default" {
    return temporal_cell_key(f.kind, raw, f.format).map(value => {
      if warn is Some(emit) &&
        (
          (f.format == LocalIso && !value.has_suffix("Z")) ||
          f.uses_week_fallback()
        ) {
        emit(f)
      }
      TemporalValue(value)
    })
  }
  if f.kind == GeoJson && (f.format == "topojson" || f.format == TopoObject) {
    let value = @json.parse(
      raw,
      preserve_number_repr=true,
      reject_duplicate_keys=true,
    ) catch {
      _ => return Err("Expected TopoJSON")
    }
    return cast_topo_field(value, f, warn)
  }
  if f.kind == GeoPoint && f.format != "default" {
    let value = @json.parse(raw, preserve_number_repr=true) catch {
      _ => return Err("Expected geopoint JSON")
    }
    return geopoint_json(value, f.format)
  }
  if f.kind == Text && !text_format_matches(raw, f.format) {
    return Err("Value does not match string format " + f.format)
  }
  if f.boolean_tokens is Some(tokens) {
    if tokens.truthy.contains(raw) {
      return Ok(BooleanValue(true))
    }
    if tokens.falsy.contains(raw) {
      return Ok(BooleanValue(false))
    }
    return Err("Expected a declared boolean token")
  }
  match f.numeric_format {
    Some(format) =>
      match normalize_physical_number(raw, format) {
        Ok(value) => cast_cell(value, f.kind, [])
        Err(message) => Err(message)
      }
    None => cast_cell(raw, f.kind, [])
  }
}

///|
// Python Frictionless 5 reads integer years directly. Keep the literal
// distinction between JSON integers and decimals such as 1.0 or 1e0.
fn cast_reference_year_number(
  value : Json,
  missing : Array[String],
) -> Result[Cell, String] {
  let raw = value.stringify()
  if missing.contains(raw) {
    return Ok(Missing)
  }
  if raw == "-0" {
    return Ok(TemporalValue("0000"))
  }
  guard raw.length() >= 1 && raw.length() <= 4 && ascii_digits(raw, 0) else {
    return Err("Expected an integer year from 0 to 9999")
  }
  Ok(TemporalValue(raw.pad_start(4, '0')))
}

///|
fn cast_field_json(
  value : Json,
  f : Field,
  missing : Array[String],
  warn? : (Field) -> Unit,
) -> Result[Cell, String] {
  match value {
    String(raw) => cast_field_text(raw, f, missing, warn?)
    Number(_) if f.kind == Year && f.format == ReferenceYear =>
      cast_reference_year_number(value, missing)
    Number(_) if f.kind == Year && f.format == "x-moonfriction-four-digits" =>
      cast_field_text(value.stringify(), f, missing)
    Object(_) if f.kind == GeoJson &&
      (f.format == "topojson" || f.format == TopoObject) =>
      cast_topo_field(value, f, warn)
    Array(_) | Object(_) if f.kind == GeoPoint => geopoint_json(value, f.format)
    _ => cast_json_cell(value, f.kind, missing)
  }
}
