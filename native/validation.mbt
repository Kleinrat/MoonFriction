///|
/// Only file access and decoding failures belong to the host. Pass the
/// original text, including number spellings and escaped keys, to the core.
async fn document_text(path : String) -> String {
  decode(read_bytes(path, 4194304), path)
}

///|
fn reference_issue(
  resource : String,
  field : String,
  message : String,
) -> @core.Diagnostic {
  { code: "descriptor", resource, field, row: 0, message, }
}

///|
async fn read_reference(
  path : String,
  locator : String,
  resource : String,
  field : String,
) -> Result[Json, @core.Diagnostic] {
  let text = document_text(path)
  let value = @json.parse(
    text,
    preserve_number_repr=true,
    reject_duplicate_keys=true,
  ) catch {
    _ =>
      return Err(
        reference_issue(
          resource,
          field,
          "Invalid JSON or duplicate member in " + locator,
        ),
      )
  }
  guard value is Object(_) else {
    return Err(
      reference_issue(resource, field, "Expected a JSON object in " + locator),
    )
  }
  Ok(value)
}

///|
priv struct PackageFiles {
  tables : @core.Descriptor
  resources : Array[@core.DataResource]
  base : String
  bindings : Map[String, String]
}

///|
async fn validate_package(path : String, flags : ValidationFlags) -> Json {
  let base = @fs.realpath(directory(path))
  let mut text = document_text(path)
  let bindings = if flags.hidden.is_empty() {
    Map([])
  } else {
    match @core.bind_hidden_files(text, flags.hidden) {
      Err(message) => {
        // Binding runs before package validation. Keep malformed JSON a
        // descriptor finding while invalid grants remain argument errors.
        if !@api.is_descriptor_json(text) &&
          flags.policy.parse_data_package(text) is Err(errors) {
          return report_errors(errors, flags)
        }
        raise Invalid(message)
      }
      Ok(plan) => {
        text = plan.descriptor
        plan.files
      }
    }
  }
  let manifest = match flags.policy.parse_data_package(text) {
    Err(errors) => return report_errors(errors, flags)
    Ok(manifest) => manifest
  }
  let profiles = match flags.profiles {
    None => Map([])
    Some(file) => {
      let source = document_text(file)
      let map = @json.parse(
        source,
        preserve_number_repr=true,
        reject_duplicate_keys=true,
      ) catch {
        _ => {
          // A malformed option file is a configuration error. A second
          // syntax check distinguishes ambiguous keys without using their
          // values or relying on a particular JSON parser error message.
          ignore(@json.parse(source)) catch {
            e => raise Invalid("Invalid JSON in " + file + ": " + e.to_string())
          }
          return report_errors(
            [
              reference_issue(
                "", "profile", "Invalid JSON or duplicate member in --profile-schemas",
              ),
            ],
            flags,
          )
        }
      }
      guard map is Object(profiles) else {
        raise Invalid("--profile-schemas requires a JSON object")
      }
      profiles
    }
  }
  // A profile applies to the original manifest. Check it before opening
  // referenced files, so an unrelated I/O failure cannot mask the finding.
  if !manifest.custom_profiles().is_empty() {
    let errors = manifest.validate_profiles(profiles)
    if !errors.is_empty() {
      return report_errors(errors, flags)
    }
  }
  let refs : Map[String, Json] = Map([])
  let mut budget = 16777216
  for r in manifest.resources {
    ensure(
      !(r.location is RemoteUrls(_)),
      "Offline validation requires local or inline data: " + r.name,
    )
    for key in ["schema", "dialect"] {
      if json_field(r.metadata, key) is Some(String(name)) &&
        !refs.contains(name) {
        let source = contained(base, name, bindings~, v1=true)
        let locator = bindings.get(name).unwrap_or(name)
        let value = match read_reference(source, locator, r.name, key) {
          Ok(document) => document
          Err(error) => return report_errors([error], flags)
        }
        budget -= value.stringify().length()
        ensure(budget >= 0, "Too many reference documents")
        refs[name] = value
      }
    }
  }
  match flags.policy.parse_profiled_mixed_descriptor(text, profiles, refs) {
    Err(errors) => report_errors(errors, flags)
    Ok(tables) =>
      run_validation(
        { base, tables, bindings, resources: manifest.resources, },
        flags,
      )
  }
}

