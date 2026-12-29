///|
/// Parsed components for one custom temporal format. The parser only runs
/// after supports_temporal_format. Omitted components start at 1900-01-01 00:00.
priv struct ParsedTemporal {
  mut year : Int32?
  mut month : Int32
  mut day : Int32
  mut hour : Int32
  mut minute : Int32
  mut second : Int32
  mut fraction : String
  zoned : Bool
  mut utc_name : Bool
  offset : (Int32, Int32)
  mut ordinal : Int32
  mut iso_year : Int32
  mut week : Int32
  mut week_kind : Int32
  mut weekday : Int32
  mut meridiem : Int32
  mut twelve_hour : Bool
}

///|
fn empty_parsed_temporal() -> ParsedTemporal {
  {
    year: None,
    month: 1,
    day: 1,
    hour: 0,
    minute: 0,
    second: 0,
    fraction: "",
    zoned: false,
    utc_name: false,
    offset: (0, 0),
    ordinal: 0,
    iso_year: 0,
    week: -1,
    week_kind: 0,
    weekday: 0,
    meridiem: 0,
    twelve_hour: false,
  }
}

///|
fn expand_two_digit_year(year : Int32) -> Int32 {
  // POSIX strptime %y convention: 69..99 -> 1969..1999, 00..68 -> 2000..2068.
  if year >= 69 {
    1900 + year
  } else {
    2000 + year
  }
}

///|
fn parse_fraction_token(
  raw : String,
  start : Int32,
) -> Result[(String, Int32), String] {
  if start >= raw.length() || !is_ascii_digit(raw, start) {
    return Err("Expected 1-6 fractional digits for %f")
  }
  let mut end = start
  while end < raw.length() && end - start < 6 && is_ascii_digit(raw, end) {
    end = end + 1
  }
  Ok((trim_fraction(raw, start, end), end - start))
}

///|
fn fraction_microseconds(fraction : String) -> Int32 {
  let mut micros = 0
  for index in 0..<6 {
    micros *= 10
    if index < fraction.length() {
      micros += fraction.code_unit_at(index).to_int() - 48
    }
  }
  micros
}

///|
fn offset_pair(
  raw : String,
  start : Int32,
  ascii_tens : Bool,
) -> (Int32, Int32)? {
  if ascii_tens && !is_ascii_digit(raw, start) {
    return None
  }
  temporal_digits(raw, start, 2).map(pair => (pair.0, pair.1))
}

///|
// Record valid token endings. With %z followed by a literal digit, the last
// digit of an optional offset component may belong to the suffix.
fn offset_candidates(
  raw : String,
  start : Int32,
) -> Array[((Int32, Int32), Int32)] {
  let result = []
  if expect_char(raw, start, 'Z') {
    result.push(((0, 0), start + 1))
    return result
  }
  guard expect_char(raw, start, '+') || expect_char(raw, start, '-') else {
    return result
  }
  let sign = if expect_char(raw, start, '-') { -1 } else { 1 }
  guard offset_pair(raw, start + 1, false) is Some((hour, after_hour)) &&
    hour <= 23 else {
    return result
  }
  let colon = expect_char(raw, after_hour, ':')
  let minute_start = after_hour + (if colon { 1 } else { 0 })
  guard offset_pair(raw, minute_start, true) is Some((minute, after_minute)) &&
    minute <= 59 else {
    return result
  }
  let minutes = (hour * 60 + minute) * 60
  result.push(((sign * minutes, 0), after_minute))
  if colon && !expect_char(raw, after_minute, ':') {
    return result
  }
  let second_start = after_minute + (if colon { 1 } else { 0 })
  guard offset_pair(raw, second_start, true) is Some((second, after_second)) &&
    second <= 59 else {
    return result
  }
  let seconds = sign * (minutes + second)
  result.push(((seconds, 0), after_second))
  if expect_char(raw, after_second, '.') {
    let mut end = after_second + 1
    let mut micros = 0
    let mut place = 100000
    while place > 0 &&
          raw.get_char(end) is Some(ch) &&
          unicode_decimal(ch) is Some(digit) {
      micros += digit * place
      place /= 10
      end += if ch.to_int() > 0xFFFF { 2 } else { 1 }
      result.push(((seconds, sign * micros), end))
    }
  }
  result
}

///|
let temporal_months : Array[String] = [
  "january", "february", "march", "april", "may", "june", "july", "august", "september",
  "october", "november", "december",
]

///|
let temporal_weekdays : Array[String] = [
  "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
]

