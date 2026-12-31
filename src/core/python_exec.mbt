///|
// The parser supplies normalized, inclusive scalar intervals and assigns
// capture indices from one. A terminal assertion belongs to the parsed
// expression (only the last top-level branch receives the appended $).
#derive(Debug)
priv enum PyNode {
  Chars(Array[(Int32, Int32)])
  Seq(Array[PyNode])
  Alt(Array[PyNode])
  Assert(PyAssertion)
  Group(Int32, PyNode)
  Ref(Int32, PyCase)
  Look(Bool, Int32, PyNode)
  Conditional(Int32, PyNode, PyNode)
  Atomic(PyNode)
  Repeat(PyNode, Int32, Int32?, Char)
}

///|
#derive(Debug)
priv enum PyAssertion {
  BeginAnchor(Bool)
  End(Bool)
  StrictEnd
  Boundary(Bool, Bool)
}

///|
#derive(Debug)
priv enum PyCase {
  Exact
  Ascii
  Unicode
}

///|
// Continuations share tails. Sequence and alternation each schedule one
// item at a time, so their width and the input length never become native
// call depth. A choice saves the input cursor and the capture undo mark.
priv enum PyWork {
  Done
  Eval(PyNode, PyWork)
  Sequence(Array[PyNode], Int32, PyWork)
  Alternative(Array[PyNode], Int32, PyWork)
  Capture(Int32, Int32, PyWork)
  EndLook(Bool, Int32, Int32, PyWork)
  Commit(Int32, PyWork)
  Again(PyNode, Int32, Int32, PyWork)
  Shorten(Int32, PyWork)
}

///|
let python_boundary_words : Array[(Int32, Int32)] = python_ranges('w')

///|
let python_ascii_words : Array[(Int32, Int32)] = [
  (48, 57),
  (65, 90),
  (95, 95),
  (97, 122),
]

///|
fn PyAssertion::accept(
  self : PyAssertion,
  chars : Array[Char],
  pos : Int32,
) -> Bool {
  let n = chars.length()
  match self {
    BeginAnchor(multiline) => pos == 0 || (multiline && chars[pos - 1] == '\n')
    StrictEnd => pos == n
    End(multiline) =>
      pos == n || ((multiline || pos == n - 1) && chars[pos] == '\n')
    Boundary(positive, ascii) => {
      let words = if ascii { python_ascii_words } else { python_boundary_words }
      let before = pos > 0 &&
        python_case_contains(words, chars[pos - 1].to_int())
      let after = pos < n && python_case_contains(words, chars[pos].to_int())
      // Unlike Python 3.14, Python 3.12 does not match \B on empty input.
      n != 0 && (before != after) == positive
    }
  }
}

///|
// CPython 3.12 compares backreferences by simple lowercasing. These are
// exactly the sources from temporal_literal_case.mbt whose mapped target
// has a different _sre.unicode_tolower result. They match themselves but
// do not join the extra IGNORECASE pairs used by literal character sets.
fn python_extra_fold(c : Char) -> Bool {
  match c.to_int() {
    0xB5
    | 0x131
    | 0x17F
    | 0x345
    | 0x3C2
    | 0x3D0
    | 0x3D1
    | 0x3D5
    | 0x3D6
    | 0x3F0
    | 0x3F1
    | 0x3F5
    | 0x1C80..<=0x1C88
    | 0x1E9B
    | 0x1FBE
    | 0x1FD3
    | 0x1FE3
    | 0xFB05 => true
    _ => false
  }
}

///|
fn python_reference_equal(a : Char, b : Char, mode : PyCase) -> Bool {
  if a == b {
    return true
  }
  match mode {
    Exact => false
    Ascii => a.is_ascii() && b.is_ascii() && python_case_equal(a, b)
    Unicode =>
      python_case_equal(a, b) && !python_extra_fold(a) && !python_extra_fold(b)
  }
}

///|
const PythonMaxText = 1_048_576

///|
const PythonExecLimit = "Python pattern execution budget exceeded"

