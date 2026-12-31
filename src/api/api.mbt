///|
#derive(@json.FromJson)
priv struct CsvInput {
  name : String
  csv : String
}

///|
#derive(@json.FromJson)
priv struct BundleInput {
  descriptor : Json
  resources : Array[CsvInput]
}

///|
#export_name("bind_hidden_files_json")
pub fn bind_hidden_files_json(text : String, grants : String) -> String {
  let names : Array[String] = @json.from_json(@json.parse(grants)) catch {
    _ =>
      return ({ "error": "Expected an array of explicit filenames" } : Json).stringify()
  }
  match @core.bind_hidden_files(text, names) {
    Ok(plan) => @json.to_json(plan).stringify()
    Err(message) => ({ "error": message } : Json).stringify()
  }
}

///|
#export_name("local_v1_resource_path")
pub fn local_v1_resource_path(path : String) -> Bool {
  @core.local_v1_resource_path(path)
}

///|
#export_name("safe_resource_path")
pub fn safe_resource_path(path : String) -> Bool {
  @core.safe_resource_path(path)
}

///|
#export_name("inspect_json")
pub fn inspect_json(text : String) -> String {
  match @core.parse_descriptor(text) {
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(d) =>
      (
        {
          "ok": true,
          "resources": @json.to_json(
            d.resources.map(r => ({ "name": r.name, "path": r.path } : Json)),
          ),
        } : Json).stringify()
  }
}

///|
fn descriptor_document(text : String) -> Json? {
  let value = @json.parse(
    text,
    preserve_number_repr=true,
    reject_duplicate_keys=true,
  ) catch {
    _ => return None
  }
  Some(value)
}

///|
/// Check the source before a host resolves references and rewrites the JSON.
/// This checks syntax and unique member names, not the shape of the document.
#export_name("is_descriptor_json")
pub fn is_descriptor_json(text : String) -> Bool {
  descriptor_document(text) is Some(_)
}

///|
/// Callers expect an object and report their own input error on parse failure.
fn descriptor_envelope(text : String) -> Json {
  descriptor_document(text).unwrap_or(Json::null())
}

///|
#export_name("validate_json")
pub fn validate_json(text : String) -> String {
  let input : BundleInput = @json.from_json(descriptor_envelope(text)) catch {
    _ =>
      return (
        {
          "ok": false,
          "errors": [
            {
              "code": "input",
              "message": "Expected descriptor and resource CSV strings",
            },
          ],
        } : Json).stringify()
  }
  let d = match @core.parse_descriptor(input.descriptor.stringify()) {
    Err(errors) =>
      return ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(d) => d
  }
  let tables : Array[@core.InputTable] = []
  for r in input.resources {
    let parsed = d.csv_settings(r.name).bind(s => s.decode(r.name, r.csv))
    match parsed {
      Ok(t) => tables.push(t)
      Err(message) =>
        return (
          {
            "ok": false,
            "errors": [
              { "code": "csv", "resource": r.name, "message": message },
            ],
          } : Json).stringify()
    }
  }
  package_result(@core.validate_package(d, tables))
}

///|
fn package_result(
  report : @core.PackageReport,
  render? : (@core.Diagnostic) -> Json,
  relationships? : Json,
  warnings? : @core.ImportWarnings,
) -> String {
  let value : Json = {
    "ok": report.valid(),
    "errors": match render {
      Some(f) => Json::array(report.errors.map(f))
      None => @json.to_json(report.errors)
    },
    "resources": @json.to_json(
      report.tables.map(t => {
        ({ "name": t.name, "rows": t.rows.length() } : Json)
      }),
    ),
  }
  if warnings is Some(sample) && render is Some(show) {
    attach_warnings(value, sample, (e, _) => show(e))
  }
  if relationships is Some(details) && value is Object(fields) {
    fields["relationships"] = details
  }
  value.stringify()
}

///|
#derive(@json.FromJson)
priv struct JsonBatch {
  name : String
  text : String
}

///|
#export_name("validate_json_files")
pub fn validate_json_files(descriptor : String, batches : String) -> String {
  let d = match @core.parse_descriptor(descriptor) {
    Err(errors) =>
      return ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(d) => d
  }
  let files : Array[JsonBatch] = @json.from_json(@json.parse(batches)) catch {
    _ =>
      return (
        {
          "ok": false,
          "errors": [
            { "code": "input", "message": "Expected named JSON batches" },
          ],
        } : Json).stringify()
  }
  let tables = []
  for file in files {
    match @core.input_from_json(file.name, file.text) {
      Ok(t) => tables.push(t)
      Err(message) =>
        return (
          {
            "ok": false,
            "errors": [
              { "code": "input", "resource": file.name, "message": message },
            ],
          } : Json).stringify()
    }
  }
  package_result(@core.validate_json_package(d, tables))
}

