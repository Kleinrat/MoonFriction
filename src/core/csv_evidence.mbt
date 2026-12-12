///|
/// An approval for this pair of deliveries, bound to a specific permanent
/// identity. An absent endpoint (before for add, after for retire) is [].
#derive(ToJson, @json.FromJson)
pub(all) struct CsvEvidenceApproval {
  kind : String
  before : Array[String]
  after : Array[String]
  identity : Array[String]
  ticket : String
}

///|
#derive(ToJson)
pub(all) struct CsvApprovalCheck {
  approval : CsvEvidenceApproval
  result : String
}

///|
#derive(ToJson)
pub(all) struct CsvEvidenceRow {
  key : Array[String]
  identity : Array[String]
  lines : (Int32, Int32)
}

///|
/// A dependent row previously linked to a now missing or reused business key.
#derive(ToJson)
pub(all) struct CsvEvidenceLink {
  key : Array[String]
  old_lines : (Int32, Int32)
  new_lines : (Int32, Int32)?
  new_reference : Array[String]?
  result : String
}

///|
#derive(ToJson)
pub(all) struct CsvEvidenceCase {
  before : CsvEvidenceRow?
  after : CsvEvidenceRow?
  kind : String
  status : String
  reason : String
  priority : Int32
  ticket : String?
  affected_keys : Array[Array[String]]
  order_checks : Array[CsvEvidenceLink]
}

///|
/// The first six counts partition the cases. Orders are counted separately.
#derive(ToJson)
pub(all) struct CsvEvidenceSummary {
  authorized_rekeys : Int32
  authorized_retirements : Int32
  authorized_additions : Int32
  unexplained : Int32
  ambiguous : Int32
  conflicts : Int32
  broken_orders : Int32
  redirected_to_same_identity : Int32
  other_order_reviews : Int32
}

///|
fn summarize_evidence(cases : Array[CsvEvidenceCase]) -> CsvEvidenceSummary {
  let mut rekeys = 0
  let mut retirements = 0
  let mut additions = 0
  let mut unexplained = 0
  let mut ambiguous = 0
  let mut conflicts = 0
  let mut broken = 0
  let mut redirected = 0
  let mut other = 0
  for c in cases {
    match (c.status, c.kind) {
      ("authorized", "rekey") => rekeys += 1
      ("authorized", "missing") => retirements += 1
      ("authorized", "added") => additions += 1
      ("unexplained", _) => unexplained += 1
      ("ambiguous", _) => ambiguous += 1
      _ => conflicts += 1
    }
    for link in c.order_checks {
      match link.result {
        "target_removed" => broken += 1
        "same_identity" => redirected += 1
        _ => other += 1
      }
    }
  }
  {
    authorized_rekeys: rekeys,
    authorized_retirements: retirements,
    authorized_additions: additions,
    unexplained,
    ambiguous,
    conflicts,
    broken_orders: broken,
    redirected_to_same_identity: redirected,
    other_order_reviews: other,
  }
}

///|
#derive(ToJson)
pub(all) struct CsvEvidenceReport {
  before_file : String
  after_file : String
  keys : Array[String]
  identity : Array[String]
  old_rows : Int32
  new_rows : Int32
  missing : Int32
  added : Int32
  summary : CsvEvidenceSummary
  cases : Array[CsvEvidenceCase]
  approval_checks : Array[CsvApprovalCheck]
  key_conflicts : Array[CsvKeyConflict]
  identity_conflicts : Array[CsvKeyConflict]
  impact : ReferenceImpact?
}

///|
pub fn CsvEvidenceReport::is_clean(self : CsvEvidenceReport) -> Bool {
  self.key_conflicts.is_empty() &&
  self.identity_conflicts.is_empty() &&
  self.approval_checks.all(a => a.result == "matched") &&
  self.cases.all(c => {
    c.status == "authorized" &&
    c.order_checks.all(link => link.result == "same_identity")
  }) &&
  self.impact.map(r => r.is_clean()).unwrap_or(true)
}

///|
/// Each index stores one approval position, or -1 if multiple approvals
/// claim the same endpoint or identity. Never choose the first claimant.
priv struct EvidenceClaims {
  old_keys : Map[Array[String], Int32]
  new_keys : Map[Array[String], Int32]
  identities : Map[Array[String], Int32]
}

