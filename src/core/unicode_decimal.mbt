///|
// Nd ranges consist of one or more contiguous blocks from zero to nine.
let unicode_decimal_ranges : Array[(Int32, Int32)] = unicode_property("Nd").unwrap()

///|
fn unicode_decimal(ch : Char) -> Int32? {
  let code = ch.to_int()
  if code < 128 {
    return if code >= 48 && code <= 57 { Some(code - 48) } else { None }
  }
  for (first, last) in unicode_decimal_ranges {
    if code < first {
      break
    }
    if code <= last {
      return Some((code - first) % 10)
    }
  }
  None
}
