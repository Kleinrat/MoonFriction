///|
priv struct ValidationFlags {
  format : String
  limit : Int32
  budget : Int32
  external : Bool
  policy : @core.ValidationPolicy
  partitions : Int32
  jsonl : String?
  temp : String?
  dialect : String?
  profiles : String?
  hidden : Array[String]
}

///|
fn unsigned_option(
  value : String,
  option : String,
  low : Int32,
  high : Int32,
) -> Int32 raise HostError {
  let message = "Expected \{option} between \{low} and \{high}"
  ensure(value.iter().all(c => c >= '0' && c <= '9'), message)
  let number = @string.parse_int(value) catch { _ => raise Invalid(message) }
  ensure(number >= low && number <= high, message)
  number
}

///|
fn validation_options(
  args : ArrayView[String],
  standalone : Bool,
) -> ValidationFlags raise HostError {
  let options : Map[String, String] = Map([])
  let hidden = []
  let mut i = 0
  while i < args.length() {
    let key = args[i]
    ensure(!options.contains(key), "Duplicate option: " + key)
    i += 1
    if key == "--external" ||
      key == "--strict" ||
      key == "--compat-frictionless" ||
      key == "--reference-frictionless" {
      options[key] = ""
      continue
    }
    ensure(
      i < args.length() && !args[i].has_prefix("--") && args[i] != "",
      "Expected value for " + key,
    )
    let value = args[i]
    i += 1
    match key {
      "--bind-hidden" if !standalone => hidden.push(value)
      "--profile-schemas" if !standalone => options[key] = value
      "--dialect" if standalone => options[key] = value
      "--pattern-mode"
      | "--memory-mib"
      | "--temp-dir"
      | "--partitions"
      | "--errors-jsonl"
      | "--max-errors"
      | "--format" => options[key] = value
      _ => raise Invalid("Unknown validation option: " + key)
    }
  }
  let external = options.contains("--external")
  ensure(
    !options.contains("--strict") || !options.contains("--compat-frictionless"),
    "--strict and --compat-frictionless cannot be combined",
  )
  ensure(
    !options.contains("--reference-frictionless") ||
    (
      !options.contains("--strict") &&
      !options.contains("--compat-frictionless")
    ),
    "--reference-frictionless cannot be combined with another import policy",
  )
  ensure(
    external ||
    (
      !options.contains("--memory-mib") &&
      !options.contains("--temp-dir") &&
      !options.contains("--partitions") &&
      !options.contains("--errors-jsonl")
    ),
    "Use --external with --memory-mib, --temp-dir, --partitions or --errors-jsonl",
  )
  ensure(
    hidden.is_empty() || !options.contains("--profile-schemas"),
    "Hidden file bindings cannot be combined with profile documents",
  )
  let format = options.get("--format").unwrap_or("json")
  ensure(
    ["json", "sarif", "text"].contains(format),
    "Expected --format json, text or sarif",
  )
  let partitions = unsigned_option(
    options.get("--partitions").unwrap_or("1"),
    "--partitions",
    1,
    16,
  )
  let mib = unsigned_option(
    options.get("--memory-mib").unwrap_or("4"),
    "--memory-mib",
    1,
    256,
  )
  ensure(
    [1, 2, 4, 8, 16].contains(partitions) && mib >= partitions,
    "Choose --partitions 1, 2, 4, 8 or 16 with at least 1 MiB per partition",
  )
  let fields : @core.FieldPolicy = if options.contains("--strict") {
    @core.StrictV1
  } else if options.contains("--reference-frictionless") {
    @core.Reference5
  } else {
    @core.Frictionless5
  }
  let policy = match options.get("--pattern-mode") {
    Some("xsd") => fields.with_patterns(@core.Xsd)
    Some("python") => fields.with_patterns(@core.Python)
    None => fields.default_validation()
    _ => raise Invalid("Expected --pattern-mode xsd or python")
  }
  {
    partitions,
    policy,
    jsonl: options.get("--errors-jsonl"),
    format,
    limit: unsigned_option(
      options.get("--max-errors").unwrap_or("100"),
      "--max-errors",
      0,
      10000,
    ),
    budget: mib * 1048576,
    external,
    temp: options.get("--temp-dir"),
    dialect: options.get("--dialect"),
    profiles: options.get("--profile-schemas"),
    hidden,
  }
}

