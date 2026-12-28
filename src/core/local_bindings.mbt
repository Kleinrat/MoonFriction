///|
/// An optional, exact allowlist for hidden directories in a local v1 package.
/// Use the lookup table for reads only, never persist the virtual descriptor.
#derive(Debug, ToJson)
pub struct BoundPackage {
  descriptor : String
  files : Map[String, String]
}

///|
/// Bind hidden v1 file references under a reserved, collision-free virtual
/// directory. In this opt-in mode, every hidden directory reference needs an
/// exact grant. Grants cannot override the underlying v1 path policy.
/// The host remains responsible for real paths and platform filename checks.
pub fn bind_hidden_files(
  text : String,
  grants : Array[String],
) -> Result[BoundPackage, String] {
  let doc = parse_descriptor_document(text) catch {
    _ => return Err("Expected a JSON package")
  }
  guard prop(doc, "resources") is Array(items) else {
    return Err("Expected a resource array")
  }
  let aliases : Map[String, String] = Map([])
  let files : Map[String, String] = Map([])
  let prefix = "__mf_bound__"
  for i, filename in grants {
    if !local_v1_resource_path(filename) ||
      !has_hidden_folder(filename.split("/").collect()) ||
      aliases.contains(filename) {
      return Err("Invalid or duplicate hidden file grant: " + filename)
    }
    let local_name = prefix +
      "/" +
      i.to_string() +
      "/" +
      filename.split("/").collect().last().unwrap().to_owned()
    aliases[filename] = local_name
  }
  fn bind(path : String) -> Result[String, String] {
    if aliases.get(path) is Some(local_name) {
      files[local_name] = path
      return Ok(local_name)
    }
    if !local_v1_resource_path(path) ||
      !safe_resource_path(path) ||
      path.split("/").any(p => p == prefix) {
      return Err("Expected a local package file or an exact grant: " + path)
    }
    Ok(path)
  }
  for item in items {
    guard item is Object(fields) else {
      return Err("Expected a resource object")
    }
    for key in ["path", "extrapaths", "schema", "dialect"] {
      if key == "extrapaths" && !(prop(item, "scheme") is String("multipart")) {
        continue
      }
      match fields.get(key) {
        Some(String(path)) =>
          match bind(path) {
            Ok(name) => fields[key] = Json::string(name)
            Err(message) => return Err(message)
          }
        Some(Array(paths)) if key == "path" || key == "extrapaths" =>
          for i, value in paths {
            guard value is String(path) else {
              return Err("Expected a filename")
            }
            match bind(path) {
              Ok(name) => paths[i] = Json::string(name)
              Err(message) => return Err(message)
            }
          }
        _ => ()
      }
    }
  }
  if files.length() != grants.length() || files.is_empty() {
    return Err("Every hidden file grant must match an explicit local reference")
  }
  Ok({ descriptor: doc.stringify(), files, })
}
