///|
#derive(ToJson)
pub(all) struct ManifestInputRecord {
  key : Array[String]
  group : Array[String]
  lines : (Int32, Int32)
  values : Array[String]
}

///|
#derive(ToJson, @json.FromJson, Eq)
pub(all) struct ManifestPartition {
  group : Array[String]
  count : Int32
}

///|
#derive(ToJson)
pub(all) struct ManifestInputSnapshot {
  header : Array[String]
  keys : Array[String]
  groups : Array[String]
  value_columns : Array[String]
  row_count : Int32
  partitions : Array[ManifestPartition]
  records : Array[ManifestInputRecord]
}

///|
fn manifest_partitions(
  groups : Array[Array[String]],
) -> Array[ManifestPartition] {
  let counts : Map[Array[String], Int32] = Map([])
  for group in groups {
    counts.update_or_default(group, 1, n => n + 1)
  }
  let result = counts
    .iter()
    .map(fn(pair) { { group: pair.0, count: pair.1, } })
    .collect()
  result.sort_by((a, b) => compare_csv_key(a.group, b.group))
  result
}

///|
/// Parse records using the shared strict CSV parser. Raw non-key values are
/// transient inputs for the host's SHA-256, never stored in the delivery artifact.
pub fn manifest_snapshot(
  table : LookupTable,
  keys : Array[String],
  groups : Array[String],
  producer : Bool,
) -> Result[ManifestInputSnapshot, String] {
  if table.table.rows.length() > 100000 {
    return Err("Manifest supports at most 100000 data records")
  }
  if keys.is_empty() || groups.is_empty() {
    return Err("Manifest requires key and grouping columns")
  }
  let key_pos = match table.positions(keys) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let group_pos = match table.positions(groups) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let header = table.columns()
  let value_columns = header.filter(c => {
    !keys.contains(c) && !groups.contains(c)
  })
  value_columns.sort_by((a, b) => a.lexical_compare(b))
  let value_pos = match table.positions(value_columns) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let seen : Map[Array[String], (Int32, Int32)] = Map([])
  let records = []
  for i, row in table.table.rows {
    let key = key_pos.map(j => row[j])
    let group = group_pos.map(j => row[j])
    let lines = table.spans[i + 1]
    if producer {
      if key.contains("") || group.contains("") {
        return Err(
          "Empty producer key or grouping value at CSV line \{lines.0}",
        )
      }
      if seen.get(key) is Some(first) {
        return Err(
          "Duplicate producer key at CSV lines \{first.0} and \{lines.0}",
        )
      }
      seen[key] = lines
    }
    records.push({ key, group, lines, values: value_pos.map(j => row[j]), })
  }
  Ok({
    header,
    keys: keys.copy(),
    groups: groups.copy(),
    value_columns,
    row_count: records.length(),
    partitions: manifest_partitions(records.map(r => r.group)),
    records,
  })
}

///|
#derive(ToJson, @json.FromJson, Eq)
pub(all) struct ManifestRecord {
  key : Array[String]
  group : Array[String]
  lines : (Int32, Int32)
  value_sha256 : String
}

///|
#derive(ToJson, @json.FromJson)
pub(all) struct ManifestSnapshot {
  header : Array[String]
  keys : Array[String]
  groups : Array[String]
  value_columns : Array[String]
  row_count : Int32
  partitions : Array[ManifestPartition]
  records : Array[ManifestRecord]
}

///|
fn valid_manifest_digest(digest : String) -> Bool {
  guard digest.length() == 64 else { return false }
  // Only lowercase ASCII is permitted. Avoid a character iterator per node.
  for i in 0..<64 {
    let c = digest.code_unit_at(i).to_int()
    if !(c is ('0'..<='9' | 'a'..<='f')) {
      return false
    }
  }
  true
}

///|
fn unique_manifest_columns(columns : Array[String]) -> Bool {
  let seen : @hashset.HashSet[String] = @hashset.HashSet([])
  columns.iter().all(c => !c.trim().is_empty() && seen.insert_and_check(c))
}

