///|
/// A master record names two parties. Details refer to a party in the
/// record and can optionally be reconciled to a pair of declared totals.
/// All components are compared as exact text. No trimming or aliasing.
#derive(ToJson, @json.FromJson)
pub(all) struct EventAuditRule {
  keys : Array[String]
  references : Array[String]
  parties : Array[String]
  actor : String
  totals : Array[String]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct EventBalance {
  key : Array[String]
  parents : Int32
  events : Int32
  parent_lines : (Int32, Int32)?
  first_event_lines : (Int32, Int32)
  first_unknown_lines : (Int32, Int32)?
  unassigned : Int32
  observed : Array[Int32]
  declared : Array[Int32]
  status : String
}

///|
#derive(ToJson)
pub(all) struct EventAudit {
  master_rows : Int32
  event_rows : Int32
  unkeyed_masters : Int32
  unkeyed_events : Int32
  ambiguous_keys : Int32
  groups : Array[EventBalance]
}

///|
pub fn EventAudit::is_clean(self : EventAudit) -> Bool {
  self.unkeyed_masters == 0 &&
  self.unkeyed_events == 0 &&
  self.ambiguous_keys == 0 &&
  self.groups.iter().all(g => g.status == "matched")
}

///|
priv struct EventParent {
  row : Int32
  mut count : Int32
}

///|
priv struct PartyCounts {
  first : Int32
  mut unknown : Int32?
  mut unassigned : Int32
  mut events : Int32
  observed : Array[Int32]
}

///|
/// Unavailable or overflowing counts remain unknown, never implicit zero.
fn audit_count(raw : String) -> Int32? {
  if raw.is_empty() || !raw.iter().all(c => c >= '0' && c <= '9') {
    return None
  }
  let mut n = 0
  for c in raw {
    let d = c.to_int() - '0'.to_int()
    if n > (2147483647 - d) / 10 {
      return None
    }
    n = n * 10 + d
  }
  Some(n)
}

///|
/// Group only observed detail keys. A master with no details does not
/// imply a missing batch. Orphans and conflicts cannot prove a bad total.
pub fn audit_event_totals(
  master : LookupTable,
  detail : LookupTable,
  rule : EventAuditRule,
) -> Result[EventAudit, String] {
  event_audit_indexed(master, detail, rule, Map([]))
}

///|
/// A temporal comparison also needs master keys with no observed events.
fn event_audit_indexed(
  master : LookupTable,
  detail : LookupTable,
  rule : EventAuditRule,
  parents : Map[Array[String], EventParent],
) -> Result[EventAudit, String] {
  if rule.keys.is_empty() ||
    rule.keys.length() != rule.references.length() ||
    rule.parties.length() != 2 ||
    (rule.totals.length() != 0 && rule.totals.length() != 2) {
    return Err(
      "Use equally sized nonempty keys and references, two parties and zero or two totals",
    )
  }
  let keys = match master.positions(rule.keys) {
    Ok(v) => v
    Err(e) => return Err(e)
  }
  let refs = match detail.positions(rule.references) {
    Ok(v) => v
    Err(e) => return Err(e)
  }
  let parties = match master.positions(rule.parties) {
    Ok(v) => v
    Err(e) => return Err(e)
  }
  let totals = match master.positions(rule.totals) {
    Ok(v) => v
    Err(e) => return Err(e)
  }
  let actor = match detail.positions([rule.actor]) {
    Ok(v) => v[0]
    Err(e) => return Err(e)
  }
  let grouped : Map[Array[String], PartyCounts] = Map([])
  let mut unkeyed_masters = 0
  let mut unkeyed_events = 0
  let mut ambiguous_keys = 0
  for i, row in master.table.rows {
    let k = keys.map(pos => row[pos])
    if k.contains("") {
      unkeyed_masters += 1
    } else if parents.get(k) is Some(p) {
      if p.count == 1 {
        ambiguous_keys += 1
      }
      p.count += 1
    } else {
      parents[k] = { row: i, count: 1, }
    }
  }
  for i, row in detail.table.rows {
    let k = refs.map(pos => row[pos])
    if k.contains("") {
      unkeyed_events += 1
      continue
    }
    let counts = match grouped.get(k) {
      Some(c) => c
      None => {
        let c = {
          first: i,
          unknown: None,
          events: 0,
          unassigned: 0,
          observed: [0, 0],
        }
        grouped[k] = c
        c
      }
    }
    counts.events += 1
    guard parents.get(k) is Some(parent) && parent.count == 1 else { continue }
    let p = master.table.rows[parent.row]
    let left = p[parties[0]]
    let right = p[parties[1]]
    if left.is_empty() || right.is_empty() || left == right {
      continue
    }
    let name = row[actor]
    if name == left {
      counts.observed[0] += 1
    } else if name == right {
      counts.observed[1] += 1
    } else {
      if counts.unknown is None {
        counts.unknown = Some(i)
      }
      counts.unassigned += 1
    }
  }
  let groups = []
  for key, c in grouped {
    let parent = parents.get(key)
    let declared = []
    let mut lines = None
    let mut observed = []
    let status = match parent {
      None => "orphan"
      Some(p) if p.count > 1 => "ambiguous"
      Some(p) => {
        lines = Some(master.spans[p.row + 1])
        let row = master.table.rows[p.row]
        let left = row[parties[0]]
        let right = row[parties[1]]
        if left.is_empty() || right.is_empty() || left == right {
          "invalid_parties"
        } else {
          observed = c.observed
          for j in totals {
            if audit_count(row[j]) is Some(n) {
              declared.push(n)
            }
          }
          if declared.length() != totals.length() {
            declared.clear()
          }
          if c.unassigned != 0 {
            "unknown_actor"
          } else if totals.is_empty() {
            "matched"
          } else if declared.is_empty() {
            "unknown_totals"
          } else if observed[0] > declared[0] || observed[1] > declared[1] {
            "excess"
          } else if observed != declared {
            "shortfall"
          } else {
            "matched"
          }
        }
      }
    }
    groups.push({
      key,
      parents: parent.map(p => p.count).unwrap_or(0),
      events: c.events,
      parent_lines: lines,
      first_event_lines: detail.spans[c.first + 1],
      first_unknown_lines: c.unknown.map(i => detail.spans[i + 1]),
      unassigned: c.unassigned,
      observed,
      declared,
      status,
    })
  }
  groups.sort_by((a, b) => compare_csv_key(a.key, b.key))
  Ok({
    master_rows: master.table.rows.length(),
    event_rows: detail.table.rows.length(),
    unkeyed_masters,
    unkeyed_events,
    ambiguous_keys,
    groups,
  })
}
