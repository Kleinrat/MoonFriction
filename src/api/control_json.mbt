///|
/// Control files contain counts and zero-based indexes, never fractional
/// measurements. Keep integral decimal and exponent spellings, but reject
/// fractions even when converting to Double would round them to an integer.
/// Input must already be a syntactically valid JSON number token.
fn exact_plan_number(raw : String) -> Bool {
  let mut start = if raw.has_prefix("-") { 1 } else { 0 }
  let mut point = -1
  let mut last = -1
  let mut digits = 0
  while start < raw.length() {
    match raw.code_unit_at(start).to_int() {
      46 => point = digits
      69 | 101 => break
      n => {
        digits += 1
        if n != 48 {
          last = digits
        }
      }
    }
    start += 1
  }
  if last < 0 {
    return true
  }
  if point == -1 {
    point = digits
  }
  if start == raw.length() {
    return point >= last
  }
  start += 1
  let sign = raw.code_unit_at(start).to_int()
  if sign == 43 || sign == 45 {
    start += 1
  }
  let mut exponent = 0
  // Beyond the token length, additional digits cannot change the decision.
  while start < raw.length() && exponent < raw.length() {
    exponent = exponent * 10 + raw.code_unit_at(start).to_int() - 48
    start += 1
  }
  if sign == 45 {
    point - last >= exponent
  } else {
    point - last >= -exponent
  }
}

///|
fn valid_control_number(value : Json) -> Bool {
  guard value is Number(n, repr~) &&
    n.is_finite() &&
    n >= 0.0 &&
    n <= 9007199254740991.0 &&
    n == n.trunc() else {
    return false
  }
  match repr {
    Some(raw) => exact_plan_number(raw)
    None => true
  }
}

///|
/// Check the raw spelling before the JavaScript host converts indexes to numbers.
#export_name("is_plan_integer")
pub fn is_plan_integer(text : String) -> Bool {
  let value = @json.parse(text, preserve_number_repr=true) catch {
    _ => return false
  }
  valid_control_number(value)
}

///|
fn check_control(value : Json, depth : Int32) -> Bool {
  match value {
    Object(m) => depth < 64 && m.values().all(v => check_control(v, depth + 1))
    Array(a) => depth < 64 && a.iter().all(v => check_control(v, depth + 1))
    Number(_, ..) => valid_control_number(value)
    _ => true
  }
}

///|
/// For trace plans, event contracts and MFD1 metadata only. Data values and
/// Frictionless descriptors have different numeric semantics.
pub fn parse_control_json(text : String) -> Result[Json, String] {
  let value = @json.parse(
    text,
    reject_duplicate_keys=true,
    preserve_number_repr=true,
  ) catch {
    e => return Err(e.to_string())
  }
  if check_control(value, 0) {
    Ok(value)
  } else {
    Err(
      "Expected exact nonnegative control integers and at most 64 nested levels",
    )
  }
}