///|
fn property(item : Json, key : String) -> String {
  match json_field(item, key) {
    Some(String(s)) => s
    Some(Number(_, ..) as n) => n.stringify()
    _ => ""
  }
}

///|
async fn report_errors(
  errors : Array[@core.Diagnostic],
  flags : ValidationFlags,
) -> Json {
  if flags.jsonl is Some(path) {
    install_diagnostics(path, file => {
      for error in errors {
        file.write(@utf8.encode(@json.to_json(error).stringify() + "\n"))
      }
    })
  }
  let kept = errors[:errors.length().min(flags.limit)].map(e => @json.to_json(e))
  {
    "ok": false,
    "complete": true,
    "error_count": errors.length(),
    "errors": Json::array(kept),
  }
}

///|
fn portable_path(path : String) -> String {
  if @path.sep == '\\' {
    path.replace_all(old="\\", new="/")
  } else {
    path
  }
}

///|
/// Windows drive-relative and root-relative paths need the current drive
/// context. Device paths also need conversion to a DOS or UNC path.
fn windows_context_path(path : String) -> Bool {
  match path {
    ['/', '/', '?', '/', ..] | ['/', '/', '.', '/', ..] => true
    ['/', '/', ..] | [_, ':', '/', ..] => false
    ['/', ..] | [_, ':', ..] => true
    _ => false
  }
}

///|
/// A lexical join would cancel "link/.." before the OS follows the link.
/// Resolve those directories first, keeping ordinary symlink spellings and
/// the original resource paths in JSON diagnostics.
async fn diagnostic_origin(origin : String) -> String {
  let path = portable_path(origin)
  let contextual = @path.sep == '\\' && windows_context_path(path)
  guard contextual || path.split("/").any(part => part == "..") else {
    return origin
  }
  let real = @fs.realpath(origin)
  if contextual || @path.Path(origin).is_absolute() {
    real
  } else {
    let base = @path.Path(@fs.realpath("."))
    @path.Path(real).relative(base~).to_string()
  }
}

///|
fn display_path(origin : String, file : String) -> String {
  let path = portable_path(joined(origin, file))
  // realpath may retain the extended-length prefix for long Windows paths.
  if @path.sep == '\\' && path.has_prefix("//?/") {
    if path.has_prefix("//?/UNC/") {
      "//" + path[8:].to_owned()
    } else {
      path[4:].to_owned()
    }
  } else if path.has_prefix("./") {
    path[2:].to_owned()
  } else {
    path
  }
}

///|
fn diagnostic_uri(path : String) -> String {
  let encoded = path.split("/").map(p => @percent.encode(p)).collect().join("/")
  if @path.sep == '\\' && path.has_prefix("//") {
    "file:" + encoded
  } else if path.has_prefix("/") {
    "file://" + encoded
  } else if @path.sep == '\\' && path.length() > 2 && path[1:3] == ":/" {
    "file:///" +
    path[:2].to_owned() +
    "/" +
    path[3:].split("/").map(p => @percent.encode(p)).collect().join("/")
  } else {
    encoded
  }
}