///|
fn ManifestSnapshot::validate(
  self : ManifestSnapshot,
  producer : Bool,
) -> Result[Unit, String] {
  if self.header.is_empty() ||
    self.keys.is_empty() ||
    self.groups.is_empty() ||
    !unique_manifest_columns(self.header) ||
    !unique_manifest_columns(self.keys) ||
    !unique_manifest_columns(self.groups) ||
    !self.keys.iter().all(c => self.header.contains(c)) ||
    !self.groups.iter().all(c => self.header.contains(c)) {
    return Err("Invalid manifest column selection")
  }
  let columns = self.header.filter(c => {
    !self.keys.contains(c) && !self.groups.contains(c)
  })
  columns.sort_by((a, b) => a.lexical_compare(b))
  if columns != self.value_columns ||
    self.row_count != self.records.length() ||
    self.row_count > 100000 {
    return Err("Inconsistent manifest value columns or row count")
  }
  let mut previous_end = 0
  let seen : @hashset.HashSet[Array[String]] = @hashset.HashSet([])
  for r in self.records {
    if r.lines.0 < 2 ||
      r.lines.1 < r.lines.0 ||
      r.lines.0 <= previous_end ||
      r.key.length() != self.keys.length() ||
      r.group.length() != self.groups.length() ||
      !valid_manifest_digest(r.value_sha256) {
      return Err("Invalid manifest record/physical line span")
    }
    if producer &&
      (
        r.key.contains("") ||
        r.group.contains("") ||
        !seen.insert_and_check(r.key)
      ) {
      return Err("Manifest contains empty or duplicate producer identities")
    }
    // Columns allowed to participate in both key and partition must agree.
    for i, c in self.keys {
      if self.groups.search(c) is Some(j) && r.key[i] != r.group[j] {
        return Err("Inconsistent manifest key/partition overlap")
      }
    }
    previous_end = r.lines.1
  }
  if self.partitions != manifest_partitions(self.records.map(r => r.group)) {
    return Err("Inconsistent manifest partition counts")
  }
  Ok(())
}

///|
#derive(ToJson)
pub(all) struct ManifestGap {
  kind : String
  expected_rows : Int32
  expected_lines : (Int32, Int32)
  first_key : Array[String]
  last_key : Array[String]
  previous_received_lines : Array[(Int32, Int32)]
  next_received_lines : Array[(Int32, Int32)]
}

///|
#derive(ToJson)
pub(all) struct ManifestRecordChange {
  key : Array[String]
  expected : ManifestRecord
  received : ManifestRecord
}

///|
#derive(ToJson)
pub(all) struct ManifestAmbiguity {
  key : Array[String]
  reason : String
  expected : Array[ManifestRecord]
  received : Array[ManifestRecord]
}

///|
#derive(ToJson)
pub(all) struct ManifestPartitionBalance {
  group : Array[String]
  expected_count : Int32
  received_count : Int32
  missing_count : Int32
  added_count : Int32
  moved_out : Int32
  moved_in : Int32
  ambiguous_expected : Int32
  ambiguous_received : Int32
  disappeared : Bool
  count_offset : Bool
}

///|
#derive(ToJson)
pub(all) struct ManifestRekeySuspicion {
  hypothesis : String
  expected : Array[ManifestRecord]
  received : Array[ManifestRecord]
  ambiguous : Bool
}

///|
#derive(ToJson)
pub(all) struct ManifestVerification {
  expected_rows : Int32
  received_rows : Int32
  expected_header : Array[String]
  received_header : Array[String]
  value_comparison_available : Bool
  missing : Array[ManifestRecord]
  added : Array[ManifestRecord]
  moved : Array[ManifestRecordChange]
  value_changed : Array[ManifestRecordChange]
  ambiguous : Array[ManifestAmbiguity]
  group_balances : Array[ManifestPartitionBalance]
  missing_ranges : Array[ManifestGap]
  missing_sequences : Array[ManifestSequence]
  rekey_suspicions : Array[ManifestRekeySuspicion]
  prefix_truncation_candidate : Bool
}

///|
pub fn ManifestVerification::is_clean(self : ManifestVerification) -> Bool {
  self.expected_header == self.received_header &&
  self.missing.is_empty() &&
  self.added.is_empty() &&
  self.moved.is_empty() &&
  self.value_changed.is_empty() &&
  self.ambiguous.is_empty()
}

///|
fn manifest_record_index(
  records : Array[ManifestRecord],
) -> Map[Array[String], Array[ManifestRecord]] {
  let index : Map[Array[String], Array[ManifestRecord]] = Map([])
  for row in records {
    if index.get(row.key) is Some(bucket) {
      bucket.push(row)
    } else {
      index[row.key] = [row]
    }
  }
  index
}

