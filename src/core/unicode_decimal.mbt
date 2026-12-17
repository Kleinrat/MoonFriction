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

///|
// Fold only Unicode decimal digits. NFKC would also turn superscripts or
// circled characters into ordinary digits and change their numeric meaning.
fn fold_decimal_digits(raw : String) -> String {
  if !raw.iter().any(c => !c.is_ascii() && unicode_decimal(c) is Some(_)) {
    return raw
  }
  let ascii = StringBuilder()
  for c in raw {
    match unicode_decimal(c) {
      Some(d) => ascii.write_char((48 + d).to_char().unwrap())
      None => ascii.write_char(c)
    }
  }
  ascii.to_string()
}