///|
async fn validate_schema(
  schema : String,
  data : String,
  flags : ValidationFlags,
) -> Json {
  let source = document_text(schema)
  match flags.policy.parse_table_schema(source) {
    Err(errors) => return report_errors(errors, flags)
    Ok(parsed) =>
      if parsed.foreign_keys.any(fk => fk.resource != "") {
        return report_errors(
          [
            {
              code: "foreign-key-scope",
              resource: "",
              row: 0,
              field: "",
              message: "Validate a data package to check references to another resource",
            },
          ],
          flags,
        )
      }
  }
  let rules = @json.parse(
    source,
    preserve_number_repr=true,
    reject_duplicate_keys=true,
  )
  let dialect = match flags.dialect {
    Some(path) =>
      match read_reference(path, path, "table", "dialect") {
        Ok(document) => document
        Err(error) => return report_errors([error], flags)
      }
    None => Json::empty_object()
  }
  let name = @path.Path(data).basename().to_owned()
  let file = if @core.safe_resource_path(name) { name } else { "./" + name }
  let text = (
    {
      "resources": [
        {
          "name": "table",
          "path": file,
          "schema": rules,
          "dialect": dialect,
          "format": "csv",
        },
      ],
    } : Json).stringify()
  let tables = match flags.policy.parse_mixed_descriptor(text) {
    Err(errors) => return report_errors(errors, flags)
    Ok(tables) => tables
  }
  let manifest = flags.policy.parse_data_package(text).unwrap()
  let base = @fs.realpath(directory(data))
  run_validation(
    { base, tables, bindings: Map([]), resources: manifest.resources, },
    flags,
  )
}

///|
/// A resource hash covers raw parts in order, before removing BOMs or decoding.
/// MD5 is provided only for reading existing Data Resource checksums.
priv enum ResourceDigest {
  NoChecksum
  Sha256(@sha256.Digest, String)
  LegacyMd5(@md5.Digest, String)
}

///|
fn ResourceDigest::new(
  r : @core.DataResource,
) -> ResourceDigest raise HostError {
  guard json_field(r.metadata, "hash") is Some(String(raw)) else {
    return NoChecksum
  }
  match raw.to_lower().split(":").collect() {
    ["sha256", s] if s.length() == 64 =>
      Sha256(@sha256.Digest::new(), s.to_owned())
    [s] | ["md5", s] if s.length() == 32 =>
      LegacyMd5(@md5.Digest::new(), s.to_owned())
    _ => raise Invalid("Expected sha256:HEX or a v1 MD5 checksum for " + r.name)
  }
}

///|
fn ResourceDigest::add(self : ResourceDigest, bytes : BytesView) -> Unit {
  match self {
    NoChecksum => ()
    Sha256(hash, _) =>
      for b in bytes {
        hash.write(b)
      }
    LegacyMd5(hash, _) =>
      for b in bytes {
        hash.write(b)
      }
  }
}

///|
fn ResourceDigest::finish(
  self : ResourceDigest,
  r : @core.DataResource,
  size : Int64,
) -> Unit raise HostError {
  if json_field(r.metadata, "bytes") is Some(Number(n, ..)) {
    ensure(n == size.to_double(), "Resource size mismatch: " + r.name)
  }
  let ok = match self {
    NoChecksum => true
    Sha256(hash, expected) => hash.check_sum() == expected
    LegacyMd5(hash, expected) => hash.check_sum() == expected
  }
  ensure(ok, "Resource checksum mismatch: " + r.name)
}

///|
fn resource_encoding(r : @core.DataResource) -> String {
  let encoding = match json_field(r.metadata, "encoding") {
    Some(String(name)) => name.to_lower()
    _ => "utf-8"
  }
  // Normalize Python codec labels only at the shared decoding boundary.
  match encoding {
    "utf-8-sig" => "utf-8"
    "utf-16-le" => "utf-16le"
    "utf-16-be" => "utf-16be"
    _ => encoding
  }
}

///|
/// Resolve a signature once per physical part. A reversed signature must not
/// turn newline code units into ordinary text in a headerless file.
fn part_encoding(
  bytes : BytesView,
  requested : String,
  path : String,
) -> String raise HostError {
  match requested {
    "utf-16" | "utf-16le" | "utf-16be" => {
      let signed = match bytes {
        [.. b"\xff\xfe", ..] => "utf-16le"
        [.. b"\xfe\xff", ..] => "utf-16be"
        _ => return if requested == "utf-16" { "utf-16le" } else { requested }
      }
      ensure(
        requested == "utf-16" || requested == signed,
        "Byte order mark contradicts " + requested + " in " + path,
      )
      signed
    }
    _ => requested
  }
}

///|
fn decode_part(
  data : Bytes,
  name : String,
  encoding : String,
) -> String raise HostError {
  let encoding = part_encoding(data[:], encoding, name)
  match encoding {
    "utf8" | "utf-8" => decode(data, name, strip_bom=false)
    "utf-16" | "utf-16le" | "utf-16be" =>
      @utf16.decode(
        data,
        ignore_bom=false,
        endianness=if encoding == "utf-16be" { Big } else { Little },
      ) catch {
        _ => raise Invalid("Expected " + encoding + " in " + name)
      }
    _ => raise Invalid("Unsupported encoding " + encoding + " in " + name)
  }
}

