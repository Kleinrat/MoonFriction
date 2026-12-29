///|
/// Each batch has a valid date followed by two invalid values.
fn read_dates(
  name : String,
  format : String,
  values : Array[String],
  expected : String,
  ambiguous~ : Bool = false,
) -> Unit {
  let descriptor : Json = {
    "fields": [
      { "name": "day", "type": "date", "format": Json::string(format) },
    ],
  }
  let text = descriptor.stringify()
  for
    policy in [@core.FieldPolicy::Frictionless5, @core.FieldPolicy::Reference5] {
    guard policy.parse_table_schema(text) is Ok(schema) else {
      abort("\{name} rejected at schema parsing")
    }
    let warnings = @core.ImportWarnings::new()
    let report = schema.validate(name, ["day"], values.map(v => [v]), warnings~)
    guard report.table.rows[0] == [TemporalValue(expected)] else {
      abort("\{name} expected \{expected} at row 1")
    }
    let issues = report.errors.map(e => (e.resource, e.field, e.row, e.code))
    guard issues == [(name, "day", 2, "type"), (name, "day", 3, "type")] else {
      abort("\{name} expected type errors only on rows 2 and 3")
    }
    let notes = warnings
      .examples()
      .map(w => (w.0.resource, w.0.field, w.0.row, w.0.code))
    if ambiguous {
      guard warnings.count() == 1L &&
        notes == [(name, "day", 1, "date-week-ambiguous")] else {
        abort("\{name} expected one week warning at row 1")
      }
    } else if warnings.count() != 0L {
      abort("\{name} unexpected warning")
    }
  }
  if ambiguous {
    guard @core.FieldPolicy::StrictV1.parse_table_schema(text) is Err(errors) &&
      errors.map(e => (e.field, e.row, e.code)) == [("day", 0, "unsupported")] else {
      abort("\{name} expected StrictV1 to reject the ambiguous schema")
    }
  }
  let note = if ambiguous {
    " date-week-ambiguous StrictV1=unsupported"
  } else {
    ""
  }
  println("\{name} \{expected} type=2,3\{note}")
}

///|
fn main {
  read_dates(
    "capital-e",
    "%Y-Été-%m-%d",
    ["2024-été-02-29", "2023-été-02-29", "2024-ete-02-29"],
    "2024-02-29",
  )
  read_dates(
    "cyrillic",
    "%Y ГОД %m %d",
    ["2024 год 02 29", "2023 год 02 29", "2024 гол 02 29"],
    "2024-02-29",
  )
  read_dates(
    "letter-sharp-s",
    "%Y.ß.%m.%d",
    ["2024.ẞ.02.29", "2023.ẞ.02.29", "2024.SS.02.29"],
    "2024-02-29",
  )
  read_dates(
    "fold",
    "%d Ö %Y %m",
    ["29 ö 2024 02", "29 ö 2023 02", "29 o 2024 02"],
    "2024-02-29",
  )
  read_dates(
    "no-weekday",
    "%U",
    ["05", "54", "X"],
    "1900-01-01",
    ambiguous=true,
  )
  read_dates(
    "week-mixed",
    "%G-W%V-%u %W",
    ["2024-W09-4 11", "2024-W09-8 11", "2024-W09-4 54"],
    "1900-03-15",
    ambiguous=true,
  )
  read_dates(
    "digit-modifier",
    "%Y-%m-%e",
    ["2024-02- 9", "2023-02-29", "2024-02- 0"],
    "2024-02-09",
  )
}