///|
fn match_temporal_name(
  raw : String,
  start : Int32,
  words : Array[String],
  short : Bool,
) -> Result[(Int32, Int32), String] {
  for index, word in words {
    let length = if short { 3 } else { word.length() }
    if start + length <= raw.length() &&
      raw[start:start + length].to_owned().to_lower() ==
      word[:length].to_owned() {
      return Ok((index + 1, length))
    }
  }
  Err("Expected a date or time name in the C locale")
}

///|
fn temporal_space(code : Int32) -> Bool {
  code.to_char() is Some(ch) && ch.is_whitespace()
}

///|
/// Expand C-locale formats without hiding literal %% sequences.
fn expand_temporal_pattern(raw : String) -> String {
  let out = StringBuilder()
  let mut index = 0
  while index < raw.length() {
    if expect_char(raw, index, '%') && index + 1 < raw.length() {
      let expanded = match raw.code_unit_at(index + 1).to_int() {
        99 => "%a %b %d %H:%M:%S %Y" // %c
        120 | 68 => "%m/%d/%y" // %x, %D
        88 | 84 => "%H:%M:%S" // %X, %T
        70 => "%Y-%m-%d" // %F
        82 => "%H:%M" // %R
        114 => "%I:%M:%S %p" // %r
        110 | 116 => " " // %n, %t
        _ => raw[index:index + 2].to_owned()
      }
      out.write_string(expanded)
      index += 2
    } else {
      let start = index
      index += 1
      while index < raw.length() && !expect_char(raw, index, '%') {
        index += 1
      }
      out.write_view(raw[start:index])
    }
  }
  out.to_string()
}

///|
// Assign one lexically valid numeric field. Calendar combinations are checked
// only after all tokens match, just as strptime builds the date after matching.
fn set_numeric_part(
  parts : ParsedTemporal,
  directive : Int32,
  value : Int32,
) -> Bool {
  let in_range = match directive {
    109 | 73 => value >= 1 && value <= 12 // %m, %I
    100 | 101 => value >= 1 && value <= 31 // %d, %e
    72 => value <= 23 // %H
    77 => value <= 59 // %M
    83 => value <= 61 // %S (leap seconds fail during clock validation)
    106 => value >= 1 && value <= 366 // %j
    86 | 85 | 87 => value <= 53 // %V, %U, %W
    117 => value >= 1 && value <= 7 // %u
    119 => value <= 6 // %w
    _ => true
  }
  guard in_range else { return false }
  match directive {
    89 => parts.year = Some(value)
    121 => parts.year = Some(expand_two_digit_year(value))
    109 => parts.month = value
    100 | 101 => parts.day = value
    72 | 73 => {
      parts.hour = value
      parts.twelve_hour = directive == 73
    }
    77 => parts.minute = value
    83 => parts.second = value
    106 => parts.ordinal = value
    71 => parts.iso_year = value
    86 | 85 | 87 =>
      // CPython resolves a calendar week before an ISO week, regardless of
      // their order in the pattern. Strict fields never mix these systems.
      if directive != 86 || parts.week_kind == 0 {
        parts.week_kind = directive
        parts.week = value
      }
    117 | 119 => parts.weekday = if value == 0 { 7 } else { value }
    _ => return false
  }
  true
}

///|
// strptime's regexes mix ASCII ranges and Unicode decimal digits. In %d,
// for instance, "2９" matches [1-2]\d, but "0９" does not match 0[1-9].
fn temporal_digit_spelling(
  directive : Int32,
  width : Int32,
  value : Int32,
  non_ascii : Int32,
) -> Bool {
  // %V permits a single digit or 01..53. In a mixed pattern the ISO
  // value is not used to resolve the date, but its spelling still matters.
  if directive == 86 && width == 2 && value == 0 {
    return false
  }
  if non_ascii == 0 {
    return true
  }
  match directive {
    89 | 121 | 71 => true // %Y %y %G
    100 | 101 => width == 2 && non_ascii == 1 && value >= 10 && value <= 29
    72 => width == 1 || (non_ascii == 1 && value < 20)
    77 | 83 => width == 1 || (non_ascii == 1 && value < 60)
    85 | 87 => width == 1 || (non_ascii == 1 && value < 50)
    86 => width == 1 || (non_ascii == 1 && value >= 10 && value < 50)
    106 =>
      match width {
        2 => non_ascii == 1 && value >= 10
        3 =>
          (value >= 100 && value <= 299 && non_ascii < 4) ||
          (value >= 10 && value <= 99 && non_ascii == 1) ||
          (value >= 300 && value <= 359 && non_ascii == 1)
        _ => false
      }
    _ => false
  }
}