///|
#derive(@json.FromJson)
priv struct InferInput {
  package_name : String
  resource_name : String
  path : String
  csv : String
  sample_limit : Int32
}

///|
/// Infer a draft descriptor from CSV text and return it as JSON.
///
/// This is a thin boundary: all inference happens in MoonBit core. The caller
/// receives a descriptor plus explicit sampling/ambiguity hints. The input CSV
/// is never modified, and this function does not write files.
#export_name("infer_json")
pub fn infer_json(text : String) -> String {
  let input : InferInput = @json.from_json(
    @json.parse(text, preserve_number_repr=true),
  ) catch {
    _ =>
      return (
        {
          "ok": false,
          "error": "Expected package_name, resource_name, path, csv and sample_limit",
        } : Json).stringify()
  }
  let table = match @core.input_from_csv(input.resource_name, input.csv) {
    Ok(table) => table
    Err(message) =>
      return (
        {
          "ok": false,
          "errors": [
            {
              "code": "csv",
              "resource": input.resource_name,
              "message": message,
            },
          ],
        } : Json).stringify()
  }
  let inference = @core.infer_table_schema(
    table.header,
    table.rows,
    sample_limit=input.sample_limit,
  )
  let field_jsons = inference.schema.fields.map(f => {
    ({ "name": f.name, "type": @core.kind_label(f.kind) } : Json)
  })
  let schema_json : Json = ({ "fields": @json.to_json(field_jsons) } : Json)
  let descriptor : Json = (
    {
      "name": input.package_name,
      "resources": [
        {
          "name": input.resource_name,
          "path": input.path,
          "format": "csv",
          "schema": schema_json,
        },
      ],
    } : Json)
  match @core.parse_descriptor(descriptor.stringify()) {
    Err(errors) =>
      (
        {
          "ok": false,
          "errors": @json.to_json(errors),
          "hints": @json.to_json(inference.hints),
        } : Json).stringify()
    Ok(_) =>
      (
        {
          "ok": true,
          "descriptor": descriptor,
          "hints": @json.to_json(inference.hints),
          "sampled_rows": inference.sampled_rows,
          "total_rows": inference.total_rows,
        } : Json).stringify()
  }
}

///|
#export_name("schema_diff_json")
pub fn schema_diff_json(old_text : String, new_text : String) -> String {
  let schemas = []
  for (side, text) in [("old", old_text), ("new", new_text)] {
    match @core.parse_table_schema(text) {
      Err(errors) =>
        return (
          { "ok": false, "schema": side, "errors": @json.to_json(errors) } :
          Json).stringify()
      Ok(schema) => schemas.push(schema)
    }
  }
  (
    {
      "ok": true,
      "changes": @json.to_json(@core.diff_table_schemas(schemas[0], schemas[1])),
    } : Json).stringify()
}

///|
/// Host options are supplied separately from the untrusted package.
fn host_policy(
  fields : String,
  patterns : String,
) -> Result[@core.ValidationPolicy, @core.Diagnostic] {
  let field_policy : @core.FieldPolicy = match fields {
    "strict" => @core.StrictV1
    "frictionless" => @core.Frictionless5
    "reference" => @core.Reference5
    "preserve-partial" =>
      if patterns == "" || patterns == "xsd" {
        return Ok(@core.ValidationPolicy::preserve_partial())
      } else {
        return Err(policy_error("Partial preservation requires XSD patterns"))
      }
    _ =>
      return Err(
        policy_error(
          "Expected strict, frictionless, reference or preserve-partial",
        ),
      )
  }
  match patterns {
    "" => Ok(field_policy.default_validation())
    "python" => Ok(field_policy.with_patterns(@core.Python))
    "xsd" => Ok(field_policy.with_patterns(@core.Xsd))
    _ => Err(policy_error("Expected pattern mode xsd or python"))
  }
}

///|
fn policy_error(message : String) -> @core.Diagnostic {
  { code: "input", resource: "", row: 0, field: "", message, }
}

///|
fn invalid_policy(error : @core.Diagnostic) -> String {
  ({ "ok": false, "errors": @json.to_json([error]) } : Json).stringify()
}

///|
#export_name("inspect_data_package_json")
pub fn inspect_data_package_json(text : String) -> String {
  inspect_package_with_patterns_json(text, "strict", "")
}

///|
#export_name("inspect_frictionless_package_json")
pub fn inspect_frictionless_package_json(text : String) -> String {
  inspect_package_with_patterns_json(text, "frictionless", "")
}

///|
#export_name("inspect_reference_package_json")
pub fn inspect_reference_package_json(text : String) -> String {
  inspect_package_with_patterns_json(text, "reference", "")
}