///|
fn evidence_claim(
  index : Map[Array[String], Int32],
  key : Array[String],
  i : Int32,
) -> Unit {
  if !key.is_empty() {
    index[key] = if index.contains(key) { -1 } else { i }
  }
}

///|
fn EvidenceClaims::new(
  approvals : Array[CsvEvidenceApproval],
  width : Int32,
  id_width : Int32,
) -> Result[EvidenceClaims, String] {
  let claims : EvidenceClaims = {
    old_keys: Map([]),
    new_keys: Map([]),
    identities: Map([]),
  }
  for i, a in approvals {
    let valid = match a.kind {
      "rekey" =>
        a.before.length() == width &&
        a.after.length() == width &&
        a.before != a.after
      "retire" => a.before.length() == width && a.after.is_empty()
      "add" => a.before.is_empty() && a.after.length() == width
      _ => false
    }
    if !valid ||
      id_width == 0 ||
      a.identity.length() != id_width ||
      [a.before, a.after, a.identity].any(k => {
        k.any(s => trim_identifier(s).is_empty())
      }) ||
      trim_identifier(a.ticket).is_empty() {
      return Err(
        "Invalid approval at index " +
        i.to_string() +
        ": check kind, endpoint arity, permanent identity and ticket",
      )
    }
    evidence_claim(claims.old_keys, a.before, i)
    evidence_claim(claims.new_keys, a.after, i)
    evidence_claim(claims.identities, a.identity, i)
  }
  Ok(claims)
}

///|
fn EvidenceClaims::competing(
  self : EvidenceClaims,
  a : CsvEvidenceApproval,
) -> Bool {
  self.old_keys.get(a.before) == Some(-1) ||
  self.new_keys.get(a.after) == Some(-1) ||
  self.identities.get(a.identity) == Some(-1)
}

///|
/// Index the entire delivery, including retained and conflicted business
/// keys. Looking only at disappearing/appearing rows can fake uniqueness.
priv struct EvidenceSide {
  snapshot : CsvSnapshotIndex
  identifiers : Array[Array[String]]
  by_identity : Map[Array[String], Array[Int32]]
}

///|
fn EvidenceSide::new(
  table : LookupTable,
  keys : Array[String],
  identity : Array[String],
) -> Result[EvidenceSide, String] {
  let snapshot = match CsvSnapshotIndex::new(table, keys) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let positions = match table.positions(identity) {
    Ok(cols) => cols
    Err(e) => return Err(e)
  }
  if snapshot.by_key
    .keys()
    .any(k => k.any(v => v != "" && trim_identifier(v).is_empty())) {
    return Err(table.table.name + ": whitespace-only business key component")
  }
  let by_identity : Map[Array[String], Array[Int32]] = Map([])
  let identifiers = []
  for i, row in table.table.rows {
    let id = positions.map(col => row[col])
    if id.any(v => v != "" && trim_identifier(v).is_empty()) {
      return Err(
        table.table.name +
        ": whitespace-only identity at CSV line " +
        snapshot.span(i).0.to_string(),
      )
    }
    identifiers.push(id)
    if !identity.is_empty() {
      match by_identity.get(id) {
        Some(rows) => rows.push(i)
        None => by_identity[id] = [i]
      }
    }
  }
  Ok({ snapshot, identifiers, by_identity, })
}

///|
fn EvidenceSide::row(
  self : EvidenceSide,
  key : Array[String],
  pos : Int32,
) -> CsvEvidenceRow {
  { key, identity: self.identifiers[pos], lines: self.snapshot.span(pos), }
}

///|
fn evidence_case(
  before : CsvEvidenceRow?,
  after : CsvEvidenceRow?,
  kind : String,
  status : String,
  reason : String,
  affected_keys : Array[Array[String]],
  ticket : String?,
) -> CsvEvidenceCase {
  let priority = if !affected_keys.is_empty() {
    1
  } else if status == "conflict" || status == "ambiguous" {
    2
  } else if status == "unexplained" {
    3
  } else {
    4
  }
  {
    before,
    after,
    kind,
    status,
    reason,
    priority,
    affected_keys,
    ticket,
    order_checks: [],
  }
}

