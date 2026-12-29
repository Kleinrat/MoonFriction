///|
// Work on directive pairs, so %%e is literal text and %%%e is a literal
// percent followed by a day. Both day tokens accept the same wire spellings.
fn python_day_pattern(pattern : String) -> String {
  if !pattern.contains("%e") {
    return pattern
  }
  let out = StringBuilder()
  let mut start = 0
  let mut i = 0
  while i + 1 < pattern.length() {
    if pattern.code_unit_at(i).to_int() != 37 {
      i += 1
      continue
    }
    if pattern.code_unit_at(i + 1).to_int() == 101 {
      out.write_view(pattern[start:i])
      out.write_string("%d")
      start = i + 2
    }
    i += 2
  }
  out.write_view(pattern[start:])
  out.to_string()
}

///|
// Only a successful, explicit compatibility export may materialize an
// inferred week. Keep the original non-date cell strings and missing tokens.
fn portable_week_fragment(
  text : String,
  resource : @core.Resource,
  settings : @core.TabularCsvSettings,
  columns : Array[Int32],
) -> Result[String, String] {
  guard settings.decode(resource.name, text) is Ok(part) else {
    return Err("Cannot decode CSV for portable dates")
  }
  let missing = settings.missing_values(resource.missing_values)
  let output = StringBuilder()
  fn emit(row : Array[String]) -> Result[Unit, String] {
    guard row.length() == resource.fields.length() else {
      return Err("Unexpected row width during portable date export")
    }
    for i in columns {
      if missing.contains(row[i]) {
        continue
      }
      let f = resource.fields[i]
      guard @core.normalize_temporal_format("date", row[i], f.format) is Ok(day) else {
        return Err("Cannot resolve the week for " + f.name)
      }
      if missing.contains(day) {
        return Err("Resolved date collides with a missing value in " + f.name)
      }
      row[i] = day
    }
    output.write_string(@core.encode_csv_record(row))
    Ok(())
  }
  output.write_string(@core.encode_csv_record(resource.fields.map(f => f.name)))
  if !settings.header && !part.header.is_empty() {
    if emit(part.header) is Err(message) {
      return Err(message)
    }
  }
  for row in part.rows {
    if emit(row) is Err(message) {
      return Err(message)
    }
  }
  Ok(output.to_string())
}

///|
/// Create a plan for the Node host. The caller checks the original package
/// first, refreshes byte counts and hashes, then strictly validates the copy.
/// Keep unrelated JSON (including exact numeric metadata) out of the plan.
#export_name("portable_date_plan_json")
pub fn portable_date_plan_json(descriptor : String, data : String) -> String {
  fn failure(reason : String) -> String {
    ({ "error": reason } : Json).stringify()
  }
  guard @core.FieldPolicy::Frictionless5.parse_mixed_descriptor(descriptor)
    is Ok(parsed) else {
    return failure("Expected a resolved v1 package")
  }
  let inputs : Array[@core.TabularResourceInput] = @json.from_json(
    @json.parse(data),
  ) catch {
    _ => return failure("Expected named resources and decoded parts")
  }
  let changes : Array[Json] = []
  for index, resource in parsed.resources {
    guard inputs.get(index) is Some(input) && input.name == resource.name else {
      return failure("Input order does not match the descriptor")
    }
    let patches : Array[Json] = []
    let weeks = []
    for i, f in resource.fields {
      if !(f.kind is (Date | DateTime)) {
        continue
      }
      let format = python_day_pattern(f.format)
      if f.uses_week_fallback() {
        if !(f.kind is Date) {
          return failure(
            "Use an explicit calendar date for ambiguous datetime weeks",
          )
        }
        weeks.push(i)
        let patch : Map[String, Json] = {
          "column": @json.to_json(i),
          "format": "default",
        }
        if f.temporal_minimum is Some(day) {
          patch["minimum"] = Json::string(day)
        }
        if f.temporal_maximum is Some(day) {
          patch["maximum"] = Json::string(day)
        }
        if f.enum_values is Some(values) {
          let days = []
          for value in values {
            guard value is TemporalValue(day) else {
              return failure("Invalid date enum")
            }
            if !days.contains(day) {
              days.push(day)
            }
          }
          patch["enum"] = @json.to_json(days)
        }
        patches.push(Json::object(patch))
      } else if format != f.format {
        patches.push({
          "column": @json.to_json(i),
          "format": Json::string(format),
        })
      }
    }
    if patches.is_empty() {
      continue
    }
    let change : Map[String, Json] = {
      "index": @json.to_json(index),
      "fields": Json::array(patches),
    }
    if !weeks.is_empty() {
      guard !input.parts.is_empty() &&
        parsed.csv_settings(resource.name) is Ok(settings) else {
        return failure("Week conversion needs a local CSV resource")
      }
      let parts = []
      for text in input.parts {
        match portable_week_fragment(text, resource, settings, weeks) {
          Ok(out) => parts.push(out)
          Err(reason) => return failure(reason)
        }
      }
      change["parts"] = @json.to_json(parts)
      change["missingValues"] = @json.to_json(
        settings.missing_values(resource.missing_values),
      )
    }
    changes.push(Json::object(change))
  }
  ({ "changes": Json::array(changes) } : Json).stringify()
}
