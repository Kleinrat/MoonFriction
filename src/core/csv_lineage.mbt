///|
/// A zero-based relationship identifies the row join. "copy" additionally
/// requires exact text equality. "dependency" never asserts equality.
#derive(ToJson, @json.FromJson)
pub(all) struct LineageMapping {
  relationship_index : Int32
  source : String
  target : String
  mode : String
}

///|
/// A cell on a current, unambiguous record. A missing before value means
/// the row is new. An empty value is still a string.
#derive(ToJson)
pub(all) struct LineageCell {
  record : TraceRecord
  field : String
  before : String?
  after : String
}

///|
#derive(ToJson)
pub(all) struct LineageMismatch {
  source : Int32
  target : Int32
  kind : String
}

///|
#derive(ToJson)
pub(all) struct LineageMappingReport {
  mapping : LineageMapping
  mut current_links : Int32
  mut stable_links : Int32
  mismatches : Array[LineageMismatch]
}

///|
#derive(ToJson)
pub(all) struct LineageStep {
  cell : Int32
  mapping_index : Int32?
  stable_reference : Bool?
}

///|
#derive(ToJson)
pub(all) struct LineageAffected {
  kind : String
  hops : Int32
  target : Int32
  path : Array[LineageStep]
}

///|
/// A changed mapped cell, a failed copy target, or both.
#derive(ToJson)
pub(all) struct LineageRoot {
  cell : Int32
  changed : Bool
  mismatch_mappings : Array[Int32]
  affected : Array[LineageAffected]
}

///|
/// Cell and mapping references are zero-based indices. Reusing a single
/// evidence table avoids copying long field values into every witness path.
#derive(ToJson)
pub(all) struct CsvLineageReport {
  tables : Array[TraceTableReport]
  relationships : Array[TraceRelationshipReport]
  mappings : Array[LineageMappingReport]
  cells : Array[LineageCell]
  roots : Array[LineageRoot]
}

///|
pub fn CsvLineageReport::is_clean(self : CsvLineageReport) -> Bool {
  let trace : CsvTraceReport = {
    tables: self.tables,
    relationships: self.relationships,
    roots: [],
  }
  trace.is_clean() && self.mappings.all(m => m.mismatches.is_empty())
}

///|
#derive(Eq, Hash)
priv struct LineageNode {
  row : TraceNode
  field : String
}

///|
priv struct LineageEdge {
  target : LineageNode
  mapping : Int32
  stable : Bool
  introduced : Bool
}

///|
priv struct LineageIndex {
  graph : TraceGraph
  fields : Array[Map[String, (Int32, Int32)]]
  by_relation : Array[Array[Int32]]
  mappings : Array[LineageMappingReport]
  links : Map[LineageNode, Array[LineageEdge]]
  cells : Array[LineageCell]
  ids : Map[LineageNode, Int32]
  roots : Map[LineageNode, LineageRoot]
  budget : TraceEvidenceBudget
}

///|
fn LineageIndex::new(
  graph : TraceGraph,
  mappings : Array[LineageMapping],
  budget : TraceEvidenceBudget,
) -> Result[LineageIndex, String] {
  let fields : Array[Map[String, (Int32, Int32)]] = graph.indexes.map(_ => {
    Map([])
  })
  let by_relation : Array[Array[Int32]] = graph.relation_indices.map(_ => [])
  let seen : @hashset.HashSet[(Int32, String, String)] = @hashset.HashSet([])
  let mut remaining = 1_000_000
  for i, mapping in mappings {
    let ri = mapping.relationship_index
    if ri < 0 || ri >= by_relation.length() {
      return Err("Unknown relationship_index in mapping " + i.to_string())
    }
    if mapping.mode != "copy" && mapping.mode != "dependency" {
      return Err("Expected copy or dependency mode in mapping " + i.to_string())
    }
    if !seen.insert_and_check((ri, mapping.source, mapping.target)) {
      return Err("Repeated field mapping at index " + i.to_string())
    }
    let (parent, child) = graph.relation_indices[ri]
    for (table, name) in [(parent, mapping.source), (child, mapping.target)] {
      if fields[table].contains(name) {
        continue
      }
      let input = graph.indexes[table].input
      let old = input.before.table.header.search(name)
      let current = input.after.table.header.search(name)
      match (old, current) {
        (Some(a), Some(b)) => fields[table][name] = (a, b)
        _ =>
          return Err(
            input.name + ": expected mapped field in both versions: " + name,
          )
      }
      remaining -= graph.reports[table].new_rows
      if remaining < 0 {
        return Err("CSV lineage exceeds the 1000000 field and link limit")
      }
    }
    remaining -= graph.relationship_reports[ri].current_matched_links
    if remaining < 0 {
      return Err("CSV lineage exceeds the 1000000 field and link limit")
    }
    by_relation[ri].push(i)
  }
  Ok({
    graph,
    fields,
    by_relation,
    mappings: mappings.map(mapping => {
      mapping,
      current_links: 0,
      stable_links: 0,
      mismatches: [],
    }),
    links: Map([]),
    cells: [],
    ids: Map([]),
    roots: Map([]),
    budget,
  })
}

