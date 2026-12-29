///|
#derive(Debug)
pub(all) struct ForeignKey {
  fields : Array[String]
  resource : String
  reference_fields : Array[String]
}

///|
#derive(Debug)
pub(all) struct Resource {
  name : String
  path : String
  fields : Array[Field]
  missing_values : Array[String]
  primary_key : Array[String]
  foreign_keys : Array[ForeignKey]
  row_rules : Array[RowRule]
}

///|
#derive(Debug)
pub(all) struct Descriptor {
  original : Json
  resources : Array[Resource]
}

///|
fn prop(value : Json, key : String) -> Json {
  match value {
    Object(m) => m.get(key).unwrap_or(Json::null())
    _ => Json::null()
  }
}

///|
fn strings(value : Json) -> Array[String]? {
  match value {
    String(s) => Some([s])
    Array(items) => {
      let result : Array[String] = []
      for item in items {
        match item {
          String(s) => result.push(s)
          _ => return None
        }
      }
      Some(result)
    }
    _ => None
  }
}

///|
fn valid_resource_name(name : String) -> Bool {
  if name == "" {
    return false
  }
  name
  .iter()
  .all(c => {
    (c >= 'a' && c <= 'z') ||
    (c >= '0' && c <= '9') ||
    c == '_' ||
    c == '-' ||
    c == '.'
  })
}

