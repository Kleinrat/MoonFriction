///|
/// Iterative Kosaraju. Edges point from a referenced table to its dependents.
/// Reversing DFS finish order on the transpose gives dependency-first components.
fn relationship_components(
  dependents : Array[Array[Int32]],
  dependencies : Array[Array[Int32]],
) -> Array[Array[Int32]] {
  let n = dependents.length()
  let seen = Array::make(n, false)
  let finish = []
  let stack : Array[(Int32, Int32)] = []
  for start in 0..<n {
    if seen[start] {
      continue
    }
    seen[start] = true
    stack.push((start, 0))
    while !stack.is_empty() {
      let last = stack.length() - 1
      let (v, offset) = stack[last]
      if offset == dependents[v].length() {
        ignore(stack.pop())
        finish.push(v)
      } else {
        let next = dependents[v][offset]
        stack[last] = (v, offset + 1)
        if !seen[next] {
          seen[next] = true
          stack.push((next, 0))
        }
      }
    }
  }
  let components = []
  let assigned = Array::make(n, false)
  for start in finish.rev_iter() {
    if assigned[start] {
      continue
    }
    assigned[start] = true
    let members = []
    let todo = [start]
    while todo.pop() is Some(v) {
      members.push(v)
      for u in dependencies[v] {
        if !assigned[u] {
          assigned[u] = true
          todo.push(u)
        }
      }
    }
    members.sort()
    components.push(members)
  }
  components
}
