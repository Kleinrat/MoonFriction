///|
/// One text per path, in descriptor order. Inline resources take no parts.
#derive(Debug, @json.FromJson)
pub(all) struct TabularResourceInput {
  name : String
  parts : Array[String]
}

///|
/// Use delimiter and line_terminator for the resolved separators. For dialects
/// that CsvDialect cannot represent, dialect.supported() is false, so passing
/// just that projection to input_from_csv cannot silently change the parse.
pub struct TabularCsvSettings {
  dialect : CsvDialect
  delimiter : String
  line_terminator : String?
  escape : Char?
  double_quote : Bool
  header : Bool
  null_sequence : String?
  comment : Char?
  skip_space : Bool
  case_sensitive : Bool
}

///|
/// Frictionless 5 exports the seven CSV controls under dialect.csv. Resolve
/// them on a copy so profile checks and serialization see the original JSON.
fn tabular_csv_fields(value : Json) -> Result[Map[String, Json], String] {
  if unsupported_standard(value, "", "$schema") is Some(error) {
    return Err(error.message)
  }
  let fields = match value {
    Null => return Ok(Map([]))
    Object(fields) => fields
    _ => return Err("Expected a resolved CSV dialect object")
  }
  guard fields.get("csv") is Some(csv) else { return Ok(fields) }
  guard csv is Object(controls) else {
    return Err("Expected an object for dialect.csv")
  }
  let resolved = fields.copy()
  resolved.remove("csv")
  for key, setting in controls {
    match key {
      "delimiter"
      | "lineTerminator"
      | "quoteChar"
      | "doubleQuote"
      | "escapeChar"
      | "nullSequence"
      | "skipInitialSpace" => ()
      _ => return Err("Unsupported CSV dialect option: csv." + key)
    }
    if fields.contains(key) {
      return Err("CSV option declared in both dialect and dialect.csv: " + key)
    }
    resolved[key] = setting
  }
  Ok(resolved)
}

///|
pub fn parse_tabular_csv_settings(
  value : Json,
) -> Result[TabularCsvSettings, String] {
  let fields = match tabular_csv_fields(value) {
    Ok(settings) => settings
    Err(message) => return Err(message)
  }
  let mut delimiter = ","
  let mut terminator = None
  let mut quote = '"'
  let mut header = true
  let mut case_sensitive = false
  let mut null_sequence = None
  let mut comment = None
  let mut skip_space = false
  let mut double_quote = true
  let mut escape = None
  for key, setting in fields {
    match (key, setting) {
      // Descriptive fields stay on the outer dialect. Frictionless allows
      // slash in dialect names. This identifier is never opened as a path.
      ("name", String(s)) if valid_resource_name(
          s.replace_all(old="/", new="_"),
        ) => ()
      ("title" | "description", String(_)) => ()
      ("nullSequence", String(s)) => null_sequence = Some(s)
      ("header", True | False) => header = setting is True
      ("caseSensitiveHeader", True | False) => case_sensitive = setting is True
      // Preserve the existing universal-newline contract for these two
      // legacy settings. All other explicit record sequences are literal.
      ("lineTerminator", String("\n" | "\r\n")) => ()
      ("lineTerminator", String(s)) if !s.is_empty() => terminator = Some(s)
      ("doubleQuote", True | False) => double_quote = setting is True
      ("escapeChar", String(s)) if s.length() == 1 &&
        csv_syntax_char(s.iter().next().unwrap()) => escape = s.iter().next()
      ("skipInitialSpace", True | False) => skip_space = setting is True
      ("commentChar", String(s)) if s.length() == 1 &&
        csv_syntax_char(s.iter().next().unwrap()) => comment = s.iter().next()
      ("csvddfVersion", Number(n, ..)) if n == 1.0 || n == 1.1 || n == 1.2 => ()
      ("delimiter", String(s)) if !s.is_empty() => delimiter = s
      ("quoteChar", String(s)) if s.length() == 1 &&
        csv_syntax_char(s.iter().next().unwrap()) =>
        quote = s.iter().next().unwrap()
      _ => return Err("Unsupported CSV dialect option or value: " + key)
    }
  }
  if escape is Some(_) && fields.contains("quoteChar") {
    return Err("CSV escapeChar and explicit quoteChar are mutually exclusive")
  }
  if escape is Some(c) && (c == quote || comment == Some(c)) {
    return Err("CSV escapeChar conflicts with the quote or comment character")
  }
  if delimiter.contains("\r") || delimiter.contains("\n") {
    return Err("CSV delimiter cannot contain CR or LF")
  }
  if terminator is Some(t) &&
    (delimiter.has_prefix(t) || t.has_prefix(delimiter)) {
    return Err(
      "CSV delimiter and lineTerminator cannot be prefixes of one another",
    )
  }
  let extended = delimiter.length() != 1 || terminator is Some(_)
  for token in [delimiter, terminator.unwrap_or("\n")] {
    // Bounded lookahead, including a near-match at every input character.
    if token.length() > 256 {
      return Err("CSV separator exceeds 256 UTF-16 code units")
    }
    for c in token.iter() {
      if c == '\uFEFF' || c == quote || escape == Some(c) {
        return Err(
          "CSV separator conflicts with BOM, quote or escape character",
        )
      }
    }
    if extended &&
      (comment == token.iter().next() || (skip_space && token.has_prefix(" "))) {
      return Err("CSV separator conflicts with commentChar or skipInitialSpace")
    }
  }
  let dialect : CsvDialect = {
    delimiter: if extended {
      '\uFEFF'
    } else {
      delimiter.iter().next().unwrap()
    },
    quote_char: quote,
  }
  Ok({
    dialect,
    delimiter,
    line_terminator: terminator,
    escape,
    double_quote,
    header,
    case_sensitive,
    null_sequence,
    comment,
    skip_space,
  })
}