///|
fn temporal_digits(
  raw : String,
  start : Int32,
  width : Int32,
) -> (Int32, Int32, Int32)? {
  let mut index = start
  let mut value = 0
  let mut non_ascii = 0
  for _ in 0..<width {
    guard raw.get_char(index) is Some(ch) && unicode_decimal(ch) is Some(digit) else {
      return None
    }
    value = value * 10 + digit
    non_ascii = non_ascii * 2 + (if ch.to_int() > 127 { 1 } else { 0 })
    index += if ch.to_int() > 0xFFFF { 2 } else { 1 }
  }
  Some((value, index, non_ascii))
}

///|
fn pattern_starts_numeric(format : String, index : Int32) -> Bool {
  if format.get_char(index) is Some(ch) && unicode_decimal(ch) is Some(_) {
    return true
  }
  guard expect_char(format, index, '%') && index + 1 < format.length() else {
    return false
  }
  "YymdeHIMSjGVUWuwf".contains(format[index + 1:index + 2].to_owned())
}

///|
fn temporal_literal_code(code : Int32) -> Int32 {
  if code >= 65 && code <= 90 {
    code + 32
  } else if code >= 128 {
    temporal_unicode_literal_code(code)
  } else {
    code
  }
}

///|
fn parse_with_pattern(
  raw : String,
  format : String,
  parts~ : ParsedTemporal = empty_parsed_temporal(),
  format_start~ : Int32 = 0,
  raw_start~ : Int32 = 0,
) -> Result[ParsedTemporal, String] {
  let mut format_index = format_start
  let mut raw_index = raw_start
  while format_index < format.length() {
    let format_code = format.code_unit_at(format_index).to_int()
    if format_code != 37 {
      if raw_index >= raw.length() {
        return Err("Missing input for format")
      }
      if temporal_space(format_code) {
        if !temporal_space(raw.code_unit_at(raw_index).to_int()) {
          return Err("Expected whitespace")
        }
        while raw_index < raw.length() &&
              temporal_space(raw.code_unit_at(raw_index).to_int()) {
          raw_index += 1
        }
        while format_index < format.length() &&
              temporal_space(format.code_unit_at(format_index).to_int()) {
          format_index += 1
        }
      } else {
        // Match one scalar per literal, including supplementary letters.
        // Full folding would let two input characters match one literal.
        guard raw.get_char(raw_index) is Some(actual) &&
          format.get_char(format_index) is Some(expected) &&
          (
            actual == expected ||
            temporal_literal_code(actual.to_int()) ==
            temporal_literal_code(expected.to_int())
          ) else {
          return Err("Literal format text does not match input")
        }
        raw_index += if actual.to_int() > 0xFFFF { 2 } else { 1 }
        format_index += if expected.to_int() > 0xFFFF { 2 } else { 1 }
      }
      continue
    }
    if format_index + 1 >= format.length() {
      return Err("Trailing % in temporal format")
    }
    let directive = format.code_unit_at(format_index + 1).to_int()
    format_index += 2
    match directive {
      37 => { // %%
        if !expect_char(raw, raw_index, '%') {
          return Err("Expected literal %")
        }
        raw_index += 1
      }
      102 => { // %f
        let (fraction, consumed) = match parse_fraction_token(raw, raw_index) {
          Ok(value) => value
          Err(message) => return Err(message)
        }
        // A following literal or date directive may own the last digits.
        if consumed > 1 && pattern_starts_numeric(format, format_index) {
          for n = consumed; n > 0; n = n - 1 {
            let candidate = {
              ..parts,
              fraction: trim_fraction(raw, raw_index, raw_index + n),
            }
            let suffix = parse_with_pattern(
              raw,
              format,
              parts=candidate,
              format_start=format_index,
              raw_start=raw_index + n,
            )
            if suffix is Ok(_) {
              return suffix
            }
          }
          return Err("Fractional digits do not match format suffix")
        }
        parts.fraction = fraction
        raw_index += consumed
      }
      122 => { // %z
        let candidates = offset_candidates(raw, raw_index)
        for i = candidates.length() - 1; i >= 0; i = i - 1 {
          let (offset, end) = candidates[i]
          let suffix = parse_with_pattern(
            raw,
            format,
            parts={ ..parts, offset, zoned: true, },
            format_start=format_index,
            raw_start=end,
          )
          if suffix is Ok(_) {
            return suffix
          }
        }
        return Err("UTC offset does not match format")
      }
      90 => { // %Z
        if raw_index + 3 > raw.length() ||
          !["UTC", "GMT"].contains(
            raw[raw_index:raw_index + 3].to_owned().to_upper(),
          ) {
          return Err("Expected UTC or GMT for %Z")
        }
        parts.utc_name = true
        raw_index += 3
      }
      98 | 66 | 104 | 97 | 65 | 112 => { // %b %B %h %a %A %p
        let words = match directive {
          98 | 66 | 104 => temporal_months
          97 | 65 => temporal_weekdays
          _ => ["am", "pm"]
        }
        let short = directive == 98 || directive == 104 || directive == 97
        let (value, consumed) = match
          match_temporal_name(raw, raw_index, words, short) {
          Ok(parsed) => parsed
          Err(message) => return Err(message)
        }
        match directive {
          98 | 66 | 104 => parts.month = value
          97 | 65 => parts.weekday = value
          _ => parts.meridiem = value - 1
        }
        raw_index += consumed
      }
      _ => {
        let (minimum, maximum) = match directive {
          89 | 71 => (4, 4) // %Y %G
          121 => (2, 2) // %y
          106 => (1, 3) // %j
          117 | 119 => (1, 1) // %u %w
          _ => (1, 2)
        }
        // %d, %e and %I allow one ASCII space before a single digit.
        let start = if (directive == 100 || directive == 101 || directive == 73) &&
          expect_char(raw, raw_index, ' ') {
          raw_index + 1
        } else {
          raw_index
        }
        let digit_limit = if start == raw_index { maximum } else { 1 }
        let adjacent = pattern_starts_numeric(format, format_index)
        let mut matched = false
        for width = digit_limit; width >= minimum; width = width - 1 {
          guard temporal_digits(raw, start, width)
            is Some((value, end, non_ascii)) &&
            temporal_digit_spelling(directive, width, value, non_ascii) else {
            continue
          }
          if adjacent && width > minimum {
            let candidate = { ..parts, year: parts.year, }
            if set_numeric_part(candidate, directive, value) {
              let suffix = parse_with_pattern(
                raw,
                format,
                parts=candidate,
                format_start=format_index,
                raw_start=end,
              )
              if suffix is Ok(_) {
                return suffix
              }
            }
          } else if set_numeric_part(parts, directive, value) {
            raw_index = end
            matched = true
            break
          }
        }
        if !matched {
          return Err("Numeric temporal field does not match format")
        }
      }
    }
  }
  if raw_index != raw.length() {
    return Err("Input has trailing characters not covered by format")
  }
  if parts.twelve_hour {
    if parts.hour < 1 || parts.hour > 12 {
      return Err("Invalid 12-hour clock value")
    }
    parts.hour = parts.hour % 12 + 12 * parts.meridiem
  }
  Ok(parts)
}

