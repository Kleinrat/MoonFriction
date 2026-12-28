///|
/// Strict, dependency-free Table Schema v1 temporal normalization.
///
/// Supported default formats:
/// - date:      YYYY-MM-DD
/// - time:      hh:mm:ss with an optional fraction and optional Z or ±HH:MM
/// - datetime:  YYYY-MM-DDThh:mm:ss with an optional fractional-second suffix,
///              followed by Z or a ±HH:MM offset
/// - year:      YYYY, with optional minus sign and expanded digits
/// - yearmonth: YYYY-MM, with the same year syntax
///
/// Datetime values with a numeric offset are converted to UTC and rendered with
/// Z. Fractions are arbitrary-length digit strings with trailing zeroes removed.
/// `compare_temporal` compares the fixed-width second prefix separately from the
/// optional fraction, so values with and without fractions order correctly.
fn is_ascii_digit(raw : String, index : Int32) -> Bool {
  if index < 0 || index >= raw.length() {
    false
  } else {
    let code = raw.code_unit_at(index).to_int()
    code >= 48 && code <= 57
  }
}

///|
fn parse_digits(
  raw : String,
  start : Int32,
  count : Int32,
) -> Result[Int32, String] {
  if start < 0 || count <= 0 || start + count > raw.length() {
    return Err("Expected exactly " + count.to_string() + " digits")
  }
  let mut value = 0
  for index in start..<(start + count) {
    if !is_ascii_digit(raw, index) {
      return Err("Expected exactly " + count.to_string() + " ASCII digits")
    }
    value = value * 10 + (raw.code_unit_at(index).to_int() - 48)
  }
  Ok(value)
}

///|
fn expect_char(raw : String, index : Int32, expected : Char) -> Bool {
  index >= 0 &&
  index < raw.length() &&
  raw.code_unit_at(index).to_int() == expected.to_int()
}

///|
fn is_leap_year(year : Int32) -> Bool {
  year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
}

///|
fn days_in_month(year : Int32, month : Int32) -> Int32 {
  match month {
    1 | 3 | 5 | 7 | 8 | 10 | 12 => 31
    4 | 6 | 9 | 11 => 30
    2 => if is_leap_year(year) { 29 } else { 28 }
    _ => 0
  }
}

///|
fn valid_date(year : Int32, month : Int32, day : Int32) -> Bool {
  year >= 1 &&
  year <= 9999 &&
  month >= 1 &&
  month <= 12 &&
  day >= 1 &&
  day <= days_in_month(year, month)
}