///|
fn manifest_row_counts(
  records : Array[ManifestRecord],
) -> Map[Array[String], Int32] {
  let result : Map[Array[String], Int32] = Map([])
  for row in records {
    result.update_or_default(row.group, 1, n => n + 1)
  }
  result
}

///|
fn manifest_value_index(
  records : Array[ManifestRecord],
) -> Map[Array[String], Array[ManifestRecord]] {
  let index : Map[Array[String], Array[ManifestRecord]] = Map([])
  for row in records {
    let signature = row.group.copy()
    signature.push(row.value_sha256)
    if index.get(signature) is Some(bucket) {
      bucket.push(row)
    } else {
      index[signature] = [row]
    }
  }
  index
}

///|
pub fn verify_csv_manifest(
  expected : ManifestSnapshot,
  received : ManifestSnapshot,
) -> Result[ManifestVerification, String] {
  if expected.validate(true) is Err(e) {
    return Err(e)
  }
  if received.validate(false) is Err(e) {
    return Err(e)
  }
  if expected.keys != received.keys || expected.groups != received.groups {
    return Err("Manifest and received key/group configuration differs")
  }
  let comparable = expected.value_columns == received.value_columns
  let prior = manifest_record_index(expected.records)
  let current = manifest_record_index(received.records)
  let missing = []
  let added = []
  let moved = []
  let value_changed = []
  let ambiguous = []
  let mut prefix = !received.records.is_empty() &&
    received.records.length() < expected.records.length() &&
    comparable &&
    expected.header == received.header
  let mut i = 0
  while i < received.records.length() && prefix {
    let a = expected.records[i]
    let b = received.records[i]
    prefix = a.key == b.key &&
      a.group == b.group &&
      a.value_sha256 == b.value_sha256
    i += 1
  }
  for r in expected.records {
    let found = current.get(r.key).unwrap_or([])
    if found.is_empty() {
      missing.push(r)
    } else if found.length() == 1 {
      let b = found[0]
      let change = { key: r.key, expected: r, received: b, }
      if r.group != b.group {
        moved.push(change)
      }
      if comparable && r.value_sha256 != b.value_sha256 {
        value_changed.push(change)
      }
    } else {
      ambiguous.push({
        key: r.key,
        reason: "duplicate_key",
        expected: [r],
        received: found,
      })
    }
  }
  let seen : @hashset.HashSet[Array[String]] = @hashset.HashSet([])
  for r in received.records {
    if !prior.contains(r.key) && seen.insert_and_check(r.key) {
      let matches = current[r.key]
      if r.key.contains("") || matches.length() > 1 {
        ambiguous.push({
          key: r.key,
          reason: if r.key.contains("") {
            "empty_key"
          } else {
            "duplicate_key"
          },
          expected: [],
          received: matches,
        })
      } else {
        added.push(r)
      }
    }
  }
  let old_counts = manifest_row_counts(expected.records)
  let new_counts = manifest_row_counts(received.records)
  let losses = manifest_row_counts(missing)
  let gains = manifest_row_counts(added)
  let out = manifest_row_counts(moved.map(c => c.expected))
  let incoming = manifest_row_counts(moved.map(c => c.received))
  let ambiguous_old = []
  let ambiguous_new = []
  for a in ambiguous {
    for row in a.expected {
      ambiguous_old.push(row)
    }
    for row in a.received {
      ambiguous_new.push(row)
    }
  }
  let conflict_old = manifest_row_counts(ambiguous_old)
  let conflict_new = manifest_row_counts(ambiguous_new)
  let groups = old_counts.keys().collect()
  for group in new_counts.keys() {
    if !old_counts.contains(group) {
      groups.push(group)
    }
  }
  groups.sort_by(compare_csv_key)
  let group_balances = groups.map(group => {
    let count1 = old_counts.get(group).unwrap_or(0)
    let count2 = new_counts.get(group).unwrap_or(0)
    let loss = losses.get(group).unwrap_or(0)
    let gain = gains.get(group).unwrap_or(0)
    let moved_out = out.get(group).unwrap_or(0)
    let moved_in = incoming.get(group).unwrap_or(0)
    {
      group,
      expected_count: count1,
      received_count: count2,
      missing_count: loss,
      added_count: gain,
      moved_out,
      moved_in,
      ambiguous_expected: conflict_old.get(group).unwrap_or(0),
      ambiguous_received: conflict_new.get(group).unwrap_or(0),
      disappeared: count1 > 0 && count2 == 0,
      count_offset: loss > 0 && count2 >= count1,
    }
  })
  let ranges = []
  let mut pos = 0
  let mut previous = []
  while pos < expected.records.length() {
    let r = expected.records[pos]
    let matching = current.get(r.key).unwrap_or([])
    if !matching.is_empty() {
      previous = matching.map(row => row.lines)
      pos += 1
      continue
    }
    let start = pos
    while pos < expected.records.length() &&
          !current.contains(expected.records[pos].key) {
      pos += 1
    }
    let end = expected.records[pos - 1]
    let next = if pos < expected.records.length() {
      current.get(expected.records[pos].key).unwrap_or([]).map(row => row.lines)
    } else {
      []
    }
    ranges.push({
      kind: if pos == expected.records.length() {
        "end_gap"
      } else if start == 0 {
        "start_gap"
      } else {
        "internal_gap"
      },
      expected_rows: pos - start,
      expected_lines: (r.lines.0, end.lines.1),
      first_key: r.key,
      last_key: end.key,
      previous_received_lines: previous,
      next_received_lines: next,
    })
  }
  let rekey_suspicions = []
  if comparable && !expected.value_columns.is_empty() {
    let gone = manifest_value_index(missing)
    let new = manifest_value_index(added)
    let signatures = gone.keys().collect()
    signatures.sort_by(compare_csv_key)
    for signature in signatures {
      if new.get(signature) is Some(candidates) {
        let from = gone[signature]
        rekey_suspicions.push({
          hypothesis: "same_partition_and_non_key_fingerprint_possible_rekey",
          expected: from,
          received: candidates,
          ambiguous: from.length() != 1 || candidates.length() != 1,
        })
      }
    }
  }
  Ok({
    expected_rows: expected.row_count,
    received_rows: received.row_count,
    expected_header: expected.header,
    received_header: received.header,
    value_comparison_available: comparable,
    missing,
    added,
    moved,
    value_changed,
    ambiguous,
    group_balances,
    missing_ranges: ranges,
    missing_sequences: manifest_sequences(missing),
    rekey_suspicions,
    prefix_truncation_candidate: prefix,
  })
}