///|
fn year_length(year : Int32) -> Int32 {
  if is_leap_year(year) {
    366
  } else {
    365
  }
}

///|
fn jan_first_weekday(year : Int32) -> Int32 {
  let previous = year - 1
  (previous + previous / 4 - previous / 100 + previous / 400) % 7 + 1
}

///|
fn date_from_ordinal(year : Int32, ordinal : Int32) -> (Int32, Int32, Int32) {
  let mut year = year
  let mut day = ordinal
  if day < 1 {
    year -= 1
    day += year_length(year)
  } else if day > year_length(year) {
    day -= year_length(year)
    year += 1
  }
  let mut month = 1
  while month < 12 && day > days_in_month(year, month) {
    day -= days_in_month(year, month)
    month += 1
  }
  (year, month, day)
}

///|
fn parsed_calendar_date(
  parts : ParsedTemporal,
) -> Result[(Int32, Int32, Int32), String] {
  // Python 3.12 computes yearless February 29 in a leap year, then restores
  // 1900 before constructing a date. This matters when %j replaces the day.
  let leap_default = parts.year is None && parts.month == 2 && parts.day == 29
  let year = if parts.week_kind == 86 {
    parts.iso_year
  } else if leap_default {
    1904
  } else {
    parts.year.unwrap_or(1900)
  }
  if year < 1 || year > 9999 {
    return Err("Invalid calendar year")
  }
  let first = jan_first_weekday(year)
  // Explicit %j takes precedence over calendar components and %U/%W in
  // strptime. Each field must still match its lexical range. Day 366 in
  // an ordinary year is January 1 of the next year.
  let (resolved_year, m, d) = if parts.ordinal != 0 {
    date_from_ordinal(year, parts.ordinal)
  } else if parts.week_kind == 86 { // ISO week one contains Jan 4.
    let has_week_53 = first == 4 || (first == 3 && is_leap_year(year))
    if parts.week < 1 || parts.week > (if has_week_53 { 53 } else { 52 }) {
      return Err("Invalid ISO week number")
    }
    let monday = 4 - (first + 2) % 7
    date_from_ordinal(year, monday + (parts.week - 1) * 7 + parts.weekday - 1)
  } else if parts.week_kind != 0 && parts.weekday != 0 {
    if parts.week > 53 {
      return Err("Invalid week number")
    }
    let start = if parts.week_kind == 85 { 7 } else { 1 }
    let first_start = 1 + (start - first + 7) % 7
    let day_offset = (parts.weekday - start + 7) % 7
    // Week zero contains January 1. When January 1 starts a week,
    // %U/%W week zero and week one both begin on that day in strptime.
    let ordinal = if parts.week == 0 {
      1 - (first - start + 7) % 7 + day_offset
    } else {
      first_start + (parts.week - 1) * 7 + day_offset
    }
    date_from_ordinal(year, ordinal)
  } else {
    (year, parts.month, parts.day)
  }
  let y = if leap_default { 1900 } else { resolved_year }
  if !valid_date(y, m, d) {
    return Err("Invalid calendar date")
  }
  // Python treats a weekday written next to a calendar date as descriptive.
  Ok((y, m, d))
}