///|
/// Approvals can explain an observed change, never create a match. A stale
/// claim on either endpoint or on this identity blocks authorization.
fn evaluate_evidence_case(
  before : CsvEvidenceRow?,
  after : CsvEvidenceRow?,
  kind : String,
  issue : String?,
  affected_keys : Array[Array[String]],
  approvals : Array[CsvEvidenceApproval],
  claims : EvidenceClaims,
  results : Array[String],
) -> CsvEvidenceCase {
  let old_key = before.map(row => row.key).unwrap_or([])
  let new_key = after.map(row => row.key).unwrap_or([])
  let id = match (before, after) {
    (Some(r), _) | (_, Some(r)) => r.identity
    _ => []
  }
  let indices = [
    claims.old_keys.get(old_key),
    claims.new_keys.get(new_key),
    claims.identities.get(id),
  ].filter_map(i => i)
  if issue is Some(reason) {
    let status = if reason == "ambiguous_identity" ||
      reason == "incomplete_identity_coverage" {
      "ambiguous"
    } else {
      "conflict"
    }
    return evidence_case(
      before,
      after,
      kind,
      status,
      reason,
      affected_keys,
      None,
    )
  }
  if indices.is_empty() {
    let reason = if id.is_empty() {
      "no_independent_identity"
    } else if kind == "rekey" {
      "identity_match_without_approval"
    } else {
      "no_approval"
    }
    return evidence_case(
      before,
      after,
      kind,
      "unexplained",
      reason,
      affected_keys,
      None,
    )
  }
  let i = indices[0]
  if i < 0 || indices.any(j => j != i) || claims.competing(approvals[i]) {
    return evidence_case(
      before,
      after,
      kind,
      "conflict",
      "competing_approvals",
      affected_keys,
      None,
    )
  }
  let a = approvals[i]
  if a.before != old_key || a.after != new_key || a.identity != id {
    let reason = if a.identity != id {
      "identity_mismatch"
    } else {
      "approval_mismatch"
    }
    return evidence_case(
      before,
      after,
      kind,
      "conflict",
      reason,
      affected_keys,
      None,
    )
  }
  results[i] = "matched"
  evidence_case(
    before,
    after,
    kind,
    "authorized",
    "approval_matches_identity",
    affected_keys,
    Some(a.ticket),
  )
}

