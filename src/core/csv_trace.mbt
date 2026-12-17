///|
pub(all) struct TraceTableInput {
  name : String
  before : LookupTable
  after : LookupTable
  keys : Array[String]
}

///|
#derive(ToJson, @json.FromJson, Eq)
pub(all) struct TraceRelationship {
  parent : String
  child : String
  references : Array[String]
}

///|
#derive(ToJson)
pub(all) struct TraceRecord {
  table : String
  key : Array[String]
  before_file : String
  after_file : String
  old_lines : (Int32, Int32)?
  new_lines : (Int32, Int32)?
}

///|
#derive(ToJson)
pub(all) struct TraceTableReport {
  table : String
  before_file : String
  after_file : String
  keys : Array[String]
  old_rows : Int32
  new_rows : Int32
  added : Int32
  removed : Int32
  retained : Int32
  conflicts : Array[CsvKeyConflict]
  mut direct_affected_rows : Int32
  mut potential_affected_rows : Int32
}

///|
#derive(ToJson)
pub(all) struct TraceRelationshipReport {
  relationship : TraceRelationship
  findings : Array[ReferenceChange]
  current_matched_links : Int32
  excluded_conflicted_links : Int32
}

///|
#derive(ToJson)
pub(all) struct TracePathStep {
  record : TraceRecord
  relationship_index : Int32?
}

///|
#derive(ToJson)
pub(all) struct TraceAffected {
  kind : String
  hops : Int32
  target : TraceRecord
  path : Array[TracePathStep]
}

///|
#derive(ToJson)
pub(all) struct TraceRootReport {
  root : TraceRecord
  affected : Array[TraceAffected]
}

///|
#derive(ToJson)
pub(all) struct CsvTraceReport {
  tables : Array[TraceTableReport]
  relationships : Array[TraceRelationshipReport]
  roots : Array[TraceRootReport]
}

///|
#derive(Eq, Hash)
priv struct TraceNode {
  table : Int32
  key : Array[String]
}

///|
priv struct TraceIndex {
  input : TraceTableInput
  before : CsvSnapshotIndex
  after : CsvSnapshotIndex
  conflicts : @hashset.HashSet[Array[String]]
}

///|
priv struct TraceEdge {
  child : TraceNode
  relationship_index : Int32
  stable_reference : Bool
}

///|
fn trace_row(index : TraceIndex, key : Array[String]) -> TraceRecord {
  let old_lines = match index.before.by_key.get(key) {
    Some([i]) => Some(index.before.span(i))
    _ => None
  }
  let new_lines = match index.after.by_key.get(key) {
    Some([i]) => Some(index.after.span(i))
    _ => None
  }
  {
    table: index.input.name,
    key,
    before_file: index.input.before.table.name,
    after_file: index.input.after.table.name,
    old_lines,
    new_lines,
  }
}

///|
fn trace_add_link(
  links : Map[TraceNode, Array[TraceEdge]],
  parent : TraceNode,
  edge : TraceEdge,
) -> Unit {
  match links.get(parent) {
    Some(edges) => edges.push(edge)
    None => links[parent] = [edge]
  }
}

///|
/// Field lineage reuses the row-level report. Charge repeated evidence at
/// the point it is retained, before building a potentially huge JSON tree.
/// A fixed component also covers records and arrays of empty strings.
priv struct TraceEvidenceBudget {
  mut remaining : Int32
}

///|
fn TraceEvidenceBudget::take(self : TraceEvidenceBudget, units : Int32) -> Unit {
  if self.remaining >= 0 {
    self.remaining -= units
  }
}

///|
fn TraceEvidenceBudget::strings(
  self : TraceEvidenceBudget,
  values : Array[String],
) -> Unit {
  for value in values {
    self.take(8)
    self.take(value.length())
    if self.remaining < 0 {
      break
    }
  }
}