///|
fn LineageIndex::values(
  self : LineageIndex,
  node : LineageNode,
) -> (String?, String) {
  let { table, key, } = node.row
  let index = self.graph.indexes[table]
  let (old, current) = self.fields[table][node.field]
  let before = match index.before.by_key.get(key) {
    Some([i]) => Some(index.input.before.table.rows[i][old])
    _ => None
  }
  let j = index.after.by_key[key][0]
  (before, index.input.after.table.rows[j][current])
}

///|
fn LineageIndex::evidence(self : LineageIndex, node : LineageNode) -> Int32 {
  if self.ids.get(node) is Some(id) {
    return id
  }
  let id = self.cells.length()
  let (before, after) = self.values(node)
  let record = trace_row(self.graph.indexes[node.row.table], node.row.key)
  // A long key or field name repeated across many cells can dominate the
  // serialized result even when all files are small.
  self.budget.take(192)
  self.budget.strings([
    record.table,
    record.before_file,
    record.after_file,
    node.field,
    before.unwrap_or(""),
    after,
  ])
  self.budget.strings(record.key)
  self.cells.push({ record, field: node.field, before, after, })
  self.ids[node] = id
  id
}

///|
fn LineageIndex::seed(self : LineageIndex, node : LineageNode) -> LineageRoot {
  if self.roots.get(node) is Some(root) {
    return root
  }
  let cell = self.evidence(node)
  let value = self.cells[cell]
  let root : LineageRoot = {
    cell,
    changed: value.before is Some(old) && old != value.after,
    mismatch_mappings: [],
    affected: [],
  }
  self.roots[node] = root
  root
}

///|
fn LineageIndex::join(
  self : LineageIndex,
  parent : TraceNode,
  edge : TraceEdge,
  mapping_index : Int32,
) -> Bool {
  let report = self.mappings[mapping_index]
  let mapping = report.mapping
  let source : LineageNode = { row: parent, field: mapping.source, }
  let target : LineageNode = { row: edge.child, field: mapping.target, }
  report.current_links += 1
  if edge.stable_reference {
    report.stable_links += 1
  }
  let mut mismatch = false
  let mut introduced = false
  if mapping.mode == "copy" {
    let (old_parent, new_parent) = self.values(source)
    let (old_child, new_child) = self.values(target)
    let status = lineage_copy_status(
      true,
      edge.stable_reference,
      old_parent == old_child,
      new_parent == new_child,
    )
    if status != 0 {
      mismatch = true
      // A new link is checkable today, but says nothing about whether this
      // pair had a valid copy yesterday.
      let kind = if status == 3 {
        "unpaired"
      } else if status == 2 {
        "preexisting"
      } else {
        introduced = true
        "introduced"
      }
      let from = self.evidence(source)
      let root = self.seed(target)
      root.mismatch_mappings.push(mapping_index)
      report.mismatches.push({ source: from, target: root.cell, kind, })
    }
  }
  let link : LineageEdge = {
    target,
    mapping: mapping_index,
    stable: edge.stable_reference,
    introduced,
  }
  match self.links.get(source) {
    Some(edges) => edges.push(link)
    None => self.links[source] = [link]
  }
  mismatch
}

///|
fn LineageIndex::populate(self : LineageIndex) -> Result[Unit, String] {
  let mut mismatches = 0
  for table, index in self.graph.indexes {
    let columns = self.fields[table].keys().collect()
    if columns.is_empty() {
      continue
    }
    columns.sort_by((a, b) => a.lexical_compare(b))
    let keys = index.after.by_key.keys().collect()
    keys.sort_by(compare_csv_key)
    // Iterating only unambiguous current rows excludes the deletion-only
    // edges used to seed csv trace, even if a child kept a removed key.
    for key in keys {
      if index.conflicts.contains(key) {
        continue
      }
      let row : TraceNode = { table, key, }
      for field in columns {
        let node : LineageNode = { row, field, }
        let (before, after) = self.values(node)
        if before is Some(old) && old != after {
          ignore(self.seed(node))
          if self.budget.remaining < 0 {
            return Err("CSV lineage exceeds the 64 Mi cell evidence limit")
          }
        }
      }
      for edge in self.graph.links.get(row).unwrap_or([]) {
        for i in self.by_relation[edge.relationship_index] {
          if self.join(row, edge, i) {
            if self.budget.remaining < 0 {
              return Err("CSV lineage exceeds the 64 Mi cell evidence limit")
            }
            mismatches += 1
            if mismatches > 100_000 || self.roots.length() > 100_000 {
              return Err(
                "CSV lineage exceeds the 100000 mismatch or root limit",
              )
            }
          }
        }
      }
      if self.roots.length() > 100_000 {
        return Err("CSV lineage exceeds the 100000 mismatch or root limit")
      }
    }
  }
  Ok(())
}