///|
fn path_ascii_alpha(c : Char) -> Bool {
  (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')
}

///|
fn ascii_scheme_char(c : Char) -> Bool {
  path_ascii_alpha(c) ||
  (c >= '0' && c <= '9') ||
  c == '+' ||
  c == '-' ||
  c == '.'
}

///|
/// RFC 3986 scheme syntax before the first slash. A colon after a slash is a
/// POSIX filename character, not a URI scheme; `data/events:2024.csv` is local,
/// while `events:2024.csv`, `C:/data.csv` and `http://...` are not.
fn has_uri_scheme_prefix(path : String) -> Bool {
  match path.split_once(":") {
    Some((prefix, _)) => {
      if prefix.contains("/") || prefix.length() == 0 {
        return false
      }
      match prefix.get_char(0) {
        Some(first) => if !ascii_alpha(first) { return false }
        None => return false
      }
      for i = 1; i < prefix.length(); i = i + 1 {
        match prefix.get_char(i) {
          Some(c) => if !ascii_scheme_char(c) { return false }
          None => return false
        }
      }
      true
    }
    None => false
  }
}

///|
/// The general path policy allows a dot-leading filename but no hidden
/// directory. A current-directory segment is never a hidden directory.
fn has_hidden_folder(parts : Array[StringView]) -> Bool {
  for i, part in parts {
    if part != "." && part.has_prefix(".") && i + 1 < parts.length() {
      return true
    }
  }
  false
}

///|
/// Keep the conservative policy for non-package paths such as index files.
pub fn safe_resource_path(path : String) -> Bool {
  local_resource_path(path, v1=false)
}

///|
/// Data Resource v1 permits explicit local files in hidden directories.
/// This is a lexical check only. Hosts must isolate remote descriptors,
/// enforce platform filename rules and check containment after resolution.
pub fn local_v1_resource_path(path : String) -> Bool {
  local_resource_path(path, v1=true)
}

///|
/// Never treat common repository metadata or credential stores as package
/// files, even in the last component or with an explicit hidden-file grant.
fn sensitive_v1_component(part : StringView) -> Bool {
  guard part.has_prefix(".") && part != "." else { return false }
  let name = part.to_owned().to_lower()
  match name {
    ".git"
    | ".hg"
    | ".svn"
    | ".ssh"
    | ".gnupg"
    | ".aws"
    | ".azure"
    | ".kube"
    | ".docker"
    | ".config"
    | ".netrc"
    | ".npmrc"
    | ".pypirc"
    | ".git-credentials"
    | ".gitconfig"
    | ".htpasswd"
    | ".env" => true
    _ => name.has_prefix(".env.")
  }
}

///|
fn local_resource_path(path : String, v1~ : Bool) -> Bool {
  if path == "" ||
    path.has_prefix("/") ||
    path.has_suffix("/") ||
    path.contains("\\") ||
    path.contains("\u0000") ||
    path == "." ||
    path.has_suffix("/.") ||
    has_uri_scheme_prefix(path) ||
    (v1 && path.iter().any(c => c < ' ' || c == '\u007f')) {
    return false
  }
  let parts = path.split("/").collect()
  if parts.is_empty() {
    return false
  }
  for part in parts {
    if part == ".." || (v1 && sensitive_v1_component(part)) {
      return false
    }
  }
  v1 || !has_hidden_folder(parts)
}

///|
fn flag(
  value : Json,
  key : String,
  resource : String,
  name : String,
  errors : Array[Diagnostic],
) -> Bool {
  match prop(value, key) {
    Null => false
    True => true
    False => false
    _ => {
      errors.push(
        issue("descriptor", resource, 0, name, key + " must be boolean"),
      )
      false
    }
  }
}

///|
fn bound(
  value : Json,
  key : String,
  resource : String,
  name : String,
  errors : Array[Diagnostic],
) -> Double? {
  match prop(value, key) {
    Null => None
    Number(n, ..) =>
      if n.is_finite() {
        Some(n)
      } else {
        errors.push(
          issue("descriptor", resource, 0, name, key + " must be finite"),
        )
        None
      }
    _ => {
      errors.push(
        issue("descriptor", resource, 0, name, key + " must be numeric"),
      )
      None
    }
  }
}

///|
// A Double may round a fractional literal to an integer or underflow to
// negative zero. Check the decimal coefficient and scale before conversion.
fn nonnegative_integer_literal(value : Json) -> Bool {
  guard value is Number(n, repr~) && n.is_finite() && n >= 0.0 && n == n.trunc() else {
    return false
  }
  guard repr is Some(raw) else { return true }
  guard decimal_syntax(raw) else { return false }
  let exact = decimal_value(raw)
  !exact.negative && exact.exponent.compare_int(0) >= 0
}

///|
fn length_bound(
  value : Json,
  key : String,
  resource : String,
  name : String,
  errors : Array[Diagnostic],
) -> Int32? {
  match bound(value, key, resource, name, errors) {
    None => None
    Some(n) =>
      if n > 2147483647.0 || !nonnegative_integer_literal(prop(value, key)) {
        errors.push(
          issue(
            "descriptor",
            resource,
            0,
            name,
            key + " must be a nonnegative 32-bit integer",
          ),
        )
        None
      } else {
        Some(n.to_int())
      }
  }
}

///|
/// Reject ambiguous members before a package or schema becomes a map.
fn parse_descriptor_document(text : String) -> Json raise @json.ParseError {
  @json.parse(text, preserve_number_repr=true, reject_duplicate_keys=true)
}

///|
/// Parse the documented local tabular subset, preserving original metadata for export.
pub fn parse_descriptor(text : String) -> Result[Descriptor, Array[Diagnostic]] {
  FieldPolicy::StrictV1.parse_descriptor(text)
}

///|
/// Apply the caller's field policy during parsing, including bounds and enums.
pub fn FieldPolicy::parse_descriptor(
  self : FieldPolicy,
  text : String,
) -> Result[Descriptor, Array[Diagnostic]] {
  self.default_validation().parse_descriptor(text)
}

///|
/// Read this descriptor with the caller-selected field and pattern policies.
pub fn ValidationPolicy::parse_descriptor(
  self : ValidationPolicy,
  text : String,
) -> Result[Descriptor, Array[Diagnostic]] {
  let original = parse_descriptor_document(text) catch {
    _ => return Err([issue("json", "", 0, "", "Invalid JSON descriptor")])
  }
  parse_tabular_descriptor_value(original, self, mixed=false)
}

///|
/// Parse CSV/JSON tabular rules over a general v1 manifest.
pub fn parse_mixed_descriptor(
  text : String,
) -> Result[Descriptor, Array[Diagnostic]] {
  FieldPolicy::StrictV1.parse_mixed_descriptor(text)
}

///|
/// Apply the caller's field policy during parsing, including bounds and enums.
pub fn FieldPolicy::parse_mixed_descriptor(
  self : FieldPolicy,
  text : String,
) -> Result[Descriptor, Array[Diagnostic]] {
  self.default_validation().parse_mixed_descriptor(text)
}

///|
/// Read this descriptor with the caller-selected field and pattern policies.
pub fn ValidationPolicy::parse_mixed_descriptor(
  self : ValidationPolicy,
  text : String,
) -> Result[Descriptor, Array[Diagnostic]] {
  self.parse_profiled_mixed_descriptor(text, Map([]), Map([]))
}

///|
/// Validate profile schemas against the original manifest before evaluating
/// Table Schemas and dialects supplied by the host under their locator keys.
pub fn parse_profiled_mixed_descriptor(
  text : String,
  profile_schemas : Map[String, Json],
  resolved_documents : Map[String, Json],
) -> Result[Descriptor, Array[Diagnostic]] {
  FieldPolicy::StrictV1.parse_profiled_mixed_descriptor(
    text, profile_schemas, resolved_documents,
  )
}

///|
/// Apply the caller's field policy during parsing, including bounds and enums.
pub fn FieldPolicy::parse_profiled_mixed_descriptor(
  self : FieldPolicy,
  text : String,
  profile_schemas : Map[String, Json],
  resolved_documents : Map[String, Json],
) -> Result[Descriptor, Array[Diagnostic]] {
  self
  .default_validation()
  .parse_profiled_mixed_descriptor(text, profile_schemas, resolved_documents)
}

///|
/// Read this descriptor with the caller-selected field and pattern policies.
pub fn ValidationPolicy::parse_profiled_mixed_descriptor(
  self : ValidationPolicy,
  text : String,
  profile_schemas : Map[String, Json],
  resolved_documents : Map[String, Json],
) -> Result[Descriptor, Array[Diagnostic]] {
  match self.parse_data_package(text) {
    Err(errors) => Err(errors)
    Ok(descriptor) => {
      let errors = descriptor.validate_profiles(profile_schemas)
      if !errors.is_empty() {
        return Err(errors)
      }
      for resource in descriptor.resources {
        guard resource.metadata is Object(fields) else { continue }
        for field in ["schema", "dialect"] {
          if fields.get(field) is Some(String(locator)) &&
            resolved_documents.get(locator) is Some(Object(_) as document) {
            fields[field] = document
          }
        }
      }
      parse_tabular_descriptor_value(descriptor.original, self, mixed=true)
    }
  }
}

///|
fn parse_tabular_descriptor_value(
  original : Json,
  policy : ValidationPolicy,
  mixed~ : Bool,
) -> Result[Descriptor, Array[Diagnostic]] {
  if unsupported_package_standard(original) is Some(error) {
    return Err([error])
  }
  let errors : Array[Diagnostic] = []
  let resources : Array[Resource] = []
  let items = match prop(original, "resources") {
    Array(a) => a
    _ =>
      return Err([issue("descriptor", "", 0, "", "resources must be an array")])
  }
  reject_nulls(original, ["name", "profile"], "", "", errors)
  if items.is_empty() {
    errors.push(
      issue(
        "descriptor", "", 0, "", "resources must contain at least one resource",
      ),
    )
  }
  let profile = prop(original, "profile")
  if !mixed &&
    profile != Json::null() &&
    profile != Json::string("data-package") &&
    profile != Json::string("tabular-data-package") {
    errors.push(
      issue(
        "unsupported", "", 0, "", "Only data-package and tabular-data-package profiles are supported",
      ),
    )
  }
  let by_name : Map[String, Resource] = Map([])
  for item in items {
    let name = json_text(prop(item, "name")).unwrap_or("")
    reject_nulls(
      item,
      [
        "name", "path", "profile", "format", "encoding", "schema", "dialect", "compression",
        "data",
      ],
      name,
      "",
      errors,
    )
    if !valid_resource_name(name) || by_name.contains(name) {
      errors.push(
        issue(
          "descriptor", name, 0, "", "Resource names must be lowercase portable identifiers and unique",
        ),
      )
    }
    // Like a v1 path array, multipart has no single Resource.path. The
    // legacy single-file reader must reject it instead of reading part one.
    let path = if prop(item, "scheme") is String("multipart") {
      ""
    } else {
      json_text(prop(item, "path")).unwrap_or("")
    }
    if !mixed &&
      (!local_v1_resource_path(path) || prop(item, "data") != Json::null()) {
      errors.push(
        issue(
          "unsupported", name, 0, "", "Only one safe local resource path is supported, without inline data",
        ),
      )
    }
    let dialect = prop(item, "dialect")
    let dialect_check = if mixed {
      parse_tabular_csv_settings(dialect)
    } else {
      local_csv_settings(dialect)
    }
    if dialect_check is Err(message) {
      errors.push(issue("unsupported", name, 0, "dialect", message))
    }
    if prop(item, "compression") != Json::null() {
      errors.push(
        issue(
          "unsupported", name, 0, "", "Resource feature not yet supported: compression",
        ),
      )
    }
    if !mixed &&
      prop(item, "encoding") != Json::null() &&
      prop(item, "encoding") != Json::string("utf-8") {
      errors.push(
        issue("unsupported", name, 0, "", "Only utf-8 encoding is supported"),
      )
    }
    if mixed {
      if !["csv", "json"].contains(tabular_format(item)) {
        errors.push(
          issue(
            "unsupported", name, 0, "format", "Expected CSV or tabular JSON",
          ),
        )
      }
    } else if prop(item, "format") != Json::null() &&
      prop(item, "format") != Json::string("csv") {
      errors.push(
        issue(
          "unsupported", name, 0, "", "Only CSV resource format is supported",
        ),
      )
    }
    if !mixed &&
      prop(item, "profile") != Json::null() &&
      prop(item, "profile") != Json::string("tabular-data-resource") {
      errors.push(
        issue(
          "unsupported", name, 0, "", "Only tabular-data-resource profiles are supported",
        ),
      )
    }
    let schema_value = prop(item, "schema")
    let schema = parse_schema_value(schema_value, name, true, errors, policy)
    let resource : Resource = {
      name,
      path,
      fields: schema.fields,
      missing_values: schema.missing_values,
      primary_key: schema.primary_key,
      foreign_keys: schema.foreign_keys,
      row_rules: schema.row_rules,
    }
    resources.push(resource)
    by_name[name] = resource
  }
  for r in resources {
    let table : Table = { name: r.name, fields: r.fields, rows: [], }
    if !r.primary_key.is_empty() {
      for e in validate_primary_key(table, r.primary_key) {
        errors.push(e)
      }
    }
    for key in r.foreign_keys {
      match by_name.get(key.resource) {
        None =>
          errors.push(
            issue(
              "foreign-key-schema",
              r.name,
              0,
              "",
              "Unknown reference resource: " + key.resource,
            ),
          )
        Some(t) =>
          if bind_foreign_key(
              table,
              key.fields,
              { name: t.name, fields: t.fields, rows: [], },
              key.reference_fields,
            )
            is Err(e) {
            errors.push(e)
          }
      }
    }
  }
  if errors.is_empty() {
    Ok({ original, resources, })
  } else {
    Err(errors)
  }
}

///|
fn json_text(value : Json) -> String? {
  match value {
    String(s) => Some(s)
    _ => None
  }
}

///|
fn reject_nulls(
  value : Json,
  keys : Array[String],
  resource : String,
  field : String,
  errors : Array[Diagnostic],
) -> Unit {
  if value is Object(values) {
    for key in keys {
      if values.get(key) is Some(Null) {
        errors.push(
          issue(
            "descriptor",
            resource,
            0,
            field,
            key + " cannot be explicit null",
          ),
        )
      }
    }
  }
}