///|
/// Check key turnover using optional independent identity columns and
/// pair-specific approvals. Exact tuple comparison; never infer authorization
/// from counts, row order or similar descriptions. With identity=[] changes
/// stay unexplained and approvals are disallowed.
pub fn analyze_csv_evidence(
  before : LookupTable,
  after : LookupTable,
  keys : Array[String],
  identity : Array[String],
  approvals : Array[CsvEvidenceApproval],
  related? : CsvDependents,
) -> Result[CsvEvidenceReport, String] {
  if !identity.is_empty() &&
    (
      identity.all(col => keys.contains(col)) ||
      keys.all(col => identity.contains(col))
    ) {
    return Err(
      "Business key and permanent identity must each have an independent column",
    )
  }
  let old = match EvidenceSide::new(before, keys, identity) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let now = match EvidenceSide::new(after, keys, identity) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let claims = match
    EvidenceClaims::new(approvals, keys.length(), identity.length()) {
    Ok(c) => c
    Err(e) => return Err(e)
  }
  let removed : Array[CsvEvidenceRow] = []
  let added : Array[CsvEvidenceRow] = []
  let changed : Array[(CsvEvidenceRow, CsvEvidenceRow)] = []
  let key_conflicts = visit_csv_keys(old.snapshot, now.snapshot, (key, i, j) => {
    match (i, j) {
      (Some(left), Some(right)) if old.identifiers[left] !=
        now.identifiers[right] =>
        changed.push((old.row(key, left), now.row(key, right)))
      (Some(left), None) => removed.push(old.row(key, left))
      (None, Some(right)) => added.push(now.row(key, right))
      _ => ()
    }
  })
  let bad_keys = @hashset.HashSet::from_iter(
    key_conflicts.iter().map(c => c.key),
  )
  let identity_conflicts = visit_csv_keys(
    { input: before, by_key: old.by_identity, },
    { input: after, by_key: now.by_identity, },
    (_, _, _) => (),
  )
  let bad_ids = @hashset.HashSet::from_iter(
    identity_conflicts.iter().map(c => c.key),
  )
  let old_gaps = identity_conflicts.any(c => {
    c.reason == "empty_key" && !c.old_lines.is_empty()
  })
  let new_gaps = identity_conflicts.any(c => {
    c.reason == "empty_key" && !c.new_lines.is_empty()
  })
  let affected : Map[Array[String], Array[Array[String]]] = Map([])
  let impact = match related {
    None => None
    Some(child) => {
      if child.references.length() != keys.length() ||
        child.keys.all(col => child.references.contains(col)) ||
        child.references.all(col => child.keys.contains(col)) {
        return Err(
          "Expected a matching reference arity and an independent child key",
        )
      }
      let r = match
        reference_impact_indexed(
          old.snapshot,
          now.snapshot,
          key_conflicts,
          child.before,
          child.after,
          child.keys,
          child.references,
        ) {
        Ok(value) => value
        Err(e) => return Err(e)
      }
      for f in r.findings {
        if f.reason == "target_removed" && f.old_reference is Some(key) {
          match affected.get(key) {
            Some(list) => list.push(f.key)
            None => affected[key] = [f.key]
          }
        }
      }
      Some(r)
    }
  }
  let results = approvals.map(a => {
    if claims.competing(a) {
      "competing_approvals"
    } else if bad_keys.contains(a.before) || bad_keys.contains(a.after) {
      "ambiguous_key"
    } else if bad_ids.contains(a.identity) ||
      (
        old.snapshot.by_key.get(a.before) is Some([i]) &&
        bad_ids.contains(old.identifiers[i])
      ) ||
      (
        now.snapshot.by_key.get(a.after) is Some([j]) &&
        bad_ids.contains(now.identifiers[j])
      ) ||
      (
        a.kind == "retire" &&
        new_gaps &&
        old.by_identity.contains(a.identity) &&
        !now.by_identity.contains(a.identity)
      ) ||
      (
        a.kind == "add" &&
        old_gaps &&
        now.by_identity.contains(a.identity) &&
        !old.by_identity.contains(a.identity)
      ) {
      "ambiguous_identity"
    } else if old.snapshot.by_key.contains(a.before) ||
      now.snapshot.by_key.contains(a.after) ||
      old.by_identity.contains(a.identity) ||
      now.by_identity.contains(a.identity) {
      "contradicted"
    } else {
      "unobserved"
    }
  })
  let cases : Array[CsvEvidenceCase] = []
  let new_by_id : Map[Array[String], CsvEvidenceRow] = Map([])
  let paired : @hashset.HashSet[Array[String]] = @hashset.HashSet([])
  for row in added {
    if !identity.is_empty() && !bad_ids.contains(row.identity) {
      new_by_id[row.identity] = row
    }
  }
  for row in removed {
    let id = row.identity
    let target = new_by_id.get(id)
    let kind = if target is Some(_) { "rekey" } else { "missing" }
    let issue = if bad_ids.contains(id) {
      Some("ambiguous_identity")
    } else if target is Some(_) {
      paired.insert(id)
      None
    } else if now.by_identity.contains(id) {
      Some("identity_on_other_key")
    } else if new_gaps {
      Some("incomplete_identity_coverage")
    } else {
      None
    }
    cases.push(
      evaluate_evidence_case(
        Some(row),
        target,
        kind,
        issue,
        affected.get(row.key).unwrap_or([]),
        approvals,
        claims,
        results,
      ),
    )
  }
  for row in added {
    let id = row.identity
    if !paired.contains(id) {
      let issue = if bad_ids.contains(id) {
        Some("ambiguous_identity")
      } else if old.by_identity.contains(id) {
        Some("identity_on_other_key")
      } else if old_gaps {
        Some("incomplete_identity_coverage")
      } else {
        None
      }
      cases.push(
        evaluate_evidence_case(
          None,
          Some(row),
          "added",
          issue,
          [],
          approvals,
          claims,
          results,
        ),
      )
    }
  }
  for (left, right) in changed {
    let ambiguous = bad_ids.contains(left.identity) ||
      bad_ids.contains(right.identity)
    cases.push(
      evidence_case(
        Some(left),
        Some(right),
        "identity_changed",
        if ambiguous {
          "ambiguous"
        } else {
          "conflict"
        },
        if ambiguous {
          "ambiguous_identity"
        } else {
          "retained_key_changed_identity"
        },
        [],
        None,
      ),
    )
  }
  if related is Some(child) && impact is Some(r) {
    if evidence_links(cases, child, r, now) is Err(e) {
      return Err(e)
    }
  }
  cases.sort_by((a, b) => {
    if a.priority != b.priority {
      return a.priority - b.priority
    }
    let count = b.affected_keys.length() - a.affected_keys.length()
    if count != 0 {
      return count
    }
    let left = match a.before {
      Some(r) => r.key
      None => a.after.unwrap().key
    }
    let right = match b.before {
      Some(r) => r.key
      None => b.after.unwrap().key
    }
    compare_csv_key(left, right)
  })
  let approval_checks : Array[CsvApprovalCheck] = []
  for i, approval in approvals {
    approval_checks.push({ approval, result: results[i], })
  }
  Ok({
    before_file: before.table.name,
    after_file: after.table.name,
    keys,
    identity,
    old_rows: before.table.rows.length(),
    new_rows: after.table.rows.length(),
    missing: removed.length(),
    added: added.length(),
    summary: summarize_evidence(cases),
    cases,
    approval_checks,
    key_conflicts,
    identity_conflicts,
    impact,
  })
}

