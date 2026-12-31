///|
// Sorted, disjoint inclusive ranges of reachable *scalar offsets*. With no
// captures or backreferences the suffix depends only on the offset. A run
// like .{0,100000} over a single line therefore needs only one interval.
type CountPositions = Array[(Int32, Int32)]

///|
priv enum CountTask {
  Visit(CountNode)
  Rest(Array[CountNode], Int32)
  Branch(Array[CountNode], Int32, CountPositions, CountPositions)
  Again(CountNode, Int32, Int32, CountPositions)
}

///|
priv struct CountMachine {
  text : Array[Char]
  run_end : FixedArray[Int32]
  last : Int32
  mut budget : Int32
}

///|
priv suberror CountError {
  LimitReached
}

///|
fn CountMachine::charge(
  self : CountMachine,
  units : Int32,
) -> Unit raise CountError {
  self.budget -= units
  if self.budget < 0 {
    raise LimitReached
  }
}

///|
fn count_append(out : CountPositions, lo : Int32, hi : Int32) -> Unit {
  if out.last() is Some((a, b)) && lo <= b + 1 {
    out[out.length() - 1] = (a, b.max(hi))
  } else {
    out.push((lo, hi))
  }
}

///|
// Only the accumulator is owned; inputs to alternative branches are shared.
// In particular (ab)* adds one disjoint interval at a time in order.
fn CountMachine::merge(
  self : CountMachine,
  acc : CountPositions,
  extra : CountPositions,
) -> CountPositions raise CountError {
  if extra.is_empty() {
    return acc
  }
  self.charge(extra.length())
  if acc.is_empty() || extra[0].0 >= acc[acc.length() - 1].0 {
    for (lo, hi) in extra {
      count_append(acc, lo, hi)
    }
    return acc
  }
  self.charge(acc.length())
  let out = []
  let mut i = 0
  for (lo, hi) in extra {
    while i < acc.length() && acc[i].0 <= lo {
      count_append(out, acc[i].0, acc[i].1)
      i += 1
    }
    count_append(out, lo, hi)
  }
  while i < acc.length() {
    count_append(out, acc[i].0, acc[i].1)
    i += 1
  }
  out
}

///|
// Each contiguous stretch of matching characters contributes all endpoints
// from its first possible start + lower through its last possible start +
// upper, clipped at the first mismatch. Cap the bound before adding offsets.
fn CountMachine::scan(
  self : CountMachine,
  starts : CountPositions,
  ranges : Array[(Int32, Int32)],
  lower : Int32,
  upper : Int32?,
) -> CountPositions raise CountError {
  let size = self.text.length()
  let limit = upper.unwrap_or(size).min(size)
  if lower > limit {
    return []
  }
  if limit == 0 {
    return starts
  }
  self.charge(starts.length())
  let out = []
  let mut end = 0
  for (lo, hi) in starts {
    let stop = (hi + limit).min(size)
    let mut pos = lo
    while pos <= hi {
      end = end.max(pos)
      while end < stop {
        self.charge(1)
        if !python_case_contains(ranges, self.text[end].to_int()) {
          break
        }
        end = self.run_end[end].min(stop)
      }
      if end - pos >= lower {
        count_append(out, pos + lower, end)
      }
      // The mismatching character at end cannot be consumed. If lower is
      // zero its position was already included as an empty match.
      pos = end + 1
    }
  }
  out
}