///|
fn canonical_from_parsed(
  type_name : String,
  parts : ParsedTemporal,
) -> Result[String, String] {
  match type_name {
    "date" =>
      parsed_calendar_date(parts).map(date => {
        format_date(date.0, date.1, date.2)
      })
    "time" => {
      if parts.second > 59 {
        return Err("Invalid clock time")
      }
      if parts.zoned {
        Ok(
          canonical_zoned_time(
            parts.hour,
            parts.minute,
            parts.second,
            parts.fraction,
            parts.offset,
          ),
        )
      } else {
        Ok(
          format_time_fraction(
            parts.hour,
            parts.minute,
            parts.second,
            parts.fraction,
          ),
        )
      }
    }
    "datetime" => {
      if parts.hour > 23 || parts.minute > 59 || parts.second > 59 {
        return Err("Invalid clock time")
      }
      let date = match parsed_calendar_date(parts) {
        Ok(date) => date
        Err(message) => return Err(message)
      }
      if !parts.zoned && !parts.utc_name {
        return Ok(
          format_date(date.0, date.1, date.2) +
          "T" +
          format_time_fraction(
            parts.hour,
            parts.minute,
            parts.second,
            parts.fraction,
          ),
        )
      }
      // Apply the fractional offset in integer microseconds. A negative
      // remainder borrows one second before normalizing the UTC date.
      let (offset_seconds, offset_micros) = parts.offset
      let difference = fraction_microseconds(parts.fraction) - offset_micros
      let mut local_seconds = parts.hour * 3600 +
        parts.minute * 60 +
        parts.second
      let micros = if difference < 0 {
        local_seconds -= 1
        difference + 1000000
      } else if difference >= 1000000 {
        local_seconds += 1
        difference - 1000000
      } else {
        difference
      }
      let digits = (1000000 + micros).to_string()
      datetime_to_utc(
        date,
        local_seconds,
        trim_fraction(digits, 1, 7),
        offset_seconds,
      )
    }
    _ => Err("Unsupported temporal type: " + type_name)
  }
}

///|
fn normalize_pattern(
  type_name : String,
  raw : String,
  format : String,
) -> Result[String, String] {
  let expanded = expand_temporal_pattern(format)
  let parts = match parse_with_pattern(raw, expanded) {
    Ok(value) => value
    Err(message) => return Err(message)
  }
  canonical_from_parsed(type_name, parts)
}