///|
/// ReferenceImpact detects broken references, but a changed reference may
/// still point to a *different* valid product. Follow only uniquely keyed
/// dependents that previously referenced a changed parent. Conflicting
/// child rows stay in impact.child_conflicts without a guessed pairing.
fn evidence_links(
  cases : Array[CsvEvidenceCase],
  child : CsvDependents,
  impact : ReferenceImpact,
  now : EvidenceSide,
) -> Result[Unit, String] {
  let parents : Map[Array[String], CsvEvidenceCase] = Map([])
  for c in cases {
    if c.before is Some(row) {
      parents[row.key] = c
    }
  }
  let bad = @hashset.HashSet::from_iter(
    impact.child_conflicts.iter().map(c => c.key),
  )
  let old_keys = match child.before.positions(child.keys) {
    Ok(cols) => cols
    Err(e) => return Err(e)
  }
  let new_keys = match child.after.positions(child.keys) {
    Ok(cols) => cols
    Err(e) => return Err(e)
  }
  let old_refs = match child.before.positions(child.references) {
    Ok(cols) => cols
    Err(e) => return Err(e)
  }
  let new_refs = match child.after.positions(child.references) {
    Ok(cols) => cols
    Err(e) => return Err(e)
  }
  let index : Map[Array[String], Int32] = Map([])
  for i, row in child.after.table.rows {
    let key = new_keys.map(j => row[j])
    if key.any(v => v != "" && trim_identifier(v).is_empty()) {
      return Err(
        child.after.table.name + ": whitespace-only related key component",
      )
    }
    if !bad.contains(key) && !parents.is_empty() {
      index[key] = i
    }
  }
  for i, row in child.before.table.rows {
    let key = old_keys.map(j => row[j])
    if key.any(v => v != "" && trim_identifier(v).is_empty()) {
      return Err(
        child.before.table.name + ": whitespace-only related key component",
      )
    }
    let old_ref = old_refs.map(j => row[j])
    guard parents.get(old_ref) is Some(c) else { continue }
    if bad.contains(key) {
      continue
    }
    let pos = index.get(key)
    let new_ref = pos.map(k => new_refs.map(j => child.after.table.rows[k][j]))
    let result = match new_ref {
      None => "order_missing"
      Some(target) if target.contains("") => "empty_reference"
      Some(target) if target == old_ref && c.kind != "identity_changed" =>
        "target_removed"
      Some(target) if c.kind == "rekey" && c.after is Some(r) && r.key == target =>
        "same_identity"
      Some(target) if now.snapshot.resolve_reference(Some(target))
        is OneTarget(_) => "other_target"
      _ => "unresolved_reference"
    }
    c.order_checks.push({
      key,
      old_lines: child.before.spans[i + 1],
      new_lines: pos.map(k => child.after.spans[k + 1]),
      new_reference: new_ref,
      result,
    })
  }
  for i, c in cases {
    c.order_checks.sort_by((a, b) => compare_csv_key(a.key, b.key))
    if c.priority > 2 &&
      c.order_checks.any(link => link.result != "same_identity") {
      cases[i] = { ..c, priority: 2, }
    }
  }
  Ok(())
}