///|
async fn run_validation(bundle : PackageFiles, flags : ValidationFlags) -> Json {
  if flags.external {
    return external_validation(bundle, flags)
  }
  let inputs : Array[@core.TabularResourceInput] = []
  let mut remaining = 67108864
  for resource in bundle.resources {
    let parts = []
    if resource.location is LocalPaths(paths) {
      let hash = ResourceDigest::new(resource)
      let mut total = 0L
      for name in paths {
        let path = contained(
          bundle.base,
          name,
          bindings=bundle.bindings,
          v1=true,
        )
        let data = read_bytes(path, remaining.min(16777216))
        remaining -= data.length()
        total += data.length().to_int64()
        hash.add(data)
        let relative = bundle.bindings.get(name).unwrap_or(name)
        parts.push(decode_part(data, relative, resource_encoding(resource)))
      }
      hash.finish(resource, total)
    }
    inputs.push({ name: resource.name, parts, })
  }
  let output = @json.parse(
    @api.validate_resolved_tables(
      bundle.tables,
      inputs,
      policy=flags.policy.fields,
    ),
  )
  if output is Object(fields) && fields.get("errors") is Some(Array(errors)) {
    fields["complete"] = true
    fields["error_count"] = @json.to_json(errors.length())
    if errors.length() > flags.limit {
      fields["errors"] = Json::array(errors[:flags.limit].to_owned())
    }
    if !bundle.bindings.is_empty() {
      for group in ["errors", "warnings"] {
        guard fields.get(group) is Some(Array(items)) else { continue }
        for e in items {
          for key in ["source", "firstOccurrence"] {
            if json_field(e, key) is Some(Object(span)) &&
              span.get("path") is Some(String(path)) &&
              bundle.bindings.get(path) is Some(real) {
              span["path"] = Json::string(real)
            }
          }
        }
      }
    }
  }
  output
}

///|
/// Read the entire CSV for syntax and width, keeping at most 100 sample rows.
/// The schema-only output can be piped to a file and read by validate-schema.
async fn infer_csv(path : String) -> Json {
  let mut header = []
  let sample = []
  let mut sampled_size = 0
  let session = @api.open_record_scan(
    path,
    1048576,
    columns => header = Array::from_fixed_array(columns),
    (fields, _, _, row) => {
      if row <= 100 && sampled_size <= 4194304 {
        for value in fields {
          sampled_size += value.length() + 1
        }
        sample.push(Array::from_fixed_array(fields))
      }
    },
  )
  let source = @fs.open(regular(path), mode=ReadOnly)
  defer source.close()
  let before = source.mtime()
  let size = source.size()
  let mut position = 0L
  while position < size {
    let remaining = size - position
    let raw = source.peek_exactly(
      if remaining > 4096L {
        4096
      } else {
        remaining.to_int()
      },
    )
    let (used, text) = decoded_chunk(
      raw,
      "utf-8",
      path,
      position == 0L,
      remaining <= 4096L,
    )
    source.drop_exactly(used)
    position += used.to_int64()
    if !@api.push_csv_chunk(session, text) {
      break
    }
    ensure(
      header.length() <= 4096 && sampled_size <= 4194304,
      "Inference sample exceeds 4096 columns or 4 Mi characters",
    )
  }
  let result = @json.parse(@api.finish_csv_stream(session))
  ensure(
    before.equal(source.mtime()) &&
    size == source.size() &&
    before.equal(@fs.mtime(path, follow_symlink=false)),
    "CSV changed while inferring: " + path,
  )
  ensure(
    header.length() <= 4096 && sampled_size <= 4194304,
    "Inference sample exceeds 4096 columns or 4 Mi characters",
  )
  guard json_field(result, "ok") is Some(True) else {
    raise Invalid(path + ": " + result.stringify())
  }
  let rows = json_field(result, "rows").unwrap_or(0)
  let inference = @core.infer_table_schema(header, sample)
  let fields = inference.schema.fields.map(f => {
    ({ "name": f.name, "type": @core.kind_label(f.kind) } : Json)
  })
  let schema : Json = { "fields": Json::array(fields) }
  ensure(
    @core.parse_table_schema(schema.stringify()) is Ok(_),
    "Inferred field names cannot be represented by Table Schema",
  )
  let hints = inference.hints.copy()
  if rows is Number(n, ..) && n > 100.0 {
    hints.push({
      field: "",
      message: "仅采样前 100 条，请复核推断类型",
    })
  }
  {
    "ok": true,
    "complete": true,
    "schema": schema,
    "sampled_rows": inference.sampled_rows,
    "total_rows": rows,
    "hints": @json.to_json(hints),
  }
}

///|
async fn regular(path : String) -> String {
  ensure(
    @fs.kind(path, follow_symlink=false) == Regular,
    "Expected a regular file: " + path,
  )
  path
}
