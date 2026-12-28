///|
// Compile a per-field opt-in into Field.format, shared by both package
// validators, bound/enum parsing and schema diff. Keep the descriptor's
// standard format intact for readers which ignore extension properties.
fn temporal_policy_base(kind : String, effective : String) -> String? {
  match (kind, effective) {
    ("date", "x-moonfriction-unpadded")
    | ("year", "x-moonfriction-four-digits")
    | ("datetime", "x-moonfriction-assume-utc") => Some("default")
    ("date", "x-moonfriction-month-first")
    | ("date", "x-moonfriction-day-first") => Some("any")
    _ => None
  }
}

///|
fn resolve_temporal_policy(
  entry : Json,
  kind : FieldType,
  format : String,
  resource : String,
  name : String,
  errors : Array[Diagnostic],
) -> String {
  let key = "x-moonfriction-temporal"
  guard entry is Object(fields) && fields.get(key) is Some(policy) else {
    return format
  }
  if policy is String(choice) {
    let effective = "x-moonfriction-" + choice
    if temporal_policy_base(kind_label(kind), effective) == Some(format) {
      return effective
    }
  }
  errors.push(
    issue(
      "descriptor",
      resource,
      0,
      name,
      key +
      " requires unpadded (date/default), month-first or day-first (date/any), assume-utc (datetime/default) or four-digits (year/default)",
    ),
  )
  format
}

///|
// Apply even to canonical bounds and hand-built Field enum members.
// Other policies only add wire spellings, keeping the same logical domain.
fn temporal_domain_allows(format : String, raw : String) -> Bool {
  match format {
    ReferenceYear => raw.length() == 4 && ascii_digits(raw, 0)
    "x-moonfriction-four-digits" => raw.length() == 4
    _ => true
  }
}
