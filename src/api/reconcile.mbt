///|
pub struct LookupCsv {
  priv value : Result[@core.LookupTable, String]
}

///|
#export_name("open_lookup_csv")
pub fn open_lookup_csv(name : String, csv : String) -> LookupCsv {
  { value: @core.LookupTable::from_csv(name, csv), }
}

///|
fn lookup_error(message : String) -> String {
  ({ "ok": false, "complete": false, "message": message } : Json).stringify()
}

///|
#export_name("lookup_columns_json")
pub fn lookup_columns_json(file : LookupCsv) -> String {
  match file.value {
    Err(message) => lookup_error(message)
    Ok(table) =>
      ({ "ok": true, "columns": @json.to_json(table.columns()) } : Json).stringify()
  }
}

///|
#export_name("lookup_preview_json")
pub fn lookup_preview_json(file : LookupCsv, keys : String) -> String {
  let table = match file.value {
    Ok(t) => t
    Err(e) => return lookup_error(e)
  }
  let columns : Array[String] = @json.from_json(@json.parse(keys)) catch {
    _ => return lookup_error("Invalid key columns")
  }
  match table.preview_keys(columns) {
    Ok(preview) =>
      ({ "ok": true, "preview": @json.to_json(preview) } : Json).stringify()
    Err(e) => lookup_error(e)
  }
}

///|
#export_name("reconcile_csv_json")
pub fn reconcile_csv_json(
  master : LookupCsv,
  detail : LookupCsv,
  master_keys : String,
  detail_keys : String,
  limit : Int32,
) -> String {
  reconcile_csv_options(
    master, detail, master_keys, detail_keys, limit, false, false,
  )
}

///|
#export_name("reconcile_csv_options")
pub fn reconcile_csv_options(
  master : LookupCsv,
  detail : LookupCsv,
  master_keys : String,
  detail_keys : String,
  limit : Int32,
  trim_keys : Bool,
  as_csv : Bool,
) -> String {
  let format = if as_csv { IssueCsv } else { Summary(limit) }
  reconcile_output(master, detail, master_keys, detail_keys, trim_keys, format)
}

///|
#export_name("write_reconcile_csv_sarif")
pub fn write_reconcile_csv_sarif(
  master : LookupCsv,
  detail : LookupCsv,
  master_keys : String,
  detail_keys : String,
  trim_keys : Bool,
  master_uri : String,
  detail_uri : String,
  write_chunk : (String) -> Unit,
) -> String {
  reconcile_output(
    master,
    detail,
    master_keys,
    detail_keys,
    trim_keys,
    Sarif(master_uri, detail_uri, write_chunk),
  )
}

///|
priv enum LookupOutput {
  Summary(Int32)
  IssueCsv
  Sarif(String, String, (String) -> Unit)
}

///|
fn reconcile_output(
  master : LookupCsv,
  detail : LookupCsv,
  master_keys : String,
  detail_keys : String,
  trim_keys : Bool,
  format : LookupOutput,
) -> String {
  let master = match master.value {
    Ok(table) => table
    Err(message) => return lookup_error(message)
  }
  let detail = match detail.value {
    Ok(table) => table
    Err(message) => return lookup_error(message)
  }
  let columns : Array[Array[String]] = []
  for text in [master_keys, detail_keys] {
    let keys : Array[String] = @json.from_json(@json.parse(text)) catch {
      _ => return lookup_error("Expected a JSON array of column names")
    }
    columns.push(keys)
  }
  match format {
    Sarif(master_uri, detail_uri, write_chunk) =>
      match
        @core.write_reconcile_issue_sarif(
          master,
          columns[0],
          detail,
          columns[1],
          write_chunk,
          master_uri~,
          detail_uri~,
          trim_keys~,
        ) {
        Ok(clean) => ({ "ok": clean, "complete": true } : Json).stringify()
        Err(e) => lookup_error(e)
      }
    IssueCsv =>
      match
        @core.reconcile_issue_csv(
          master,
          columns[0],
          detail,
          columns[1],
          trim_keys~,
        ) {
        Ok((csv, clean)) =>
          ({ "ok": clean, "complete": true, "csv": csv } : Json).stringify()
        Err(e) => lookup_error(e)
      }
    Summary(limit) =>
      match
        @core.reconcile_tables(
          master,
          columns[0],
          detail,
          columns[1],
          max_examples=limit,
          trim_keys~,
        ) {
        Err(message) => lookup_error(message)
        Ok(report) =>
          (
            {
              "ok": report.is_clean(),
              "complete": true,
              "report": @json.to_json(report),
            } : Json).stringify()
      }
  }
}