///|
/// A run of missing numeric identifiers within one partition. Never fill
/// holes in the producer's own numbering or combine different digit widths.
#derive(ToJson)
pub(all) struct ManifestSequence {
  group : Array[String]
  first_key : Array[String]
  last_key : Array[String]
  count : Int32
}

///|
fn next_decimal_token(a : String, b : String) -> Bool {
  let mut carry = 1
  for i = a.length() - 1; i >= 0; i = i - 1 {
    let x = a.code_unit_at(i).to_int() - 48 + carry
    if b.code_unit_at(i).to_int() != 48 + x % 10 {
      return false
    }
    carry = x / 10
  }
  carry == 0
}

///|
fn manifest_sequences(
  missing : Array[ManifestRecord],
) -> Array[ManifestSequence] {
  let rows = missing.filter(r => {
    let number = r.key[r.key.length() - 1]
    !number.is_empty() && number.iter().all(c => c >= '0' && c <= '9')
  })
  if rows.is_empty() {
    return []
  }
  let last = rows[0].key.length() - 1
  fn series(a : ManifestRecord, b : ManifestRecord) -> Int32 {
    let group_order = compare_csv_key(a.group, b.group)
    if group_order != 0 {
      return group_order
    }
    for i in 0..<last {
      let order = a.key[i].lexical_compare(b.key[i])
      if order != 0 {
        return order
      }
    }
    a.key[last].length() - b.key[last].length()
  }
  rows.sort_by((a, b) => {
    let order = series(a, b)
    if order == 0 {
      a.key[last].lexical_compare(b.key[last])
    } else {
      order
    }
  })
  let result = []
  let mut start = 0
  for i in 1..<=rows.length() {
    if i == rows.length() ||
      series(rows[start], rows[i]) != 0 ||
      !next_decimal_token(rows[i - 1].key[last], rows[i].key[last]) {
      if i - start >= 2 {
        result.push({
          group: rows[start].group,
          first_key: rows[start].key,
          last_key: rows[i - 1].key,
          count: i - start,
        })
      }
      start = i
    }
  }
  result
}