///|
fn trace_link_relationship(
  relationship : TraceRelationship,
  relationship_index : Int32,
  parent_number : Int32,
  child_number : Int32,
  indexes : Array[TraceIndex],
  links : Map[TraceNode, Array[TraceEdge]],
  evidence : TraceEvidenceBudget?,
) -> Result[TraceRelationshipReport, String] {
  let parent = indexes[parent_number]
  let child = indexes[child_number]
  if relationship.references.length() != parent.input.keys.length() {
    return Err(
      "Reference columns must match parent key arity: " +
      relationship.parent +
      " -> " +
      relationship.child,
    )
  }
  let old_fk = match child.input.before.positions(relationship.references) {
    Ok(positions) => positions
    Err(e) => return Err(e)
  }
  let new_fk = match child.input.after.positions(relationship.references) {
    Ok(positions) => positions
    Err(e) => return Err(e)
  }
  let findings : Array[ReferenceChange] = []
  let mut matched = 0
  let mut excluded = 0
  // Conflicted rows have no safely paired identity. Count their physical current
  // records separately instead of choosing one representative or inventing edges.
  for key in child.conflicts.iter() {
    excluded += child.after.by_key.get(key).unwrap_or([]).length()
  }
  ignore(
    visit_csv_keys(child.before, child.after, (key, i, j) => {
      if evidence is Some(limit) && limit.remaining < 0 {
        return
      }
      let old_ref = i.map(row => {
        old_fk.map(col => child.input.before.table.rows[row][col])
      })
      let new_ref = j.map(row => {
        new_fk.map(col => child.input.after.table.rows[row][col])
      })
      let before = parent.before.resolve_reference(old_ref)
      let after = parent.after.resolve_reference(new_ref)
      let same_reference = old_ref == new_ref
      let reason = reference_change_reason(
        before,
        after,
        same_reference,
        parent.before.resolve_reference(new_ref),
      )
      if reason is Some(label) {
        if evidence is Some(limit) {
          limit.take(192)
          limit.strings(key)
          if old_ref is Some(parts) {
            limit.strings(parts)
          }
          if new_ref is Some(parts) {
            limit.strings(parts)
          }
          if limit.remaining < 0 {
            return
          }
        }
        findings.push({
          key,
          reason: label,
          old_reference: old_ref,
          new_reference: new_ref,
          old_child_lines: i.map(row => child.before.span(row)),
          new_child_lines: j.map(row => child.after.span(row)),
          old_parent_lines: before.lines(),
          new_parent_lines: after.lines(),
          old_status: before.label(),
          new_status: after.label(),
        })
      }
      if new_ref is Some(target) {
        if parent.conflicts.contains(target) && !target.contains("") {
          excluded += 1
        } else if after is OneTarget(_) || reason == Some("target_removed") {
          // Historical deletion edges seed the traversal. Every later edge is a
          // unique current relationship, not an additional broken reference.
          if after is OneTarget(_) {
            matched += 1
          }
          trace_add_link(links, { table: parent_number, key: target, }, {
            child: { table: child_number, key, },
            relationship_index,
            stable_reference: same_reference &&
            before is OneTarget(_) &&
            after is OneTarget(_),
          })
        }
      }
    }),
  )
  if evidence is Some(limit) && limit.remaining < 0 {
    return Err("CSV lineage exceeds the 64 Mi relationship evidence limit")
  }
  Ok({
    relationship,
    findings,
    current_matched_links: matched,
    excluded_conflicted_links: excluded,
  })
}

///|
priv struct TraceArrival {
  parent : TraceNode
  relationship_index : Int32
  depth : Int32
}

///|
fn trace_reconstruct_path(
  root : TraceNode,
  target : TraceNode,
  arrivals : Map[TraceNode, TraceArrival],
  indexes : Array[TraceIndex],
) -> Array[TracePathStep] {
  let steps : Array[TracePathStep] = []
  let mut node = target
  while node != root {
    let arrival = arrivals[node]
    steps.push({
      record: trace_row(indexes[node.table], node.key),
      relationship_index: Some(arrival.relationship_index),
    })
    node = arrival.parent
  }
  steps.push({
    record: trace_row(indexes[root.table], root.key),
    relationship_index: None,
  })
  steps.rev()
}

///|
priv struct TraceBudget {
  mut path_records : Int32
  mut edge_visits : Int32
}