///|
fn supports_pattern(
  type_name : String,
  pattern : String,
  allow_week_fallback~ : Bool = false,
) -> Bool {
  let format = expand_temporal_pattern(pattern)
  if format.length() == 0 {
    return false
  }
  let mut seen = 0
  let mut index = 0
  while index < format.length() {
    let code = format.code_unit_at(index).to_int()
    if code == 37 { // %
      if index + 1 >= format.length() {
        return false
      }
      let directive = format.code_unit_at(index + 1).to_int()
      let flag = match directive {
        89 | 121 => 1 // year: %Y or %y
        109 | 98 | 66 | 104 => 2 // month
        100 | 101 => 4 // day
        72 => 8 // hour
        77 => 16 // minute
        83 => 32 // second
        122 | 90 => 64 // timezone
        102 => 128 // fractional seconds
        73 => 256 // 12-hour clock
        112 => 512 // AM or PM
        106 => 1024 // ordinal day
        71 => 2048 // ISO week-year
        86 => 4096 // ISO week
        85 | 87 => 8192 // Sunday/Monday-based week
        97 | 65 | 117 | 119 => 16384 // weekday
        37 => 0 // literal percent
        _ => return false
      }
      if flag != 0 {
        // strptime lets %f bind microseconds independently. The clock
        // fields omitted by the writer already default to zero.
        if (seen & flag) != 0 {
          return false
        }
        seen = seen | flag
      }
      index = index + 2
    } else {
      if !temporal_space(code) && (code < 32 || code == 127) {
        return false
      }
      index = index + 1
    }
  }
  let calendar = seen & (1 | 2 | 4 | 1024 | 2048 | 4096 | 8192)
  let weekday = (seen & 16384) != 0
  let iso = calendar & (2048 | 4096)
  let has_date = if iso != 0 {
    // ISO week dates need %G, %V and a weekday. Calendar fields may be
    // descriptive, but %j is incompatible and mixing week systems is ambiguous.
    iso == (2048 | 4096) &&
    weekday &&
    (calendar & 1024) == 0 &&
    (allow_week_fallback || (calendar & 8192) == 0)
  } else {
    // %j may accompany any subset of year/month/day. With no weekday, a
    // %U/%W token is descriptive only and cannot supply a date by itself.
    (calendar & (1 | 2 | 4 | 1024)) != 0 ||
    ((calendar & 8192) != 0 && (weekday || allow_week_fallback))
  }
  let clock = seen & (8 | 256 | 512)
  let valid_clock = clock == 0 || clock == 8 || clock == 256 || clock == 768
  let time_bits = seen & (8 | 16 | 32 | 64 | 128 | 256 | 512)
  match type_name {
    "date" => has_date && time_bits == 0
    "time" => valid_clock && time_bits != 0 && calendar == 0 && !weekday
    "datetime" =>
      valid_clock && (has_date || (calendar == 0 && !weekday && time_bits != 0))
    _ => false
  }
}

///|
/// Whether a Table Schema temporal type supports a format in this module.
/// `default` is supported for all five types; `any` and strptime patterns are
/// supported only for date/time/datetime. year/yearmonth have no format options
/// in Table Schema v1. Parsed fields can also carry an effective
/// x-moonfriction-* format from a per-field temporal policy.
pub fn supports_temporal_format(type_name : String, format : String) -> Bool {
  if format == "default" {
    match type_name {
      "date" | "time" | "datetime" | "year" | "yearmonth" => true
      _ => false
    }
  } else if format == "any" {
    match type_name {
      "date" | "time" | "datetime" => true
      _ => false
    }
  } else {
    (type_name == "date" && format is (ImportDate | ImportAnyDate)) ||
    (type_name == "year" && format == ReferenceYear) ||
    (type_name == "datetime" && format == LocalIso) ||
    temporal_policy_base(type_name, format) is Some(_) ||
    (
      format.has_prefix(ImportWeek) &&
      supports_pattern(
        type_name,
        format[ImportWeek.length():].to_owned(),
        allow_week_fallback=true,
      )
    ) ||
    supports_pattern(type_name, format)
  }
}

///|
// Only the day can carry an English ordinal suffix. Leave malformed text
// unchanged so the full pattern, including month and year, still has to match.
fn strip_day_ordinal(text : String) -> String {
  let mut start = 0
  while start < text.length() && !is_ascii_digit(text, start) {
    start += 1
  }
  let width = if is_ascii_digit(text, start + 1) { 2 } else { 1 }
  let end = start + width
  guard end + 2 < text.length() &&
    parse_digits(text, start, width) is Ok(day) &&
    day >= 1 &&
    day <= 31 else {
    return text
  }
  let suffix = if day >= 11 && day <= 13 {
    "th"
  } else {
    match day % 10 {
      1 => "st"
      2 => "nd"
      3 => "rd"
      _ => "th"
    }
  }
  if text[end:end + 2].to_owned().to_lower() == suffix {
    text[:end].to_owned() + text[end + 2:].to_owned()
  } else {
    text
  }
}

///|
// Only trim around complete numeric components. Removing all whitespace
// can join digits from separate tokens, or turn a dotted decimal into a
// date. Restrict this fallback to a year-last date with an explicit year.
fn import_date_components(raw : String) -> String {
  if !raw.iter().any(c => c.is_whitespace()) {
    return raw
  }
  let text = raw.trim().to_owned()
  for sep in ["/", "-"] {
    if text.contains(sep) {
      let parts = text.split(sep).take(4).collect()
      guard parts.length() == 3 else { return text }
      let fields = parts.map(part => part.trim().to_owned())
      for i, field in fields {
        let n = field.length()
        if (if i == 2 { n != 4 } else { n < 1 || n > 2 }) ||
          !field.iter().all(c => c >= '0' && c <= '9') {
          return text
        }
      }
      // With only a gap before the year the reference reader doesn't
      // resolve the final token as a year. Don't invent a calendar date.
      if parts[0].length() == fields[0].length() &&
        parts[1].length() == fields[1].length() {
        return text
      }
      return fields[0] + sep + fields[1] + sep + fields[2]
    }
  }
  text
}