///|
priv struct LineageArrival {
  parent : LineageNode
  edge : LineageEdge
  depth : Int32
}

///|
fn LineageIndex::path(
  self : LineageIndex,
  root : LineageNode,
  target : LineageNode,
  arrivals : Map[LineageNode, LineageArrival],
) -> Array[LineageStep] {
  let steps : Array[LineageStep] = []
  let mut node = target
  while node != root {
    let arrival = arrivals[node]
    steps.push({
      cell: self.evidence(node),
      mapping_index: Some(arrival.edge.mapping),
      stable_reference: Some(arrival.edge.stable),
    })
    node = arrival.parent
  }
  steps.push({
    cell: self.evidence(root),
    mapping_index: None,
    stable_reference: None,
  })
  steps.rev()
}

///|
fn LineageIndex::walk(
  self : LineageIndex,
  start : LineageNode,
  root : LineageRoot,
  direct : @hashset.HashSet[TraceNode],
  potential : @hashset.HashSet[TraceNode],
  budget : TraceBudget,
) -> Result[Unit, String] {
  let arrivals : Map[LineageNode, LineageArrival] = Map([])
  let queue = [start]
  let mut offset = 0
  while offset < queue.length() {
    let parent = queue[offset]
    offset += 1
    let depth = if parent == start { 0 } else { arrivals[parent].depth }
    let edges = self.links.get(parent).unwrap_or([])
    // Give a first-hop introduced mismatch precedence over a parallel
    // dependency on the same field. Longer paths are always potential.
    let first = depth == 0 && root.changed
    for pass in 0..<(if first { 2 } else { 1 }) {
      for edge in edges {
        if first && edge.introduced != (pass == 0) {
          continue
        }
        if budget.edge_visits <= 0 {
          return Err("CSV lineage exceeds the 2000000 edge-visit limit")
        }
        budget.edge_visits -= 1
        let node = edge.target
        if node == start || arrivals.contains(node) {
          continue
        }
        let hops = depth + 1
        if budget.path_records < hops + 1 {
          return Err("CSV lineage exceeds the 100000 path-record limit")
        }
        budget.path_records -= hops + 1
        arrivals[node] = { parent, edge, depth: hops, }
        queue.push(node)
        let kind = if first && edge.introduced {
          direct.insert(node.row)
          "direct_mismatch"
        } else {
          potential.insert(node.row)
          "potential_downstream"
        }
        root.affected.push({
          kind,
          hops,
          target: self.evidence(node),
          path: self.path(start, node, arrivals),
        })
        if self.budget.remaining < 0 {
          return Err("CSV lineage exceeds the 64 Mi cell evidence limit")
        }
      }
    }
  }
  Ok(())
}

///|
/// Trace mapped field changes and exact-copy violations across two snapshots.
/// Only current unique joins propagate. Reachability does not imply causation.
pub fn trace_csv_lineage(
  tables : Array[TraceTableInput],
  relationships : Array[TraceRelationship],
  mappings : Array[LineageMapping],
) -> Result[CsvLineageReport, String] {
  if mappings.is_empty() || mappings.length() > 1024 {
    return Err("CSV lineage requires 1 to 1024 mappings")
  }
  let evidence : TraceEvidenceBudget = { remaining: 64 * 1024 * 1024, }
  let graph = match trace_graph(tables, relationships, evidence~) {
    Ok(graph) => graph
    Err(e) => return Err(e)
  }
  let index = match LineageIndex::new(graph, mappings, evidence) {
    Ok(index) => index
    Err(e) => return Err(e)
  }
  match index.populate() {
    Ok(_) => ()
    Err(e) => return Err(e)
  }
  let direct : @hashset.HashSet[TraceNode] = @hashset.HashSet([])
  let potential : @hashset.HashSet[TraceNode] = @hashset.HashSet([])
  let budget : TraceBudget = {
    path_records: 100_000 - index.roots.length(),
    edge_visits: 2_000_000,
  }
  let roots = []
  for node, root in index.roots {
    match index.walk(node, root, direct, potential, budget) {
      Ok(_) => roots.push(root)
      Err(e) => return Err(e)
    }
  }
  for node in direct.iter() {
    graph.reports[node.table].direct_affected_rows += 1
  }
  for node in potential.iter() {
    graph.reports[node.table].potential_affected_rows += 1
  }
  Ok({
    tables: graph.reports,
    relationships: graph.relationship_reports,
    mappings: index.mappings,
    cells: index.cells,
    roots,
  })
}

///|
/// Classify a currently unique join. 0 = no copy issue, 1 = introduced,
/// 2 = preexisting, 3 = unpaired. A dependency never requires equal values.
pub fn lineage_copy_status(
  copy : Bool,
  paired : Bool,
  same_before : Bool,
  same_after : Bool,
) -> Int32 {
  if !copy || same_after {
    0
  } else if !paired {
    3
  } else if same_before {
    1
  } else {
    2
  }
}