///|
fn CountMachine::run(
  self : CountMachine,
  root : CountNode,
) -> Bool raise CountError {
  let tasks : Array[CountTask] = [Visit(root)]
  let mut positions : CountPositions = [(0, 0)]
  while tasks.pop() is Some(task) {
    self.charge(1)
    match task {
      Visit(node) => {
        if positions.is_empty() {
          continue
        }
        match node {
          Begin => positions = if positions[0].0 == 0 { [(0, 0)] } else { [] }
          End | StrictEnd => {
            let minimum = if node is End {
              self.last
            } else {
              self.text.length()
            }
            self.charge(positions.length())
            positions = positions.filter_map(p => {
              if p.1 >= minimum {
                Some((minimum.max(p.0), p.1))
              } else {
                None
              }
            })
          }
          Ranges(ranges) => positions = self.scan(positions, ranges, 1, Some(1))
          Repeat(Ranges(ranges), lower, upper) =>
            positions = self.scan(positions, ranges, lower, upper)
          Chain(parts) => tasks.push(Rest(parts, 0))
          Choice(parts) =>
            if parts.is_empty() {
              positions = []
            } else {
              tasks.push(Branch(parts, 1, positions, []))
              tasks.push(Visit(parts[0]))
            }
          Repeat(body, lower, upper) =>
            if upper != Some(0) {
              let prior = if lower == 0 {
                self.charge(positions.length())
                positions.copy()
              } else {
                positions
              }
              tasks.push(Again(body, lower, upper.unwrap_or(2147483647), prior))
              tasks.push(Visit(body))
            }
        }
      }
      Rest(parts, index) =>
        if index < parts.length() && !positions.is_empty() {
          if index + 1 < parts.length() {
            tasks.push(Rest(parts, index + 1))
          }
          tasks.push(Visit(parts[index]))
        }
      Branch(parts, index, starts, found) => {
        let all = self.merge(found, positions)
        if index == parts.length() {
          positions = all
        } else {
          tasks.push(Branch(parts, index + 1, starts, all))
          tasks.push(Visit(parts[index]))
          positions = starts
        }
      }
      Again(body, lower, upper, prior) => {
        // For required copies, keep exact-count frontiers. If S is a
        // subset of F(S), monotonicity gives S ⊆ F(S) ⊆ F²(S) ...,
        // so lowering the minimum to zero now preserves the result. This
        // skips billions of empty copies even with position assertions.
        if lower > 0 {
          if upper == 1 || positions.is_empty() {
            continue
          }
          let can_wait = if positions[0].0 == prior[0].0 {
            self.charge(prior.length() + positions.length())
            subtract_ranges(prior, positions).is_empty()
          } else {
            false
          }
          if !can_wait {
            let next = if lower == 1 {
              self.charge(positions.length())
              positions.copy()
            } else {
              positions
            }
            tasks.push(Again(body, lower - 1, upper - 1, next))
            tasks.push(Visit(body))
            continue
          }
        }
        // Once optional, the first visit to an offset has the greatest
        // remaining allowance. Propagate only newly reached offsets.
        let seen = if lower > 0 { prior.copy() } else { prior }
        let fresh = if positions.is_empty() ||
          positions[0].0 > seen[seen.length() - 1].1 {
          positions
        } else {
          self.charge(positions.length() + seen.length())
          subtract_ranges(positions, seen)
        }
        let all = self.merge(seen, fresh)
        if upper == 1 || fresh.is_empty() {
          positions = all
        } else {
          tasks.push(Again(body, 0, upper - 1, all))
          tasks.push(Visit(body))
          positions = fresh
        }
      }
    }
  }
  positions.last() is Some((_, hi)) && hi >= self.last
}

///|
fn CountNode::matches(
  self : CountNode,
  value : String,
  python : Bool,
) -> Result[Bool, String] {
  if value.length() > 1_048_576 {
    return Err("Pattern match exceeded the input limit")
  }
  let text = value.to_array()
  let n = text.length()
  let run_end = FixedArray::make(n, n)
  for i = n - 2; i >= 0; i = i - 1 {
    run_end[i] = if text[i] == text[i + 1] { run_end[i + 1] } else { i + 1 }
  }
  let machine : CountMachine = {
    text,
    run_end,
    last: if python && text.last() == Some('\n') {
      n - 1
    } else {
      n
    },
    budget: 2_000_000,
  }
  let matched = machine.run(self) catch {
    LimitReached => return Err("Pattern match exceeded the work limit")
  }
  Ok(matched)
}