///|
fn diagnostic_result(e : Json, origin : String, level : String) -> Json {
  let result : Json = {
    "ruleId": property(e, "code"),
    "level": level,
    "message": { "text": property(e, "message") },
    "properties": e,
  }
  if result is Object(m) &&
    json_field(e, "source") is Some(source) &&
    json_field(source, "path") is Some(String(path)) &&
    json_field(source, "startLine") is Some(first) {
    let uri = diagnostic_uri(display_path(origin, path))
    m["locations"] = [
      {
        "physicalLocation": {
          "artifactLocation": { "uri": uri },
          "region": {
            "startLine": first,
            "endLine": json_field(source, "endLine").unwrap_or(first),
          },
        },
      },
    ]
  }
  result
}

///|
async fn render_report(data : Json, format : String, origin : String) -> String {
  if format == "schema" &&
    json_field(data, "ok") is Some(True) &&
    json_field(data, "schema") is Some(schema) {
    return schema.stringify(indent=2)
  }
  guard format == "sarif" || format == "text" else { return data.stringify() }
  let errors = match json_field(data, "errors") {
    Some(Array(items)) => items
    _ => []
  }
  let warnings = match json_field(data, "warnings") {
    Some(Array(items)) => items
    _ => []
  }
  // Schema errors can be reported before the data directory is accessed.
  let origin = if errors.any(e => json_field(e, "source") is Some(_)) ||
    warnings.any(e => json_field(e, "source") is Some(_)) {
    diagnostic_origin(origin)
  } else {
    origin
  }
  let count = json_field(data, "error_count").unwrap_or(
    @json.to_json(errors.length()),
  )
  let warning_count = json_field(data, "warning_count").unwrap_or(
    @json.to_json(warnings.length()),
  )
  if format == "sarif" {
    let results = errors.map(e => diagnostic_result(e, origin, "error"))
    for warning in warnings {
      results.push(diagnostic_result(warning, origin, "warning"))
    }
    if count is Number(total, ..) && total > errors.length().to_double() {
      results.push({
        "ruleId": "moonfriction.truncated",
        "level": "error",
        "message": {
          "text": "Showing \{errors.length()} of \{count.stringify()} errors. Increase --max-errors for more.",
        },
      })
    }
    let properties : Json = { "errorCount": count, "reported": errors.length() }
    if !warnings.is_empty() && properties is Object(props) {
      props["warningCount"] = warning_count
      props["warningsReported"] = @json.to_json(warnings.length())
    }
    return (
      {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
          {
            "tool": { "driver": { "name": "MoonFriction" } },
            "results": Json::array(results),
            "properties": properties,
          },
        ],
      } : Json).stringify()
  }
  let summary = if json_field(data, "ok") is Some(True) {
    "PASS"
  } else {
    "FAIL"
  }
  let lines = [
    "\{summary}  errors=\{count.stringify()}  shown=\{errors.length()}",
  ]
  if !warnings.is_empty() {
    lines.push(
      "warnings=\{warning_count.stringify()}  warnings_shown=\{warnings.length()}",
    )
  }
  if json_field(data, "resources") is Some(Array(tables)) {
    for table in tables {
      lines.push(property(table, "name") + "  rows=" + property(table, "rows"))
    }
  }
  fn add_line(e : Json, prefix : String) -> Unit {
    let at = match json_field(e, "source") {
      Some(s) =>
        display_path(origin, property(s, "path")) +
        ":" +
        property(s, "startLine") +
        "-" +
        property(s, "endLine")
      None => {
        let row = property(e, "row")
        let resource = property(e, "resource")
        if row != "" && row != "0" {
          resource + " row " + row
        } else {
          resource
        }
      }
    }
    let line = at +
      "  " +
      prefix +
      property(e, "code") +
      "  " +
      property(e, "field") +
      "  " +
      property(e, "message")
    // Keep untrusted filenames and values on one terminal line.
    lines.push(Json::string(line).stringify())
  }
  for e in errors {
    add_line(e, "")
  }
  for warning in warnings {
    add_line(warning, "warning  ")
  }
  lines.join("\n")
}

///|
fn json_field(item : Json, key : String) -> Json? {
  if item is Object(fields) {
    fields.get(key)
  } else {
    None
  }
}