///|
fn parse_date_at(
  raw : String,
  start : Int32,
) -> Result[(Int32, Int32, Int32), String] {
  if start < 0 || start + 10 > raw.length() {
    return Err("Expected date as YYYY-MM-DD")
  }
  if !expect_char(raw, start + 4, '-') || !expect_char(raw, start + 7, '-') {
    return Err("Expected date as YYYY-MM-DD")
  }
  let year = match parse_digits(raw, start, 4) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let month = match parse_digits(raw, start + 5, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let day = match parse_digits(raw, start + 8, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  if !valid_date(year, month, day) {
    return Err("Invalid calendar date")
  }
  Ok((year, month, day))
}

///|
fn trim_fraction(raw : String, start : Int32, end : Int32) -> String {
  let mut last = end
  while last > start && raw.code_unit_at(last - 1).to_int() == 48 {
    last = last - 1
  }
  if last == start {
    ""
  } else {
    raw[start:last].to_owned()
  }
}

///|
fn parse_time_at(
  raw : String,
  start : Int32,
  allow_leap_second~ : Bool = false,
) -> Result[(Int32, Int32, Int32, String, Int32), String] {
  if start < 0 || start + 8 > raw.length() {
    return Err("Expected time as hh:mm:ss")
  }
  if !expect_char(raw, start + 2, ':') || !expect_char(raw, start + 5, ':') {
    return Err("Expected time as hh:mm:ss")
  }
  let hour = match parse_digits(raw, start, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let minute = match parse_digits(raw, start + 3, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let second = match parse_digits(raw, start + 6, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let max_second = if allow_leap_second { 60 } else { 59 }
  if hour > 23 || minute > 59 || second > max_second {
    return Err("Invalid clock time")
  }
  let mut end = start + 8
  let mut fraction = ""
  if end < raw.length() && raw.code_unit_at(end).to_int() == 46 { // .
    let fraction_start = end + 1
    let mut fraction_end = fraction_start
    while fraction_end < raw.length() && is_ascii_digit(raw, fraction_end) {
      fraction_end = fraction_end + 1
    }
    if fraction_end == fraction_start {
      return Err("Expected fractional digits after .")
    }
    fraction = trim_fraction(raw, fraction_start, fraction_end)
    end = fraction_end
  }
  Ok((hour, minute, second, fraction, end))
}

///|
fn pad2(value : Int32) -> String {
  if value < 10 {
    "0" + value.to_string()
  } else {
    value.to_string()
  }
}

///|
fn pad4(value : Int32) -> String {
  if value < 10 {
    "000" + value.to_string()
  } else if value < 100 {
    "00" + value.to_string()
  } else if value < 1000 {
    "0" + value.to_string()
  } else {
    value.to_string()
  }
}

///|
fn format_date(year : Int32, month : Int32, day : Int32) -> String {
  pad4(year) + "-" + pad2(month) + "-" + pad2(day)
}

///|
fn format_time(hour : Int32, minute : Int32, second : Int32) -> String {
  pad2(hour) + ":" + pad2(minute) + ":" + pad2(second)
}

///|
fn format_time_fraction(
  hour : Int32,
  minute : Int32,
  second : Int32,
  fraction : String,
) -> String {
  if fraction == "" {
    format_time(hour, minute, second)
  } else {
    format_time(hour, minute, second) + "." + fraction
  }
}

///|
fn shift_date(
  year : Int32,
  month : Int32,
  day : Int32,
  delta : Int32,
) -> Result[(Int32, Int32, Int32), String] {
  let mut year = year
  let mut month = month
  let mut day = day
  if delta == -1 {
    if day > 1 {
      day = day - 1
    } else if month == 1 {
      year = year - 1
      month = 12
      day = 31
    } else {
      month = month - 1
      day = days_in_month(year, month)
    }
  } else if delta == 1 {
    if day < days_in_month(year, month) {
      day = day + 1
    } else if month == 12 {
      year = year + 1
      month = 1
      day = 1
    } else {
      month = month + 1
      day = 1
    }
  } else {
    return Err("Internal date shift supports one day only")
  }
  if year < 1 || year > 9999 {
    return Err("Datetime normalization leaves the supported year range")
  }
  Ok((year, month, day))
}

///|
fn parse_offset_at(raw : String, start : Int32) -> Result[Int32, String] {
  if start >= raw.length() {
    return Err("Expected timezone designator Z or ±HH:MM")
  }
  let code = raw.code_unit_at(start).to_int()
  if code == 90 { // Z
    if start + 1 != raw.length() {
      return Err("Unexpected characters after Z")
    }
    return Ok(0)
  }
  if code != 43 && code != 45 { // + or -
    return Err("Expected timezone designator Z or ±HH:MM")
  }
  if start + 6 != raw.length() || !expect_char(raw, start + 3, ':') {
    return Err("Expected numeric offset as ±HH:MM")
  }
  let hour = match parse_digits(raw, start + 1, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let minute = match parse_digits(raw, start + 4, 2) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  if hour > 23 || minute > 59 {
    return Err("Invalid timezone offset")
  }
  let seconds = hour * 3600 + minute * 60
  if code == 45 {
    Ok(-seconds)
  } else {
    Ok(seconds)
  }
}

///|
// UTC insertion dates derived from the public-domain IANA tzdb leapseconds
// file. Keep this in sync when IERS announces another leap second.
let leap_second_dates : Array[String] = [
  "1972-06-30", "1972-12-31", "1973-12-31", "1974-12-31", "1975-12-31", "1976-12-31",
  "1977-12-31", "1978-12-31", "1979-12-31", "1981-06-30", "1982-06-30", "1983-06-30",
  "1985-06-30", "1987-12-31", "1989-12-31", "1990-12-31", "1992-06-30", "1993-06-30",
  "1994-06-30", "1995-12-31", "1997-06-30", "1998-12-31", "2005-12-31", "2008-12-31",
  "2012-06-30", "2015-06-30", "2016-12-31",
]

///|
fn datetime_to_utc(
  date : (Int32, Int32, Int32),
  local_seconds : Int32,
  fraction : String,
  offset_seconds : Int32,
  leap_second~ : Bool = false,
) -> Result[String, String] {
  let mut date = date
  let mut total = local_seconds - offset_seconds
  while total < 0 {
    total = total + 86400
    date = match shift_date(date.0, date.1, date.2, -1) {
      Ok(value) => value
      Err(message) => return Err(message)
    }
  }
  while total >= 86400 {
    total = total - 86400
    date = match shift_date(date.0, date.1, date.2, 1) {
      Ok(value) => value
      Err(message) => return Err(message)
    }
  }
  let hour = total / 3600
  let minute = total % 3600 / 60
  let day = format_date(date.0, date.1, date.2)
  if leap_second && (total != 86399 || !leap_second_dates.contains(day)) {
    return Err("Second 60 requires a known UTC leap-second instant")
  }
  let second = if leap_second { 60 } else { total % 60 }
  Ok(day + "T" + format_time_fraction(hour, minute, second, fraction) + "Z")
}

///|
fn calendar_year_end(value : String, start : Int32) -> Int32 {
  let mut end = start
  while is_ascii_digit(value, end) {
    end += 1
  }
  end
}

///|
fn normalize_calendar_period(
  raw : String,
  has_month : Bool,
) -> Result[String, String] {
  let start = if expect_char(raw, 0, '-') { 1 } else { 0 }
  let end = calendar_year_end(raw, start)
  let width = end - start
  if width < 4 ||
    (width > 4 && expect_char(raw, start, '0')) ||
    raw[start:end] == "0000" {
    return Err("Expected a nonzero year with at least four digits")
  }
  if has_month {
    if raw.length() < end + 3 || !expect_char(raw, end, '-') {
      return Err("Expected year-month as YYYY-MM")
    }
    let month = match parse_digits(raw, end + 1, 2) {
      Ok(value) => value
      Err(message) => return Err(message)
    }
    if month < 1 || month > 12 {
      return Err("Invalid year-month")
    }
  }
  let suffix = end + (if has_month { 3 } else { 0 })
  if suffix == raw.length() {
    return Ok(raw)
  }
  match parse_offset_at(raw, suffix) {
    Ok(0) => Ok(raw[:suffix].to_owned() + "Z")
    Ok(seconds) if seconds >= -50400 && seconds <= 50400 => Ok(raw)
    _ => Err("Expected Z or a timezone offset within ±14:00")
  }
}

///|
/// Normalize one Table Schema v1 default-format temporal value.
/// A zoned time stays readable as default ISO even when UTC crosses
/// midnight. Use cast_cell to obtain a typed key shared with custom %z.
/// Returns Err for unsupported type names, malformed formats, impossible
/// calendar dates/clocks and out-of-range results of offset normalization.
pub fn normalize_temporal(
  type_name : String,
  raw : String,
) -> Result[String, String] {
  match type_name {
    "date" => {
      if raw.length() != 10 {
        return Err("Expected date as YYYY-MM-DD")
      }
      let (year, month, day) = match parse_date_at(raw, 0) {
        Ok(value) => value
        Err(message) => return Err(message)
      }
      Ok(format_date(year, month, day))
    }
    "time" => normalize_iso_time(raw, for_key=false)
    "datetime" => normalize_iso_datetime(raw, RequireZone)
    "year" => normalize_calendar_period(raw, false)
    "yearmonth" => normalize_calendar_period(raw, true)
    _ => Err("Unsupported temporal type: " + type_name)
  }
}

///|
priv enum MissingDatetimeZone {
  RequireZone
  AssumeUTC
  KeepLocal
}

///|
fn normalize_iso_datetime(
  raw : String,
  missing_zone : MissingDatetimeZone,
) -> Result[String, String] {
  if raw.length() < 19 || !expect_char(raw, 10, 'T') {
    return Err(
      if missing_zone is RequireZone {
        "Expected datetime as YYYY-MM-DDThh:mm:ssZ or ±HH:MM"
      } else {
        "Expected datetime as YYYY-MM-DDThh:mm:ss with optional Z or ±HH:MM"
      },
    )
  }
  let (year, month, day) = match parse_date_at(raw, 0) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  let (hour, minute, second, fraction, time_end) = match
    parse_time_at(raw, 11, allow_leap_second=true) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  if time_end == raw.length() && missing_zone is RequireZone && second != 60 {
    return Err(
      "Missing datetime zone. Strict validation requires Z or a numeric offset",
    )
  }
  if time_end == raw.length() && missing_zone is KeepLocal {
    if second == 60 {
      return Err("A leap second requires a known UTC instant")
    }
    return Ok(
      format_date(year, month, day) +
      "T" +
      format_time_fraction(hour, minute, second, fraction),
    )
  }
  let offset = if time_end == raw.length() && missing_zone is AssumeUTC {
    0
  } else {
    match parse_offset_at(raw, time_end) {
      Ok(value) => value
      Err(message) => return Err(message)
    }
  }
  let leap_second = second == 60
  let base_second = if leap_second { 59 } else { second }
  datetime_to_utc(
    (year, month, day),
    hour * 3600 + minute * 60 + base_second,
    fraction,
    offset,
    leap_second~,
  )
}

///|
fn time_utc_micros(
  hour : Int32,
  minute : Int32,
  second : Int32,
  fraction : String,
  offset : (Int32, Int32),
) -> Int64 {
  (hour * 3600 + minute * 60 + second - offset.0).to_int64() * 1000000L +
  (fraction_microseconds(fraction) - offset.1).to_int64()
}

///|
fn clock_from_micros(micros : Int64) -> String {
  let seconds = (micros / 1000000L).to_int()
  let digits = (1000000 + (micros % 1000000L).to_int()).to_string()
  format_time_fraction(
    seconds / 3600,
    seconds / 60 % 60,
    seconds % 60,
    trim_fraction(digits, 1, 7),
  )
}

///|
// Move a clock into the UTC day without wrapping at midnight. Use the
// smallest whole-minute offset that keeps the wall clock representable.
// This never rounds either seconds or fractional digits.
fn iso_clock(
  hour : Int32,
  minute : Int32,
  second : Int32,
  fraction : String,
  offset : Int32,
) -> String {
  let utc_minute = hour * 60 + minute - offset / 60
  let wall_minute = if utc_minute < 0 {
    0
  } else if utc_minute > 1439 {
    1439
  } else {
    utc_minute
  }
  let zone = wall_minute - utc_minute
  let suffix = if zone == 0 {
    "Z"
  } else {
    let n = if zone < 0 { -zone } else { zone }
    (if zone < 0 { "-" } else { "+" }) + pad2(n / 60) + ":" + pad2(n % 60)
  }
  format_time_fraction(wall_minute / 60, wall_minute % 60, second, fraction) +
  suffix
}

///|
fn normalize_iso_time(raw : String, for_key~ : Bool) -> Result[String, String] {
  let (h, m, s, f, end) = match parse_time_at(raw, 0) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  if end == raw.length() {
    return Ok(format_time_fraction(h, m, s, f))
  }
  match parse_offset_at(raw, end) {
    Err(message) => Err(message)
    Ok(zone) if for_key => Ok(canonical_zoned_time(h, m, s, f, (zone, 0)))
    Ok(zone) => Ok(iso_clock(h, m, s, f, zone))
  }
}

///|
// A typed cell must use one key across default, any and explicit %z
// formats, including previously serialized keys with sub-minute offsets.
fn temporal_cell_key(
  kind : FieldType,
  raw : String,
  format : String,
) -> Result[String, String] {
  if kind is Time && format == "default" {
    normalize_iso_time(raw, for_key=true)
  } else if kind is Time && format == "any" {
    normalize_any_clock(raw, for_key=true)
  } else {
    normalize_temporal_format(kind_label(kind), raw, format)
  }
}

///|
fn canonical_zoned_time(
  hour : Int32,
  minute : Int32,
  second : Int32,
  fraction : String,
  offset : (Int32, Int32),
) -> String {
  // Only ISO clocks can have more than six digits. They always have
  // whole-minute offsets and cannot use the microsecond key below.
  if fraction.length() > 6 {
    return iso_clock(hour, minute, second, fraction, offset.0)
  }
  let utc = time_utc_micros(hour, minute, second, fraction, offset)
  let last = 86399999999L
  if utc < 0L {
    "00:00:00+" + clock_from_micros(-utc)
  } else if utc > last {
    "23:59:59.999999-" + clock_from_micros(utc - last)
  } else {
    clock_from_micros(utc) + "Z"
  }
}

///|
fn canonical_time_parts(
  raw : String,
) -> (Int32, Int32, Int32, String, (Int32, Int32))? {
  guard parse_time_at(raw, 0) is Ok((hour, minute, second, fraction, end)) &&
    end < raw.length() &&
    offset_candidates(raw, end).last() is Some((offset, finish)) &&
    (fraction.length() <= 6 || (offset.0 % 60 == 0 && offset.1 == 0)) &&
    finish == raw.length() else {
    return None
  }
  Some((hour, minute, second, fraction, offset))
}

///|
// Both "any" and the Frictionless 5 ISO reader can yield either key. A literal %%z is text.
fn datetime_key_matches_format(format : String, value : String) -> Bool {
  if format == "any" || format == LocalIso {
    return true
  }
  let zoned = format == "default" ||
    format == "x-moonfriction-assume-utc" ||
    format.split("%%").any(part => part.contains("%z") || part.contains("%Z"))
  value.has_suffix("Z") == zoned
}

///|
fn is_canonical_temporal(
  kind : String,
  raw : String,
  format~ : String = "default",
) -> Bool {
  if kind == "year" && format == ReferenceYear {
    return temporal_domain_allows(format, raw)
  }
  if kind == "datetime" {
    return datetime_key_matches_format(format, raw) &&
      normalize_iso_datetime(raw, KeepLocal) == Ok(raw)
  }
  if kind == "time" && canonical_time_parts(raw) is Some((h, m, s, f, z)) {
    canonical_zoned_time(h, m, s, f, z) == raw ||
    (z.1 == 0 && z.0 % 60 == 0 && iso_clock(h, m, s, f, z.0) == raw)
  } else {
    normalize_temporal(kind, raw) == Ok(raw)
  }
}

///|
fn canonical_time_key(value : String) -> (Int64, String)? {
  canonical_time_parts(value).map(parts => {
    let micros = time_utc_micros(parts.0, parts.1, parts.2, parts.3, parts.4)
    let tail = if parts.3.length() > 6 { parts.3[6:].to_owned() } else { "" }
    (micros, tail)
  })
}

///|
fn compare_prefix(left : String, right : String, limit : Int32) -> Int32 {
  let mut index = 0
  while index < limit {
    let a = left.code_unit_at(index).to_int()
    let b = right.code_unit_at(index).to_int()
    if a < b {
      return -1
    }
    if a > b {
      return 1
    }
    index = index + 1
  }
  0
}

///|
fn fraction_at(value : String, base_length : Int32, end : Int32) -> String {
  if value.length() > base_length &&
    value.code_unit_at(base_length).to_int() == 46 {
    value[base_length + 1:end].to_owned()
  } else {
    ""
  }
}

///|
fn compare_fraction(left : String, right : String) -> Int32 {
  if left == right {
    0
  } else if left == "" {
    -1
  } else if right == "" {
    1
  } else {
    compare_strings(left, right)
  }
}

///|
fn compare_with_fraction(
  left : String,
  right : String,
  base_length : Int32,
  left_end : Int32,
  right_end : Int32,
) -> Int32 {
  let base = compare_prefix(left, right, base_length)
  if base != 0 {
    base
  } else {
    compare_fraction(
      fraction_at(left, base_length, left_end),
      fraction_at(right, base_length, right_end),
    )
  }
}

///|
fn compare_strings(left : String, right : String) -> Int32 {
  let limit = if left.length() < right.length() {
    left.length()
  } else {
    right.length()
  }
  let mut index = 0
  while index < limit {
    let a = left.code_unit_at(index).to_int()
    let b = right.code_unit_at(index).to_int()
    if a < b {
      return -1
    }
    if a > b {
      return 1
    }
    index = index + 1
  }
  if left.length() < right.length() {
    -1
  } else if left.length() > right.length() {
    1
  } else {
    0
  }
}

///|
fn compare_calendar_period(left : String, right : String) -> Int32 {
  let left_negative = expect_char(left, 0, '-')
  let right_negative = expect_char(right, 0, '-')
  if left_negative != right_negative {
    return if left_negative { -1 } else { 1 }
  }
  let start = if left_negative { 1 } else { 0 }
  let left_end = calendar_year_end(left, start)
  let right_end = calendar_year_end(right, start)
  let magnitude = if left_end < right_end {
    -1
  } else if left_end > right_end {
    1
  } else {
    compare_strings(
      left[start:left_end].to_owned(),
      right[start:right_end].to_owned(),
    )
  }
  if magnitude == 0 {
    compare_strings(left[left_end:].to_owned(), right[right_end:].to_owned())
  } else if left_negative {
    -magnitude
  } else {
    magnitude
  }
}

///|
/// Compare normalized values. Local and offset-aware times or datetimes
/// are incomparable.
/// None also denotes a local and zoned period whose order
/// depends on the unknown local offset (XML Schema Part 2 §3.2.7.4).
pub fn temporal_order(kind : String, left : String, right : String) -> Int32? {
  if kind == "datetime" &&
    (
      left.length() < 19 ||
      right.length() < 19 ||
      left.has_suffix("Z") != right.has_suffix("Z")
    ) {
    return None
  }
  if kind == "time" {
    return match (canonical_time_key(left), canonical_time_key(right)) {
      (Some((a, x)), Some((b, y))) =>
        Some(if a == b { compare_fraction(x, y) } else { a.compare(b) })
      (None, None) =>
        Some(
          compare_with_fraction(left, right, 8, left.length(), right.length()),
        )
      _ => None
    }
  }
  if kind != "year" && kind != "yearmonth" {
    return Some(compare_temporal(kind, left, right))
  }
  fn split(value : String) -> (String, Int32?) {
    let end = calendar_year_end(
        value,
        if value.has_prefix("-") {
          1
        } else {
          0
        },
      ) +
      (if kind == "year" { 0 } else { 3 })
    if end >= value.length() {
      return (value, None)
    }
    (
      value[:end].to_owned(),
      match parse_offset_at(value, end) {
        Ok(n) => Some(n)
        Err(_) => None
      },
    )
  }
  let (a, za) = split(left)
  let (b, zb) = split(right)
  let order = compare_calendar_period(a, b)
  // Distinct month starts are at least 28 days apart, versus 28 hours
  // maximum between two offsets. Only equal local periods can overlap.
  if order != 0 {
    return Some(order)
  }
  match (za, zb) {
    (None, None) => Some(0)
    (Some(x), Some(y)) => Some(y.compare(x))
    _ => None
  }
}

///|
/// Compare two normalized values.
/// Dates use chronological lexicographic order. Years compare as signed
/// magnitudes and clocks compare the second prefix before the fraction.
/// This legacy sort function groups local datetimes before UTC datetimes
/// and breaks ties lexically for incomparable periods.
/// Use temporal_order for constraints or comparisons that must expose incomparability.
pub fn compare_temporal(
  type_name : String,
  left : String,
  right : String,
) -> Int32 {
  match type_name {
    "time" =>
      temporal_order("time", left, right).unwrap_or_else(fn() {
        compare_strings(left, right)
      })
    "datetime" => {
      let zoned = left.has_suffix("Z")
      if zoned != right.has_suffix("Z") {
        return if zoned { 1 } else { -1 }
      }
      let suffix = if zoned { 1 } else { 0 }
      compare_with_fraction(
        left,
        right,
        19,
        left.length() - suffix,
        right.length() - suffix,
      )
    }
    "year" | "yearmonth" =>
      temporal_order(type_name, left, right).unwrap_or_else(fn() {
        compare_strings(left, right)
      })
    _ => compare_strings(left, right)
  }
}

///|
fn temporal_kind(kind : FieldType) -> Bool {
  kind is (Date | Time | DateTime | Year | YearMonth)
}

///|
// No datetime can satisfy a local bound and a UTC bound at the same time.
fn temporal_bounds_conflict(kind : FieldType, lo : String, hi : String) -> Bool {
  match temporal_order(kind_label(kind), lo, hi) {
    Some(order) => order > 0
    None => kind == DateTime
  }
}

///|
fn temporal_bound(
  constraints : Json,
  key : String,
  kind : FieldType,
  format : String,
  resource : String,
  field_name : String,
  errors : Array[Diagnostic],
) -> String? {
  let value = prop(constraints, key)
  if value is Null {
    return None
  }
  let parsed = match value {
    Number(_) if kind == Year && format == ReferenceYear =>
      cast_reference_year_number(value, [])
    String(raw) =>
      // Standard bound literals use the same format as data. Also accept
      // canonical literals so a descriptor can change its wire format safely.
      match temporal_cell_key(kind, raw, format) {
        Ok(value) => Ok(TemporalValue(value))
        Err(_) if kind is DateTime =>
          normalize_iso_datetime(raw, KeepLocal).map(value => {
            TemporalValue(value)
          })
        Err(_) if kind is Time &&
          format.split("%%").any(part => part.contains("%z")) =>
          if canonical_time_parts(raw) is Some(_) &&
            is_canonical_temporal("time", raw) {
            Ok(TemporalValue(raw))
          } else {
            Err("Expected time with a numeric offset")
          }
        Err(_) if kind is Time && canonical_time_parts(raw) is Some(_) =>
          Err("Unexpected time offset for this format")
        Err(_) => cast_json_cell(value, kind, [])
      }
    _ => cast_json_cell(value, kind, [])
  }
  // A canonical fallback must be comparable to the actual field values.
  if parsed is Ok(TemporalValue(normalized)) &&
    (kind != DateTime || datetime_key_matches_format(format, normalized)) &&
    temporal_domain_allows(format, normalized) {
    Some(normalized)
  } else {
    errors.push(
      issue("descriptor", resource, 0, field_name, "Invalid temporal " + key),
    )
    None
  }
}