///|
/// Decode physical CSV records, exposing the first record as InputTable.header.
/// Package validation applies schema headers and headerless-resource policy.
pub fn TabularCsvSettings::decode(
  self : TabularCsvSettings,
  name : String,
  text : String,
) -> Result[InputTable, String] {
  self.decode_records(name, text)
}

///|
fn TabularCsvSettings::decode_records(
  self : TabularCsvSettings,
  name : String,
  text : String,
  on_span? : (Int32, Int32) -> Unit,
) -> Result[InputTable, String] {
  if !self.dialect.supported() {
    return decode_token_csv(self, name, text, on_span?)
  }
  csv_input(
    name,
    text,
    self.dialect,
    self.comment,
    self.skip_space,
    escape=self.escape,
    double_quote=self.double_quote,
    on_span?,
  )
}

///|
pub fn TabularCsvSettings::matches_header(
  self : TabularCsvSettings,
  header : Array[String],
  names : Array[String],
) -> Bool {
  if self.case_sensitive {
    header == names
  } else {
    header.map(s => s.to_lower()) == names.map(s => s.to_lower())
  }
}

///|
pub fn TabularCsvSettings::missing_values(
  self : TabularCsvSettings,
  values : Array[String],
) -> Array[String] {
  match self.null_sequence {
    Some(marker) => values + [marker]
    None => values
  }
}

///|
fn tabular_format(item : Json) -> String {
  match prop(item, "format") {
    String(name) => name.to_lower()
    _ => {
      let media = json_text(prop(item, "mediatype")).unwrap_or("")
      let paths = resource_paths(item).unwrap_or([])
      if prop(item, "data") is Array(_) ||
        media == "application/json" ||
        (!paths.is_empty() && paths.all(p => p.to_lower().has_suffix(".json"))) {
        "json"
      } else {
        "csv"
      }
    }
  }
}

///|
fn csv_table_from_parts(
  name : String,
  parts : Array[String],
  names : Array[String],
  settings : TabularCsvSettings,
  locate? : (Int32, Int32, Int32, Int32) -> Unit,
  recovery? : (Int32, Int32) -> CsvRecordReader,
) -> Result[InputTable, Diagnostic] {
  let rows = []
  if parts.is_empty() {
    return Err(issue("csv", name, 0, "", "At least one CSV part is required"))
  }
  for index, text in parts {
    if locate is Some(emit) {
      emit(0, index, 1, 1)
    }
    let mut local_row = if settings.header { 0 } else { 1 }
    let offset = rows.length()
    let mut logical = 0
    fn on_span(first : Int32, last : Int32) -> Unit {
      logical = if local_row == 0 { 0 } else { offset + local_row }
      if locate is Some(emit) {
        emit(logical, index, first, last)
      }
      local_row += 1
    }
    let decoded = match recovery {
      Some(make) =>
        decode_token_csv(
          settings,
          name,
          text,
          on_span~,
          reader=make(index, offset),
        )
      None => settings.decode_records(name, text, on_span~)
    }
    let part = match decoded {
      Ok(table) => table
      Err(message) =>
        return Err(
          issue(
            "csv",
            name,
            logical,
            "",
            "CSV part " + (index + 1).to_string() + ": " + message,
          ),
        )
    }
    // No callback means there was no physical record (empty or comments
    // only). A blank or malformed header has its own span and diagnostic.
    if settings.header && local_row == 0 {
      return Err(
        issue(
          "header",
          name,
          0,
          "",
          "CSV part " + (index + 1).to_string() + ": No CSV header found",
        ),
      )
    }
    if settings.header && !settings.matches_header(part.header, names) {
      return Err(
        issue(
          "header",
          name,
          0,
          "",
          "CSV part " +
          (index + 1).to_string() +
          ": header must match schema fields in order",
        ),
      )
    }
    if !settings.header && !part.header.is_empty() {
      rows.push(part.header)
    }
    for row in part.rows {
      rows.push(row)
    }
  }
  Ok({ name, header: names, rows, })
}

