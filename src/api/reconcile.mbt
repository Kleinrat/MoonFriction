///|
pub struct LookupCsv {
  priv value : Result[@core.LookupTable, String]
}

///|
pub fn open_lookup_csv(name : String, csv : String) -> LookupCsv {
  { value: @core.LookupTable::from_csv(name, csv), }
}

///|
fn lookup_error(message : String) -> String {
  ({ "ok": false, "complete": false, "message": message } : Json).stringify()
}

///|
pub fn lookup_columns_json(file : LookupCsv) -> String {
  match file.value {
    Err(message) => lookup_error(message)
    Ok(table) =>
      ({ "ok": true, "columns": @json.to_json(table.columns()) } : Json).stringify()
  }
}

///|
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
pub fn reconcile_csv_options(
  master : LookupCsv,
  detail : LookupCsv,
  master_keys : String,
  detail_keys : String,
  limit : Int32,
  trim_keys : Bool,
  as_csv : Bool,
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
  if as_csv {
    match
      @core.reconcile_issue_csv(
        master,
        columns[0],
        detail,
        columns[1],
        trim_keys~,
      ) {
      Ok((csv, clean)) =>
        return ({ "ok": clean, "complete": true, "csv": csv } : Json).stringify()
      Err(e) => return lookup_error(e)
    }
  }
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