///|
#export_name("inspect_package_with_patterns_json")
pub fn inspect_package_with_patterns_json(
  text : String,
  fields : String,
  patterns : String,
) -> String {
  let policy = match host_policy(fields, patterns) {
    Err(error) => return invalid_policy(error)
    Ok(value) => value
  }
  match policy.parse_data_package(text) {
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(descriptor) => {
      let resources = descriptor.resources.map(resource => {
        let summary : Json = match resource.location {
          LocalPaths(paths) =>
            {
              "name": resource.name,
              "location": "local",
              "paths": @json.to_json(paths),
            }
          RemoteUrls(urls) =>
            {
              "name": resource.name,
              "location": "remote",
              "paths": @json.to_json(urls),
            }
          InlineData(_) => { "name": resource.name, "location": "inline" }
        }
        if summary is Object(result) && resource.metadata is Object(metadata) {
          if metadata.get("schema") is Some(String(reference)) {
            result["schemaReference"] = Json::string(reference)
          }
          if metadata.get("dialect") is Some(String(reference)) {
            result["dialectReference"] = Json::string(reference)
          }
          for key in ["bytes", "hash", "encoding"] {
            if metadata.get(key) is Some(value) {
              result[key] = value
            }
          }
        }
        summary
      })
      let result : Json = { "ok": true, "resources": @json.to_json(resources) }
      let profiles = descriptor.custom_profiles()
      if !profiles.is_empty() && result is Object(fields) {
        fields["profiles"] = @json.to_json(profiles)
      }
      result.stringify()
    }
  }
}

///|
#export_name("validate_data_package_profiles_json")
pub fn validate_data_package_profiles_json(
  text : String,
  documents : String,
) -> String {
  validate_profiles_with_patterns_json(text, documents, "strict", "")
}

///|
#export_name("validate_frictionless_profiles_json")
pub fn validate_frictionless_profiles_json(
  text : String,
  documents : String,
) -> String {
  validate_profiles_with_patterns_json(text, documents, "frictionless", "")
}

///|
#export_name("validate_reference_profiles_json")
pub fn validate_reference_profiles_json(
  text : String,
  documents : String,
) -> String {
  validate_profiles_with_patterns_json(text, documents, "reference", "")
}

///|
#export_name("validate_profiles_with_patterns_json")
pub fn validate_profiles_with_patterns_json(
  text : String,
  documents : String,
  fields : String,
  patterns : String,
) -> String {
  let policy = match host_policy(fields, patterns) {
    Err(error) => return invalid_policy(error)
    Ok(value) => value
  }
  match policy.parse_data_package(text) {
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(descriptor) => {
      guard descriptor_envelope(documents) is Object(schemas) else {
        let error : Json = {
          "code": "descriptor",
          "resource": "",
          "row": 0,
          "field": "profile",
          "message": "Expected a JSON object keyed by profile identifiers or URLs",
        }
        return ({ "ok": false, "errors": Json::array([error]) } : Json).stringify()
      }
      let errors = descriptor.validate_profiles(schemas)
      ({ "ok": errors.is_empty(), "errors": @json.to_json(errors) } : Json).stringify()
    }
  }
}

///|
#export_name("check_mixed_descriptor_json")
pub fn check_mixed_descriptor_json(text : String) -> String {
  match @core.parse_mixed_descriptor(text) {
    Ok(_) => "{\"ok\":true}"
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
  }
}

///|
#export_name("validate_mixed_json")
pub fn validate_mixed_json(descriptor : String, inputs : String) -> String {
  validate_mixed_result(@core.parse_mixed_descriptor(descriptor), inputs)
}

///|
fn validate_mixed_result(
  descriptor : Result[@core.Descriptor, Array[@core.Diagnostic]],
  inputs : String,
  policy~ : @core.FieldPolicy = @core.StrictV1,
  analyze~ : Bool = false,
) -> String {
  let parsed = match descriptor {
    Ok(value) => value
    Err(errors) =>
      return ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
  }
  let sources : Array[@core.TabularResourceInput] = @json.from_json(
    @json.parse(inputs),
  ) catch {
    _ =>
      return "{\"ok\":false,\"errors\":[{\"code\":\"input\",\"message\":\"Expected named tabular resource parts\"}]}"
  }
  validate_resolved_tables(parsed, sources, analyze~, policy~)
}

