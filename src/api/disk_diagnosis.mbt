///|
priv struct DiskProjection {
  keys : Array[String]
  groups : Array[String]
  key_columns : Array[Int32]
  group_columns : Array[Int32]
  write : (String, Bool, String, Int32, Int32) -> Unit
}

///|
#export_name("open_diagnosis_projection")
pub fn open_diagnosis_projection(
  name : String,
  keys_json : String,
  groups_json : String,
  max_record : Int32,
  write : (String, Bool, String, Int32, Int32) -> Unit,
) -> CsvSession {
  let session = new_csv_session(name, "{}")
  let keys : Array[String] = @json.from_json(@json.parse(keys_json)) catch {
    _ => []
  }
  let groups : Array[String] = @json.from_json(@json.parse(groups_json)) catch {
    _ => []
  }
  if keys.is_empty() || groups.is_empty() || max_record < 1 {
    session.error("Expected keys, grouping columns and a positive record limit")
  }
  {
    ..session,
    record_limit: max_record,
    projection: Some({
      keys,
      groups,
      key_columns: [],
      group_columns: [],
      write,
    }),
  }
}

///|
fn CsvSession::project_disk_row(
  self : CsvSession,
  config : DiskProjection,
) -> Unit {
  if !self.saw_header {
    for
      (names, positions) in [
        (config.keys, config.key_columns),
        (config.groups, config.group_columns),
      ] {
      if @core.GroupCountAccumulator::new(self.name, self.record, names)
        is Err(message) {
        self.error(message, code="header")
        return
      }
      for name in names {
        positions.push(self.record.search(name).unwrap())
      }
    }
    self.header.append(self.record)
    self.saw_header = true
    return
  }
  if self.record.length() != self.header.length() {
    self.error("unexpected number of columns", code="row-width")
    return
  }
  let key = config.key_columns.map(i => self.record[i])
  let group = config.group_columns.map(i => self.record[i])
  if group.contains("") {
    self.error("empty grouping column", code="group-count")
    return
  }
  if self.rows == 2147483647 {
    self.error("too many rows for a 32-bit counter")
    return
  }
  (config.write)(
    @json.to_json(key).stringify(),
    key.contains(""),
    @json.to_json(group).stringify(),
    self.first_line,
    self.line,
  )
  self.rows += 1
}

///|
#export_name("new_diagnosis_merge")
pub fn new_diagnosis_merge(
  count : (String, String) -> Unit,
  event : (String, String, String, String, String, String) -> Unit,
) -> @core.CsvMergeCursor {
  @core.CsvMergeCursor::new(count, event)
}

///|
#export_name("merge_diagnosis_row")
pub fn merge_diagnosis_row(
  cursor : @core.CsvMergeCursor,
  key : String,
  blank : Bool,
  after : Bool,
  group : String,
  span : String,
) -> Unit {
  cursor.feed(key, blank, after, group, span)
}

///|
#export_name("finish_diagnosis_merge")
pub fn finish_diagnosis_merge(cursor : @core.CsvMergeCursor) -> Unit {
  cursor.finish()
}

///|
#export_name("diagnosis_balance")
pub fn diagnosis_balance(
  group_json : String,
  unchanged : Int32,
  missing : Int32,
  added : Int32,
  moved_out : Int32,
  moved_in : Int32,
  conflict_old : Int32,
  conflict_new : Int32,
  min_loss : Int32,
  min_percent : Int32,
) -> String {
  let group : Array[String] = @json.from_json(@json.parse(group_json)) catch {
    _ => []
  }
  let b : @core.CsvGroupBalance = {
    group,
    old_count: unchanged + missing + moved_out + conflict_old,
    new_count: unchanged + added + moved_in + conflict_new,
    missing,
    added,
    moved_out,
    moved_in,
    conflict_old,
    conflict_new,
  }
  (
    {
      "balance": @json.to_json(b),
      "alert": b.alert(min_loss, min_percent),
      "reason": b.loss_reason(),
    } : Json).stringify()
}
