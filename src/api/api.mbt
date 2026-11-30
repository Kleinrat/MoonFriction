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
pub fn validate_json(text : String) -> String {
  let input : BundleInput = @json.from_json(
    @json.parse(text, preserve_number_repr=true),
  ) catch {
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
    let parsed = match d.csv_dialect(r.name) {
      Ok(dialect) => @core.input_from_csv(r.name, r.csv, dialect~)
      // Package validation reports unexpected input names.
      Err(_) => @core.input_from_csv(r.name, r.csv)
    }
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
) -> String {
  (
    {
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
    } : Json).stringify()
}

///|
#derive(@json.FromJson)
priv struct JsonBatch {
  name : String
  text : String
}

///|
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
pub fn inspect_data_package_json(text : String) -> String {
  match @core.parse_data_package(text) {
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
pub fn validate_data_package_profiles_json(
  text : String,
  documents : String,
) -> String {
  match @core.parse_data_package(text) {
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    Ok(descriptor) => {
      guard (@json.parse(documents, preserve_number_repr=true) catch {
          _ => Json::null()
        })
        is Object(schemas) else {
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
pub fn check_mixed_descriptor_json(text : String) -> String {
  match @core.parse_mixed_descriptor(text) {
    Ok(_) => "{\"ok\":true}"
    Err(errors) =>
      ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
  }
}

///|
pub fn validate_mixed_json(descriptor : String, inputs : String) -> String {
  validate_mixed_result(@core.parse_mixed_descriptor(descriptor), inputs)
}

///|
fn validate_mixed_result(
  descriptor : Result[@core.Descriptor, Array[@core.Diagnostic]],
  inputs : String,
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
  let spans : Map[(String, Int32), (String, Int32, Int32)] = Map([])
  let previous : Map[(String, Int32), Int32] = Map([])
  let report = @core.validate_mixed_package(
    parsed,
    sources,
    on_source=(name, row, file, first, last) => {
      spans[(name, row)] = (file, first, last)
    },
    on_duplicate=(name, row, first) => previous[(name, row)] = first,
  )
  fn location(span : (String, Int32, Int32)) -> Json {
    { "path": span.0, "startLine": span.1, "endLine": span.2 }
  }
  package_result(report, render=e => {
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
pub fn validate_profiled_tables_json(
  descriptor : String,
  documents : String,
  references : String,
  inputs : String,
) -> String {
  guard (@json.parse(documents, preserve_number_repr=true) catch {
      _ => Json::null()
    })
    is Object(profile_schemas) &&
    (@json.parse(references, preserve_number_repr=true) catch {
      _ => Json::null()
    })
    is Object(resolved_documents) else {
    return "{\"ok\":false,\"errors\":[{\"code\":\"input\",\"message\":\"Expected maps of profile and resource documents\"}]}"
  }
  let parsed = @core.parse_profiled_mixed_descriptor(
    descriptor, profile_schemas, resolved_documents,
  )
  if inputs == "" {
    match parsed {
      Ok(_) => "{\"ok\":true}"
      Err(errors) =>
        ({ "ok": false, "errors": @json.to_json(errors) } : Json).stringify()
    }
  } else {
    validate_mixed_result(parsed, inputs)
  }
}