///|
/// Share the physical-line and duplicate diagnostics with native hosts.
/// Inputs have already been opened and decoded by the caller.
pub fn validate_resolved_tables(
  parsed : @core.Descriptor,
  sources : Array[@core.TabularResourceInput],
  policy~ : @core.FieldPolicy = @core.StrictV1,
  analyze~ : Bool = false,
) -> String {
  let spans : Map[(String, Int32), (String, Int32, Int32)] = Map([])
  let previous : Map[(String, Int32), Int32] = Map([])
  let mut details : Json? = None
  let observer = if analyze {
    Some(fn(plan : @core.ValidationPlan, work : @core.RelationshipWork) {
      details = Some({ "plan": plan.explain(), "actual": @json.to_json(work) })
    })
  } else {
    None
  }
  let warnings = @core.ImportWarnings::new()
  let report = @core.validate_mixed_package(
    parsed,
    sources,
    policy~,
    warnings~,
    on_source=(name, row, file, first, last) => {
      spans[(name, row)] = (file, first, last)
    },
    on_duplicate=(name, row, first) => previous[(name, row)] = first,
    on_relationships?=observer,
  )
  fn location(span : (String, Int32, Int32)) -> Json {
    { "path": span.0, "startLine": span.1, "endLine": span.2 }
  }
  package_result(report, relationships?=details, warnings~, render=e => {
    let result = @json.to_json(e)
    if result is Object(fields) {
      if (e.row > 0 || e.code == "csv" || e.code == "header") &&
        spans.get((e.resource, e.row)) is Some(span) {
        fields["source"] = location(span)
      }
      if e.code == "primary-key-duplicate" &&
        previous.get((e.resource, e.row)) is Some(first) &&
        spans.get((e.resource, first)) is Some(span) {
        fields["firstOccurrence"] = location(span)
      }
    }
    result
  })
}

///|
#export_name("validate_profiled_tables_json")
pub fn validate_profiled_tables_json(
  descriptor : String,
  documents : String,
  references : String,
  inputs : String,
) -> String {
  validate_tables_with_patterns_json(
    descriptor, documents, references, inputs, "strict", "",
  )
}

///|
#export_name("validate_frictionless_tables_json")
pub fn validate_frictionless_tables_json(
  descriptor : String,
  documents : String,
  references : String,
  inputs : String,
) -> String {
  validate_tables_with_patterns_json(
    descriptor, documents, references, inputs, "frictionless", "",
  )
}

///|
#export_name("validate_reference_tables_json")
pub fn validate_reference_tables_json(
  descriptor : String,
  documents : String,
  references : String,
  inputs : String,
) -> String {
  validate_tables_with_patterns_json(
    descriptor, documents, references, inputs, "reference", "",
  )
}

///|
#export_name("validate_tables_with_patterns_json")
pub fn validate_tables_with_patterns_json(
  descriptor : String,
  documents : String,
  references : String,
  inputs : String,
  fields : String,
  patterns : String,
) -> String {
  let policy = match host_policy(fields, patterns) {
    Err(error) => return invalid_policy(error)
    Ok(value) => value
  }
  let parsed = resolved_descriptor(descriptor, documents, references, policy~)
  if inputs == "" {
    match parsed {
      Ok(_) => "{\"ok\":true}"
      Err(errors) =>
        ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    }
  } else {
    validate_mixed_result(parsed, inputs, policy=policy.fields)
  }
}

///|
fn resolved_descriptor(
  descriptor : String,
  documents : String,
  references : String,
  policy~ : @core.ValidationPolicy = @core.FieldPolicy::StrictV1.default_validation(),
) -> Result[@core.Descriptor, Array[@core.Diagnostic]] {
  guard descriptor_envelope(documents) is Object(profile_schemas) &&
    descriptor_envelope(references) is Object(resolved_documents) else {
    return Err([
      {
        code: "input",
        resource: "",
        row: 0,
        field: "",
        message: "Expected maps of profile and resource documents",
      },
    ])
  }
  policy.parse_profiled_mixed_descriptor(
    descriptor, profile_schemas, resolved_documents,
  )
}

///|
#export_name("relationship_plan_json")
pub fn relationship_plan_json(
  descriptor : String,
  documents : String,
  references : String,
  inputs : String,
  counts_json : String,
) -> String {
  let parsed = resolved_descriptor(descriptor, documents, references)
  if inputs != "" {
    return validate_mixed_result(parsed, inputs, analyze=true)
  }
  let result = match parsed {
    Err(errors) => Err(errors)
    Ok(d) => @core.ValidationPlan::new(d)
  }
  match result {
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(plan) => {
      let result : Json = { "ok": true, "plan": plan.explain() }
      if counts_json != "" && result is Object(fields) {
        let counts : Map[String, Int32] = @json.from_json(
          @json.parse(counts_json),
        ) catch {
          _ =>
            return (
              {
                "ok": false,
                "error": "Expected a JSON object of integer row counts",
              } : Json).stringify()
        }
        match plan.estimate(counts) {
          Err(message) =>
            return ({ "ok": false, "error": message } : Json).stringify()
          Ok(estimate) => fields["estimate"] = @json.to_json(estimate)
        }
      }
      result.stringify()
    }
  }
}