///|
// Ordered backtracking for expressions that need capture state. Search
// exhaustion is a diagnostic, never a negative match (including in a
// negative lookahead). Charge long character runs and references as well
// as instructions. Each rollback discards already charged work.
fn PyNode::matches(
  self : PyNode,
  text : String,
  groups : Int32,
) -> Result[Bool, String] {
  if text.length() > PythonMaxText || groups < 0 || groups > 65_536 {
    return Err(PythonExecLimit)
  }
  let chars = text.to_array()
  let size = chars.length()
  let captures = FixedArray::make(groups + 1, (-1, -1))
  let undo : Array[(Int32, (Int32, Int32))] = []
  let choices : Array[(Int32, PyWork, Int32)] = []
  let mut work : PyWork = Eval(self, Done)
  let mut pos = 0
  let mut budget = 2_000_000
  while budget > 0 {
    if choices.length() > 65_536 || undo.length() > 65_536 {
      return Err(PythonExecLimit)
    }
    budget -= 1
    if choices.is_empty() {
      undo.clear()
    }
    match work {
      Done => return Ok(true)
      Eval(node, next) =>
        match node {
          Chars(ranges) =>
            if pos < size && python_case_contains(ranges, chars[pos].to_int()) {
              pos += 1
              work = next
              continue
            }
          Assert(kind) =>
            if kind.accept(chars, pos) {
              work = next
              continue
            }
          Seq(nodes) => {
            work = Sequence(nodes, 0, next)
            continue
          }
          Alt(nodes) => {
            work = Alternative(nodes, 0, next)
            continue
          }
          Group(id, body) => {
            if id < 1 || id > groups {
              return Err("Invalid Python capture index")
            }
            work = Eval(body, Capture(id, pos, next))
            continue
          }
          Ref(id, mode) => {
            if id < 1 || id > groups {
              return Err("Invalid Python capture index")
            }
            let (start, end) = captures[id]
            if start >= 0 && end - start <= size - pos {
              let mut at = start
              while at < end {
                if budget <= 0 {
                  return Err(PythonExecLimit)
                }
                budget -= 1
                if !python_reference_equal(chars[at], chars[pos], mode) {
                  break
                }
                at += 1
                pos += 1
              }
              if at == end {
                work = next
                continue
              }
            }
          }
          Conditional(id, yes, no) => {
            if id < 1 || id > groups {
              return Err("Invalid Python capture index")
            }
            let branch = if captures[id].0 >= 0 { yes } else { no }
            work = Eval(branch, next)
            continue
          }
          Atomic(body) => {
            work = Eval(body, Commit(choices.length(), next))
            continue
          }
          Look(positive, width, body) =>
            if pos >= width {
              let mark = choices.length()
              if !positive {
                // The fallback succeeds only if the entire body fails.
                choices.push((pos, next, undo.length()))
              }
              // The parser proves a fixed scalar width for lookbehind.
              // Keep the entire input visible to anchors and lookahead.
              work = Eval(body, EndLook(positive, pos, mark, next))
              pos -= width
              continue
            } else if !positive {
              work = next
              continue
            }
          Repeat(Chars(ranges), lower, upper, mode) if mode != 'l' => {
            // One deferred cursor covers every shorter prefix of a long
            // scalar run, including when a following reference must retry.
            let start = pos
            let limit = upper.unwrap_or(size)
            while pos < size && pos - start < limit {
              if budget <= 0 {
                return Err(PythonExecLimit)
              }
              budget -= 1
              if !python_case_contains(ranges, chars[pos].to_int()) {
                break
              }
              pos += 1
            }
            if pos - start >= lower {
              work = if mode == 'p' {
                next
              } else {
                Shorten(start + lower, next)
              }
              continue
            }
          }
          Repeat(_, _, _, _) => {
            work = Again(node, 0, -1, next)
            continue
          }
        }
      Sequence(nodes, index, next) => {
        if index < nodes.length() {
          work = Eval(nodes[index], Sequence(nodes, index + 1, next))
        } else {
          work = next
        }
        continue
      }
      Alternative(nodes, index, next) =>
        if index < nodes.length() {
          if index + 1 < nodes.length() {
            choices.push(
              (pos, Alternative(nodes, index + 1, next), undo.length()),
            )
          }
          work = Eval(nodes[index], next)
          continue
        }
      Capture(id, start, next) => {
        if !choices.is_empty() {
          undo.push((id, captures[id]))
        }
        captures[id] = (start, pos)
        work = next
        continue
      }
      EndLook(positive, start, mark, next) => {
        // Both kinds are atomic. Only positive success exports captures.
        choices.truncate(mark)
        if positive {
          pos = start
          work = next
          continue
        }
      }
      Commit(mark, next) => {
        choices.truncate(mark)
        work = next
        continue
      }
      Again(node, count, start, next) => {
        guard node is Repeat(body, lower, upper, mode) else {
          return Err("Invalid Python repetition")
        }
        // Required iterations can be empty. Once an optional iteration
        // made no progress, no more are attempted on that path.
        if upper == Some(count) || (count > lower && pos == start) {
          work = next
          continue
        }
        let repeat : PyWork = Again(node, count + 1, pos, next)
        // A possessive quantifier commits each completed iteration, even
        // before reaching its minimum (e.g. (?:aa|a){2}+ rejects "aa").
        let step : PyWork = if mode == 'p' {
          Eval(body, Commit(choices.length(), repeat))
        } else {
          Eval(body, repeat)
        }
        if count < lower {
          work = step
        } else if mode == 'l' {
          choices.push((pos, step, undo.length()))
          work = next
        } else {
          choices.push((pos, next, undo.length()))
          work = step
        }
        continue
      }
      Shorten(minimum, next) => {
        if pos > minimum {
          choices.push((pos - 1, work, undo.length()))
        }
        work = next
        continue
      }
    }
    // Every failed instruction falls through here. Restore both the
    // cursor and all captures overwritten on the rejected path.
    guard choices.pop() is Some((cursor, pending, mark)) else {
      return Ok(false)
    }
    while undo.length() > mark {
      let (id, old) = undo.pop().unwrap()
      captures[id] = old
    }
    pos = cursor
    work = pending
  }
  Err(PythonExecLimit)
}
