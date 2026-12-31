///|
// CPython 3.12 strptime and Unicode re.IGNORECASE share the same
// single-scalar equivalence classes. See scripts/check_python_case.py.
fn python_case_equal(a : Char, b : Char) -> Bool {
  temporal_literal_code(a.to_int()) == temporal_literal_code(b.to_int())
}

///|
fn python_case_contains(ranges : Array[(Int32, Int32)], code : Int32) -> Bool {
  let mut lo = 0
  let mut hi = ranges.length()
  while lo < hi {
    let mid = (lo + hi) / 2
    let (first, last) = ranges[mid]
    if code < first {
      hi = mid
    } else if code > last {
      lo = mid + 1
    } else {
      return true
    }
  }
  false
}

///|
// Expand the positive set before applying class negation. Visit only the
// pinned mappings, even for a range spanning the entire Unicode alphabet.
fn python_case_ranges(
  ranges : Array[(Int32, Int32)],
  ascii~ : Bool = false,
) -> Array[(Int32, Int32)] {
  let mut base = normalize_ranges(ranges.copy())
  // First include canonical forms, then all sources sharing those forms
  // (e.g. any of I, i, İ, ı implies the other three).
  for reverse in [false, true] {
    let result = base.copy()
    fn visit(first : Int32, last : Int32, step : Int32, delta : Int32) -> Unit {
      for code = first; code <= last; code = code + step {
        let (src, dst) = if reverse {
          (code + delta, code)
        } else {
          (code, code + delta)
        }
        if python_case_contains(base, src) {
          result.push((dst, dst))
        }
      }
    }
    visit(65, 90, 1, 32)
    if !ascii {
      for (first, last, step, delta) in temporal_literal_ranges {
        visit(first, last, step, delta)
      }
    }
    base = normalize_ranges(result)
  }
  base
}
