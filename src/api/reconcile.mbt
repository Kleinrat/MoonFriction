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
pub fn reconcile_csv_json(
  master : LookupCsv,
  detail : LookupCsv,
  master_keys : String,
  detail_keys : String,
  limit : Int32,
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
  match
    @core.reconcile_tables(
      master,
      columns[0],
      detail,
      columns[1],
      max_examples=limit,
    ) {
    Err(message) => lookup_error(message)
    Ok(report) =>
      (
        {
          "ok": report.matched == report.detail_rows &&
          report.duplicate_master.count == 0 &&
          report.empty_master.count == 0,
          "complete": true,
          "report": @json.to_json(report),
        } : Json).stringify()
  }
}
