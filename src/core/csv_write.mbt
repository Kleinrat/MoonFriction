///|
/// Encode one record using commas, doubled quotes, and a CRLF terminator.
/// An empty field list emits no record. A singleton empty field emits a
/// quoted empty string, distinct from an empty file or a skipped blank line.
pub fn encode_csv_record(fields : Array[String]) -> String {
  if fields.is_empty() {
    return ""
  }
  let out = StringBuilder()
  for i, field in fields {
    if i > 0 {
      out.write_char(',')
    }
    // A literal leading U+FEFF in the first cell must survive a UTF-8
    // decoder that consumes an initial byte-order mark.
    if (fields.length() == 1 && field.is_empty()) ||
      (i == 0 && field.has_prefix("\uFEFF")) ||
      field.contains(",") ||
      field.contains("\"") ||
      field.contains("\r") ||
      field.contains("\n") {
      out.write_char('"')
      out.write_string(field.replace_all(old="\"", new="\"\""))
      out.write_char('"')
    } else {
      out.write_string(field)
    }
  }
  out.write_string("\r\n")
  out.to_string()
}
