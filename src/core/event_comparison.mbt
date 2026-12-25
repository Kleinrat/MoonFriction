///|
/// Evidence for one exact key. An absent batch has no first detail line.
#derive(ToJson, Eq, Debug)
pub(all) struct EventObservation {
  status : String
  parents : Int32
  events : Int32
  parent_lines : (Int32, Int32)?
  first_event_lines : (Int32, Int32)?
  first_unknown_lines : (Int32, Int32)?
  unassigned : Int32
  observed : Array[Int32]
  declared : Array[Int32]
}

///|
/// A candidate is a lead for a reviewer. It never substitutes for the key.
#derive(ToJson, Eq, Debug)
pub(all) struct EventIncident {
  key : Array[String]
  phase : String
  action : String
  evidence : String
  candidate_key : Array[String]?
  candidate_lines : (Int32, Int32)?
  before : EventObservation?
  after : EventObservation?
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct EventCoverage {
  master_rows : Int32
  event_rows : Int32
  unkeyed_masters : Int32
  unkeyed_events : Int32
  ambiguous_keys : Int32
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct EventComparison {
  require_coverage : Bool
  previous : EventCoverage
  current : EventCoverage
  incidents : Array[EventIncident]
}

///|
/// Losing the ability to check an open conflict does not clear it.
pub fn EventComparison::is_clean(self : EventComparison) -> Bool {
  self.current.unkeyed_masters == 0 &&
  self.current.unkeyed_events == 0 &&
  self.current.ambiguous_keys == 0 &&
  self.incidents.iter().all(i => i.phase == "restored")
}

///|
priv struct EventSnapshot {
  master : LookupTable
  coverage : EventCoverage
  parents : Map[Array[String], EventParent]
  groups : Map[Array[String], EventObservation]
}

///|
fn event_snapshot(
  master : LookupTable,
  detail : LookupTable,
  rule : EventAuditRule,
  require_coverage : Bool,
) -> Result[EventSnapshot, String] {
  let parents = Map([])
  let r = match event_audit_indexed(master, detail, rule, parents) {
    Err(e) => return Err(e)
    Ok(report) => report
  }
  let groups : Map[Array[String], EventObservation] = Map([])
  for g in r.groups {
    groups[g.key] = {
      status: g.status,
      parents: g.parents,
      events: g.events,
      parent_lines: g.parent_lines,
      first_event_lines: Some(g.first_event_lines),
      first_unknown_lines: g.first_unknown_lines,
      unassigned: g.unassigned,
      observed: g.observed,
      declared: g.declared,
    }
  }
  if require_coverage {
    // Both projections were validated by event_audit_indexed.
    let totals = master.positions(rule.totals).unwrap()
    let parties = master.positions(rule.parties).unwrap()
    for key, p in parents {
      if groups.contains(key) {
        continue
      }
      let row = master.table.rows[p.row]
      let l = row[parties[0]]
      let r = row[parties[1]]
      let declared = []
      let status = if p.count > 1 {
        "ambiguous"
      } else if l.is_empty() || r.is_empty() || l == r {
        "invalid_parties"
      } else {
        match (audit_count(row[totals[0]]), audit_count(row[totals[1]])) {
          (Some(a), Some(b)) => {
            declared.push(a)
            declared.push(b)
            if a == 0 && b == 0 {
              "matched"
            } else {
              "missing_details"
            }
          }
          _ => "unknown_totals"
        }
      }
      groups[key] = {
        status,
        parents: p.count,
        events: 0,
        parent_lines: if p.count == 1 {
          Some(master.spans[p.row + 1])
        } else {
          None
        },
        first_event_lines: None,
        first_unknown_lines: None,
        unassigned: 0,
        observed: if declared.is_empty() {
          []
        } else {
          [0, 0]
        },
        declared,
      }
    }
  }
  Ok({
    master,
    coverage: {
      master_rows: r.master_rows,
      event_rows: r.event_rows,
      unkeyed_masters: r.unkeyed_masters,
      unkeyed_events: r.unkeyed_events,
      ambiguous_keys: r.ambiguous_keys,
    },
    parents,
    groups,
  })
}

///|
/// Mask just one party. Empty strings cannot occur in validated master keys.
/// A signature with more than one owner is never used as evidence.
fn event_party_changes(
  previous : EventSnapshot,
  current : EventSnapshot,
  left : Int32,
  right : Int32,
) -> Map[Array[String], Array[String]?] {
  let index : Map[Array[String], Array[String]?] = Map([])
  for key, p in current.parents {
    if previous.parents.contains(key) ||
      (current.groups.get(key) is Some({ events: n, .. }) && n > 0) {
      continue
    }
    for pos in [left, right] {
      let masked = key.copy()
      masked[pos] = ""
      index[masked] = if p.count == 1 && !index.contains(masked) {
        Some(key)
      } else {
        None
      }
    }
  }
  index
}

///|
/// Only use one-party changes if the old exact join was clean and the
/// replacement is new. Keep the other key components and totals fixed.
fn event_candidate(
  key : Array[String],
  old : EventObservation?,
  current : EventSnapshot,
  rule : EventAuditRule,
  changes : Map[Array[String], Array[String]?],
  left : Int32,
  right : Int32,
) -> (String, Array[String]?) {
  let swapped = key.copy()
  swapped[left] = key[right]
  swapped[right] = key[left]
  if current.parents.get(swapped) is Some(p) {
    if p.count == 1 &&
      current.groups.get(swapped).map(g => g.events).unwrap_or(0) == 0 {
      return ("reversed_parties", Some(swapped))
    }
    return ("ambiguous_counterpart", None)
  }
  guard old is Some({ status: "matched", declared, events, .. }) &&
    events == current.groups[key].events else {
    return ("no_counterpart", None)
  }
  let mut candidate = None
  for pos in [left, right] {
    let masked = key.copy()
    masked[pos] = ""
    match changes.get(masked) {
      Some(Some(k)) if candidate is None && k[left] != k[right] =>
        candidate = Some(k)
      Some(_) => return ("ambiguous_counterpart", None)
      None => ()
    }
  }
  if candidate is Some(k) && !declared.is_empty() {
    let row = current.master.table.rows[current.parents[k].row]
    for i, pos in current.master.positions(rule.totals).unwrap() {
      if audit_count(row[pos]) != Some(declared[i]) {
        return ("different_totals", None)
      }
    }
  }
  if candidate is Some(_) {
    ("changed_party", candidate)
  } else {
    ("no_counterpart", None)
  }
}

///|
fn event_check(status : String) -> String {
  match status {
    "shortfall" | "excess" | "missing_details" => "totals"
    _ => status
  }
}

///|
/// Compare adjacent deliveries under the same rule, without looking ahead.
/// A discrepancy cannot predict a correction or establish which file is wrong.
/// Set require_coverage only when every positive total requires detail rows.
pub fn compare_event_audits(
  previous_master : LookupTable,
  previous_detail : LookupTable,
  master : LookupTable,
  detail : LookupTable,
  rule : EventAuditRule,
  require_coverage~ : Bool = false,
) -> Result[EventComparison, String] {
  if require_coverage && rule.totals.length() != 2 {
    return Err("Coverage requires two declared totals")
  }
  let previous = match
    event_snapshot(previous_master, previous_detail, rule, require_coverage) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let current = match event_snapshot(master, detail, rule, require_coverage) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let keys = Map([])
  for snapshot in [previous, current] {
    for k, g in snapshot.groups {
      if g.status != "matched" {
        keys[k] = true
      }
    }
  }
  let sides = (
    rule.keys.search(rule.parties[0]),
    rule.keys.search(rule.parties[1]),
  )
  let changes = match sides {
    (Some(l), Some(r)) if rule.keys.length() > 2 =>
      event_party_changes(previous, current, l, r)
    _ => Map([])
  }
  let incidents : Array[EventIncident] = []
  let claims : Map[Array[String], Int32] = Map([])
  for key, _ in keys {
    let before = previous.groups.get(key)
    let after = current.groups.get(key)
    let status = after.map(g => g.status).unwrap_or("absent")
    let (evidence, candidate_key) = match (status, sides) {
      ("orphan", (Some(l), Some(r))) if rule.keys.length() > 2 =>
        event_candidate(key, before, current, rule, changes, l, r)
      _ => (status, None)
    }
    if candidate_key is Some(k) {
      claims[k] = claims.get(k).unwrap_or(0) + 1
    }
    let action = match status {
      "matched" => "none"
      "excess" => "review_totals"
      "shortfall" | "missing_details" =>
        if current.coverage.unkeyed_events > 0 {
          "abstain"
        } else {
          "review_coverage"
        }
      "unknown_actor" => "review_actor"
      "orphan" if candidate_key is Some(_) => "review_identity"
      _ => "abstain"
    }
    let phase = if status == "matched" {
      "restored"
    } else if status == "absent" || (action == "abstain" && status != "orphan") {
      "unverifiable"
    } else if before is Some(b) && event_check(b.status) == event_check(status) {
      "ongoing"
    } else {
      "new"
    }
    incidents.push({
      key,
      phase,
      action,
      evidence,
      candidate_key,
      candidate_lines: candidate_key.map(k => {
        master.spans[current.parents[k].row + 1]
      }),
      before,
      after,
    })
  }
  // A unique candidate for each orphan need not be unique in reverse.
  // Do not let input order decide which orphan can claim a shared parent.
  for i, incident in incidents {
    if incident.candidate_key is Some(k) && claims[k] > 1 {
      incidents[i] = {
        ..incident,
        action: "abstain",
        evidence: "ambiguous_counterpart",
        candidate_key: None,
        candidate_lines: None,
      }
    }
  }
  incidents.sort_by((a, b) => compare_csv_key(a.key, b.key))
  Ok({
    require_coverage,
    previous: previous.coverage,
    current: current.coverage,
    incidents,
  })
}