///|
// The optional preference only breaks ties. A unique valid reading is
// independent of locale, as are compact, ISO and month-name forms.
fn normalize_any_date(
  raw : String,
  month_first~ : Bool? = None,
  on_ambiguous~ : (() -> Unit)? = None,
) -> Result[String, String] {
  if normalize_temporal("date", raw) is Ok(value) {
    return Ok(value)
  }
  let folded = fold_decimal_digits(raw)
  let text = if month_first is Some(_) {
    import_date_components(folded)
  } else {
    folded
  }
  if text.length() == 8 && text.iter().all(c => c >= '0' && c <= '9') {
    return normalize_pattern("date", text, "%Y%m%d")
  }
  for sep in ["-", "/", "."] {
    if text.contains(sep) {
      if parse_digits(text, 0, 4) is Ok(_) &&
        expect_char(text, 4, sep.to_array()[0]) {
        return normalize_pattern("date", text, "%Y" + sep + "%m" + sep + "%d")
      }
      // %d accepts a space-padded day but %m does not. A space must
      // never decide which component is the month in a year-last date.
      if text.iter().any(c => c.is_whitespace()) {
        return Err("Use an explicit date format for space-padded components")
      }
      let dmy = normalize_pattern("date", text, "%d" + sep + "%m" + sep + "%Y")
      let mdy = normalize_pattern("date", text, "%m" + sep + "%d" + sep + "%Y")
      return match (dmy, mdy) {
        (Ok(a), Ok(b)) if a != b =>
          match month_first {
            Some(true) => {
              if on_ambiguous is Some(emit) {
                emit()
              }
              Ok(b)
            }
            Some(false) => Ok(a)
            None => Err("Ambiguous date: declare an explicit day/month order")
          }
        (Ok(value), _) | (_, Ok(value)) => Ok(value)
        _ => Err("Invalid calendar date")
      }
    }
  }
  if text.iter().any(c => c.is_whitespace()) {
    let named_date = strip_day_ordinal(text)
    for
      pattern in [
        "%d %B %Y", "%d %b %Y", "%d %B, %Y", "%d %b, %Y", "%B %d, %Y", "%b %d, %Y",
        "%B %d %Y", "%b %d %Y",
      ] {
      if normalize_pattern("date", named_date, pattern) is Ok(value) {
        return Ok(value)
      }
    }
  }
  Err("No unambiguous supported date form matched")
}

///|
// Explicit formats need no warning. An automatic tie-break only warns
// for distinct dates, so 01/01/2024 remains unambiguous.
fn normalize_import_date(
  raw : String,
  format : String,
  on_fallback? : () -> Unit,
) -> Result[String, String] {
  if format == ImportAnyDate {
    return normalize_any_date(
      raw,
      month_first=Some(true),
      on_ambiguous=on_fallback,
    )
  }
  if normalize_temporal("date", raw) is Ok(value) {
    return Ok(value)
  }
  let fallback = normalize_pattern("date", raw, "%Y-%m-%d")
  if fallback is Ok(_) && on_fallback is Some(emit) {
    emit()
  }
  fallback
}

///|
fn has_meridiem(raw : String) -> Bool {
  let end = raw.length()
  end >= 3 &&
  temporal_literal_code(raw.code_unit_at(end - 1).to_int()) == 'm'.to_int() &&
  temporal_literal_code(raw.code_unit_at(end - 2).to_int()).to_char()
  is Some('a' | 'p')
}

///|
fn normalize_any_clock(raw : String, for_key~ : Bool) -> Result[String, String] {
  if has_meridiem(raw) {
    let end = raw.length()
    if raw.iter().any(ch => ch.to_int() > 127 && unicode_decimal(ch) is Some(_)) {
      return Err("Expected ASCII digits for this temporal format")
    }
    let marker = if temporal_space(raw.code_unit_at(end - 3).to_int()) {
      " %p"
    } else {
      "%p"
    }
    for clock in ["%I", "%I:%M", "%I:%M:%S", "%I:%M:%S.%f"] {
      if normalize_pattern("time", raw, clock + marker) is Ok(value) {
        return Ok(value)
      }
    }
  }
  normalize_iso_time(raw, for_key~)
}