///|
fn trace_from_root(
  root : TraceNode,
  links : Map[TraceNode, Array[TraceEdge]],
  indexes : Array[TraceIndex],
  direct : @hashset.HashSet[TraceNode],
  potential : @hashset.HashSet[TraceNode],
  budget : TraceBudget,
) -> Result[TraceRootReport, String] {
  if budget.path_records <= 0 {
    return Err("CSV trace report exceeds the 100000 path-record limit")
  }
  budget.path_records -= 1
  let arrivals : Map[TraceNode, TraceArrival] = Map([])
  let queue = [root]
  let affected : Array[TraceAffected] = []
  let mut offset = 0
  while offset < queue.length() {
    let parent = queue[offset]
    offset += 1
    let depth = if parent == root { 0 } else { arrivals[parent].depth }
    for edge in links.get(parent).unwrap_or([]) {
      if budget.edge_visits <= 0 {
        return Err("CSV trace traversal exceeds the 2000000 edge-visit limit")
      }
      budget.edge_visits -= 1
      let node = edge.child
      if node == root || arrivals.contains(node) {
        continue
      }
      let hops = depth + 1
      // Account for every repeated record along the witness path before
      // allocating it. A bounded graph need not have a bounded-size report.
      if budget.path_records < hops + 1 {
        return Err("CSV trace report exceeds the 100000 path-record limit")
      }
      budget.path_records -= hops + 1
      arrivals[node] = {
        parent,
        relationship_index: edge.relationship_index,
        depth: hops,
      }
      queue.push(node)
      let kind = if hops == 1 {
        direct.insert(node)
        "direct_broken"
      } else {
        potential.insert(node)
        "potential_downstream"
      }
      affected.push({
        kind,
        hops,
        target: trace_row(indexes[node.table], node.key),
        path: trace_reconstruct_path(root, node, arrivals, indexes),
      })
    }
  }
  Ok({ root: trace_row(indexes[root.table], root.key), affected, })
}

///|
priv struct TraceGraph {
  indexes : Array[TraceIndex]
  links : Map[TraceNode, Array[TraceEdge]]
  reports : Array[TraceTableReport]
  roots : Array[TraceNode]
  relation_indices : Array[(Int32, Int32)]
  relationship_reports : Array[TraceRelationshipReport]
}