///|
fn inline_json_table(
  name : String,
  value : Json,
  names : Array[String],
) -> Result[JsonInputTable, String] {
  match json_input_value(name, value) {
    Ok(table) if table.mode is ArrayRows && !table.rows.is_empty() => {
      guard table.rows[0] == @json.to_json(names) else {
        return Err("First inline JSON array must be the schema header")
      }
      Ok({ ..table, rows: table.rows[1:].to_owned(), })
    }
    result => result
  }
}

///|
fn json_table_from_parts(
  name : String,
  parts : Array[String],
) -> Result[JsonInputTable, String] {
  let rows = []
  for index, text in parts {
    let content = if text.has_prefix("\uFEFF") {
      text[1:].to_owned()
    } else {
      text
    }
    let value = @json.parse(content, preserve_number_repr=true) catch {
      _ =>
        return Err(
          "JSON part " + (index + 1).to_string() + ": Invalid JSON row data",
        )
    }
    guard value is Array(part) else {
      return Err(
        "JSON part " + (index + 1).to_string() + ": Expected an array of rows",
      )
    }
    for row in part {
      rows.push(row)
    }
  }
  json_input_value(name, Json::array(rows))
}

///|
/// Validate CSV and JSON resources together, ensuring every constraint and
/// foreign key sees the complete logical table across all parts.
/// Supply the same policy as when parsing the descriptor. Only Reference5
/// recovers malformed quotes. Pass warnings to review any recovered records.
pub fn validate_mixed_package(
  descriptor : Descriptor,
  inputs : Array[TabularResourceInput],
  warnings? : ImportWarnings,
  policy~ : FieldPolicy = StrictV1,
  on_source? : (String, Int32, String, Int32, Int32) -> Unit,
  on_duplicate? : (String, Int32, Int32) -> Unit,
  on_relationships? : (ValidationPlan, RelationshipWork) -> Unit,
) -> PackageReport {
  let metadata = Map([])
  if prop(descriptor.original, "resources") is Array(resources) {
    for resource in resources {
      if prop(resource, "name") is String(name) {
        metadata[name] = resource
      }
    }
  }
  validate_inputs(
    descriptor,
    inputs,
    input => input.name,
    (resource, input) => {
      let item = metadata.get(resource.name).unwrap_or(Json::null())
      let table : Table = {
        name: resource.name,
        fields: resource.fields,
        rows: [],
      }
      fn failure(code : String, message : String) -> TableReport {
        {
          table,
          errors: [
            { code, resource: resource.name, row: 0, field: "", message, },
          ],
        }
      }
      let paths = resource_paths(item).unwrap_or([])
      if input.parts.length() != paths.length() {
        return failure(
          "input",
          "Expected one input per path in order (" +
          paths.length().to_string() +
          "), got " +
          input.parts.length().to_string(),
        )
      }
      let inline = prop(item, "data")
      let names = resource.fields.map(field => field.name)
      if tabular_format(item) == "json" {
        let result = if inline is Null {
          json_table_from_parts(input.name, input.parts)
        } else if inline is String(text) {
          let value = @json.parse(text, preserve_number_repr=true) catch {
            _ => return failure("input", "Invalid inline JSON row data")
          }
          inline_json_table(input.name, value, names)
        } else {
          inline_json_table(input.name, inline, names)
        }
        match result {
          Ok(t) =>
            validate_json_table(
              resource.name,
              resource.fields,
              t,
              missing_values=resource.missing_values,
              row_rules=resource.row_rules,
              warnings?,
            )
          Err(message) => failure("input", message)
        }
      } else {
        let parts = match inline {
          String(text) => [text]
          Null => input.parts
          _ => return failure("csv", "Inline CSV must be a string")
        }
        let settings = match parse_tabular_csv_settings(prop(item, "dialect")) {
          Ok(settings) => settings
          Err(message) => return failure("csv", message)
        }
        let locate = on_source.map(emit => {
          fn(row : Int32, part : Int32, start : Int32, end : Int32) {
            let file = paths.get(part).unwrap_or(resource.name)
            emit(resource.name, row, file, start, end)
          }
        })
        let recovery = if policy is Reference5 {
          Some(fn(part : Int32, offset : Int32) {
            reference_csv_reader(
              settings,
              resource.name,
              names,
              part,
              offset,
              warnings,
              path=paths.get(part).unwrap_or(resource.name),
            )
          })
        } else {
          None
        }
        match
          csv_table_from_parts(
            resource.name,
            parts,
            names,
            settings,
            locate?,
            recovery?,
          ) {
          Ok(t) =>
            validate_table(
              resource.name,
              resource.fields,
              t.header,
              t.rows,
              missing_values=settings.missing_values(resource.missing_values),
              row_rules=resource.row_rules,
              warnings?,
            )
          Err(error) => { table, errors: [error], }
        }
      }
    },
    on_duplicate?,
    on_relationships?,
  )
}