///|
// Split from the right so that English month names and ordinal days stay
// with the date. The two existing parsers check the full date and clock.
fn normalize_any_datetime(raw : String) -> Result[String, String] {
  if has_meridiem(raw) {
    let mut start = raw.length() - 2
    while start > 0 && temporal_space(raw.code_unit_at(start - 1).to_int()) {
      start -= 1
    }
    while start > 0 && !temporal_space(raw.code_unit_at(start - 1).to_int()) {
      start -= 1
    }
    let mut end = start
    while end > 0 && temporal_space(raw.code_unit_at(end - 1).to_int()) {
      end -= 1
    }
    guard end > 0 &&
      normalize_any_date(raw[:end].to_owned()) is Ok(day) &&
      normalize_any_clock(raw[start:].to_owned(), for_key=false) is Ok(clock) else {
      return Err("Expected an unambiguous date followed by a 12-hour clock")
    }
    return Ok(day + "T" + clock)
  }
  if expect_char(raw, 10, 'T') {
    return normalize_iso_datetime(raw, KeepLocal)
  }
  // Preserve the existing space-separated formats, including %z offsets
  // with seconds. A clock without %z stays local.
  for suffix in [".%f%z", "%z", ".%f", ""] {
    if normalize_pattern("datetime", raw, "%Y-%m-%d %H:%M:%S" + suffix)
      is Ok(value) {
      return Ok(value)
    }
  }
  Err("No unambiguous supported datetime form matched")
}

///|
fn normalize_any(type_name : String, raw : String) -> Result[String, String] {
  if type_name == "date" {
    return normalize_any_date(raw)
  }
  if type_name == "time" {
    return normalize_any_clock(raw, for_key=false)
  }
  if raw.iter().any(ch => ch.to_int() > 127 && unicode_decimal(ch) is Some(_)) {
    return Err("Expected ASCII digits for this temporal format")
  }
  match type_name {
    "datetime" => normalize_any_datetime(raw)
    _ => Err("Unsupported temporal type for any: " + type_name)
  }
}

///|
/// Normalize one Table Schema v1 temporal value with a supported format.
///
/// Supports calendar, ordinal, week-date, 12/24-hour and timezone patterns.
/// Formats use the C locale and %Z accepts UTC or GMT. Unknown directives
/// and duplicate components are rejected. Missing calendar or clock components
/// default to 1900-01-01 at midnight. An explicit %j resolves the date even
/// when month/day or %U/%W disagree. Literal letters ignore case one Unicode
/// scalar at a time, following CPython 3.12 strptime.
/// Numeric directives use their own ASCII and Unicode digit positions. `%y` uses the
/// POSIX 69/68 pivot; `%f` accepts one to six fractional digits and trims trailing
/// zeroes. %z accepts seconds and fractional seconds. An offset time preserves
/// its signed UTC difference from midnight for comparison. Datetimes without
/// %z or %Z keep their local clock. Only the assume-utc policy supplies a zone.
/// `any` accepts only a small documented unambiguous set, never a guessed
/// day/month order.
pub fn normalize_temporal_format(
  type_name : String,
  raw : String,
  format : String,
) -> Result[String, String] {
  if !supports_temporal_format(type_name, format) {
    return Err("Unsupported temporal format: " + type_name + " / " + format)
  }
  if format == ReferenceYear {
    guard temporal_digits(raw, 0, 4) is Some((year, end, _)) &&
      end == raw.length() else {
      return Err("Expected four decimal digits for a year from 0000 to 9999")
    }
    return Ok(pad4(year))
  }
  if !temporal_domain_allows(format, raw) {
    return Err("Expected a year from 0001 to 9999")
  }
  match format {
    "default" | "x-moonfriction-four-digits" =>
      normalize_temporal(type_name, raw)
    "any" => normalize_any(type_name, raw)
    ImportDate | ImportAnyDate => normalize_import_date(raw, format)
    "x-moonfriction-unpadded" => normalize_pattern("date", raw, "%Y-%m-%d")
    "x-moonfriction-month-first" =>
      normalize_any_date(raw, month_first=Some(true))
    "x-moonfriction-day-first" =>
      normalize_any_date(raw, month_first=Some(false))
    LocalIso => normalize_iso_datetime(raw, KeepLocal)
    "x-moonfriction-assume-utc" => normalize_iso_datetime(raw, AssumeUTC)
    _ if format.has_prefix(ImportWeek) =>
      normalize_pattern(type_name, raw, format[ImportWeek.length():].to_owned())
    _ => normalize_pattern(type_name, raw, format)
  }
}