///|
/// Share key pairing, conflicts, reference attribution and graph budgets
/// between row deletion tracing and field lineage.
fn trace_graph(
  tables : Array[TraceTableInput],
  relationships : Array[TraceRelationship],
  evidence? : TraceEvidenceBudget,
) -> Result[TraceGraph, String] {
  if tables.is_empty() {
    return Err("Declare at least one table")
  }
  if tables.length() > 256 || relationships.length() > 1024 {
    return Err("CSV trace supports at most 256 tables and 1024 relationships")
  }
  let mut scan_budget = 1_000_000
  let names : Map[String, Int32] = Map([])
  let indexes : Array[TraceIndex] = []
  let reports : Array[TraceTableReport] = []
  let roots : Array[TraceNode] = []
  for number, table in tables {
    let old_count = table.before.table.rows.length()
    let new_count = table.after.table.rows.length()
    if old_count > scan_budget || new_count > scan_budget - old_count {
      return Err("CSV trace exceeds the 1000000 cumulative row-scan limit")
    }
    scan_budget -= old_count + new_count
    if table.name.trim().is_empty() || names.contains(table.name) {
      return Err("Empty or repeated table name: " + table.name)
    }
    names[table.name] = number
    let before = match CsvSnapshotIndex::new(table.before, table.keys) {
      Ok(index) => index
      Err(e) => return Err(e)
    }
    let after = match CsvSnapshotIndex::new(table.after, table.keys) {
      Ok(index) => index
      Err(e) => return Err(e)
    }
    let mut added = 0
    let mut removed = 0
    let mut retained = 0
    let conflicts = visit_csv_keys(before, after, (key, i, j) => {
      match (i, j) {
        (None, Some(_)) => added += 1
        (Some(_), None) => {
          removed += 1
          roots.push({ table: number, key, })
        }
        (Some(_), Some(_)) => retained += 1
        _ => ()
      }
    })
    if evidence is Some(limit) {
      for conflict in conflicts {
        limit.take(128)
        limit.strings(conflict.key)
        limit.take(
          8 * (conflict.old_lines.length() + conflict.new_lines.length()),
        )
        if limit.remaining < 0 {
          return Err("CSV lineage exceeds the 64 Mi conflict evidence limit")
        }
      }
    }
    indexes.push({
      input: table,
      before,
      after,
      conflicts: @hashset.HashSet::from_iter(conflicts.iter().map(c => c.key)),
    })
    reports.push({
      table: table.name,
      before_file: table.before.table.name,
      after_file: table.after.table.name,
      keys: table.keys,
      old_rows: table.before.table.rows.length(),
      new_rows: table.after.table.rows.length(),
      added,
      removed,
      retained,
      conflicts,
      direct_affected_rows: 0,
      potential_affected_rows: 0,
    })
  }
  let links : Map[TraceNode, Array[TraceEdge]] = Map([])
  let relationship_reports = []
  let relation_indices = []
  let mut join_slots = 8 * 1024 * 1024
  // Check the full cumulative work budget before allocating graph edges.
  for i, relationship in relationships {
    for j in 0..<i {
      if relationships[j] == relationship {
        return Err(
          "Repeated relationship: " +
          relationship.parent +
          " -> " +
          relationship.child,
        )
      }
    }
    let parent = match names.get(relationship.parent) {
      Some(index) => index
      None => return Err("Unknown parent table: " + relationship.parent)
    }
    let child = match names.get(relationship.child) {
      Some(index) => index
      None => return Err("Unknown child table: " + relationship.child)
    }
    let scan = reports[child].old_rows + reports[child].new_rows
    if scan > scan_budget {
      return Err("CSV trace exceeds the 1000000 cumulative row-scan limit")
    }
    scan_budget -= scan
    if evidence is Some(_) && scan > 0 {
      for
        width in [
          reports[child].keys.length(),
          relationship.references.length(),
        ] {
        if width > join_slots / scan {
          return Err("CSV lineage exceeds the 8388608 join component limit")
        }
        join_slots -= width * scan
      }
    }
    relation_indices.push((parent, child))
  }
  for i, relationship in relationships {
    let (parent, child) = relation_indices[i]
    match
      trace_link_relationship(
        relationship, i, parent, child, indexes, links, evidence,
      ) {
      Ok(report) => relationship_reports.push(report)
      Err(e) => return Err(e)
    }
  }
  Ok({ indexes, links, reports, roots, relation_indices, relationship_reports, })
}

///|
/// Trace verified deletion-induced breakages and potential reachable dependents
/// through the declared relationships. One shortest witness path per root/row.
pub fn trace_csv_dependencies(
  tables : Array[TraceTableInput],
  relationships : Array[TraceRelationship],
) -> Result[CsvTraceReport, String] {
  let graph = match trace_graph(tables, relationships) {
    Ok(graph) => graph
    Err(e) => return Err(e)
  }
  let { indexes, links, reports, roots, relationship_reports, .. } = graph
  let direct : @hashset.HashSet[TraceNode] = @hashset.HashSet([])
  let potential : @hashset.HashSet[TraceNode] = @hashset.HashSet([])
  let budget = { path_records: 100_000, edge_visits: 2_000_000, }
  let root_reports = []
  for root in roots {
    match trace_from_root(root, links, indexes, direct, potential, budget) {
      Ok(report) => root_reports.push(report)
      Err(e) => return Err(e)
    }
  }
  for node in direct.iter() {
    reports[node.table].direct_affected_rows += 1
  }
  for node in potential.iter() {
    reports[node.table].potential_affected_rows += 1
  }
  Ok({
    tables: reports,
    relationships: relationship_reports,
    roots: root_reports,
  })
}

///|
pub fn CsvTraceReport::is_clean(self : CsvTraceReport) -> Bool {
  self.tables.all(table => table.conflicts.is_empty()) &&
  self.relationships.all(relation => {
    !relation.findings.any(finding => {
      finding.new_status == "missing" || finding.new_status == "ambiguous"
    })
  })
}
