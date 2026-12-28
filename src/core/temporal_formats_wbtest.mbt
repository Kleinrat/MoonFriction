///|
test "format support covers default, any and supported strptime directives" {
  for type_name in ["date", "time", "datetime", "year", "yearmonth"] {
    assert_true(supports_temporal_format(type_name, "default"))
  }
  assert_true(supports_temporal_format("date", "any"))
  assert_true(supports_temporal_format("time", "any"))
  assert_true(supports_temporal_format("datetime", "any"))
  assert_false(supports_temporal_format("year", "any"))
  assert_false(supports_temporal_format("yearmonth", "%Y-%m"))

  assert_true(supports_temporal_format("date", "%Y-%m-%d"))
  assert_true(supports_temporal_format("date", "%d/%m/%Y"))
  assert_true(supports_temporal_format("date", "%Y%m%d"))
  assert_true(supports_temporal_format("time", "%H:%M:%S"))
  assert_true(supports_temporal_format("datetime", "%Y-%m-%dT%H:%M:%S%z"))
  assert_true(supports_temporal_format("datetime", "%Y-%m-%d %H:%M:%S"))
  assert_true(supports_temporal_format("date", "%Y-%m-%d%%"))
  assert_true(supports_temporal_format("time", "%H:%M:%S.%f"))
  assert_true(supports_temporal_format("datetime", "%Y-%m-%dT%H:%M:%S.%f%z"))
}

///|
test "format support rejects unknown, duplicate and misplaced directives" {
  for
    format in [
      "%Q", "%G", "%Y-%m-%d%", "%Y-%m-%d %H:%M", "%Y-%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z%z",
      "%Y-%m-%d%Q",
    ] {
    assert_false(supports_temporal_format("date", format))
  }
  assert_false(supports_temporal_format("date", "%Y-%m-%dT%H:%M:%S"))
  assert_false(supports_temporal_format("time", "%Y-%m-%d"))
  assert_false(supports_temporal_format("date", "%Y-%m-%d %z"))
  assert_true(supports_temporal_format("datetime", "%Y年%m月%d日"))
  assert_false(supports_temporal_format("date", ""))
  assert_false(supports_temporal_format("date", "%"))
  assert_false(supports_temporal_format("date", "%Y-%m-%d.%f"))
  assert_true(supports_temporal_format("time", "%f%H:%M:%S"))
  assert_false(supports_temporal_format("time", "%H:%M:%S.%f.%f"))
}

///|
test "custom date formats normalize through the default normalizer" {
  assert_eq(
    normalize_temporal_format("date", "31/12/2024", "%d/%m/%Y"),
    Ok("2024-12-31"),
  )
  assert_eq(
    normalize_temporal_format("date", "20241231", "%Y%m%d"),
    Ok("2024-12-31"),
  )
  assert_eq(
    normalize_temporal_format("date", "24-12-31", "%y-%m-%d"),
    Ok("2024-12-31"),
  )
  assert_eq(
    normalize_temporal_format("date", "2024-01-01%", "%Y-%m-%d%%"),
    Ok("2024-01-01"),
  )
  assert_true(
    normalize_temporal_format("date", "31/02/2024", "%d/%m/%Y") is Err(_),
  )
  assert_true(
    normalize_temporal_format("date", "2024-01-01", "%d/%m/%Y") is Err(_),
  )
}

///|
test "compact numeric fields use strptime splits before calendar validation" {
  for
    (raw, format, expected) in [
      ("2024229", "%Y%m%d", "2024-02-29"),
      ("202412", "%Y%m%d", "2024-01-02"),
      ("2024129", "%Y%m%d", "2024-12-09"),
      ("322024", "%d%m%Y", "2024-02-03"),
      ("2912024", "%d%m%Y", "2024-01-29"),
      ("20242 9", "%Y%m%d", "2024-02-09"),
      ("2024年229日", "%Y年%m%d日", "2024-02-29"),
    ] {
    assert_eq(normalize_temporal_format("date", raw, format), Ok(expected))
  }
  for
    raw in ["2023229", "2024231", "202400", "202402300", "2024129x", "20242 29"] {
    assert_true(normalize_temporal_format("date", raw, "%Y%m%d") is Err(_))
  }
}

///|
test "Unicode literals match date, time and datetime without changing the calendar" {
  assert_eq(
    normalize_temporal_format("date", "2024年02月29日", "%Y年%m月%d日"),
    Ok("2024-02-29"),
  )
  assert_eq(
    normalize_temporal_format(
      "date", "📅2024 🗓02月29日%", "📅%Y　🗓%m月%d日%%",
    ),
    Ok("2024-02-29"),
  )
  assert_eq(
    normalize_temporal_format("time", "11时05分", "%H时%M分"),
    Ok("11:05:00"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024年02月29日11时05分", "%Y年%m月%d日%H时%M分",
    ),
    Ok("2024-02-29T11:05:00"),
  )
  for value in ["2023年02月29日", "2024年02月29号", "2024年02月29"] {
    assert_true(
      normalize_temporal_format("date", value, "%Y年%m月%d日") is Err(_),
    )
  }
}

///|
test "two-digit year uses the POSIX 69/68 pivot" {
  assert_eq(
    normalize_temporal_format("date", "69-01-01", "%y-%m-%d"),
    Ok("1969-01-01"),
  )
  assert_eq(
    normalize_temporal_format("date", "68-12-31", "%y-%m-%d"),
    Ok("2068-12-31"),
  )
}

///|
test "custom time formats are strict and reject seconds outside clock" {
  assert_eq(
    normalize_temporal_format("time", "23-59-58", "%H-%M-%S"),
    Ok("23:59:58"),
  )
  assert_true(
    normalize_temporal_format("time", "24:00:00", "%H:%M:%S") is Err(_),
  )
  assert_true(normalize_temporal_format("time", "12:00", "%H:%M:%S") is Err(_))
}

///|
test "strptime %I accepts one space before a single ASCII hour digit" {
  assert_eq(
    normalize_temporal_format("time", " 1:30 AM", "%I:%M %p"),
    Ok("01:30:00"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024年02月29日[ 9:30 PM]", "%Y年%m月%d日[%I:%M %p]",
    ),
    Ok("2024-02-29T21:30:00"),
  )
  for
    raw in [
      " 0:30 PM", " 09:30 PM", " 13:30 PM", " ９:30 PM", "  9:30 PM", "\t9:30 PM",
    ] {
    assert_true(normalize_temporal_format("time", raw, "%I:%M %p") is Err(_))
  }
  assert_true(normalize_temporal_format("time", " 9:30", "%H:%M") is Err(_))
}

///|
test "custom datetime offset formats normalize to UTC" {
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01 01:30:00+01:30", "%Y-%m-%d %H:%M:%S%z",
    ),
    Ok("2024-01-01T00:00:00Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01T01:30:00+0130", "%Y-%m-%dT%H:%M:%S%z",
    ),
    Ok("2024-01-01T00:00:00Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01T00:00:00Z", "%Y-%m-%dT%H:%M:%S%z",
    ),
    Ok("2024-01-01T00:00:00Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01T00:00:00+0000", "%Y-%m-%dT%H:%M:%S%z",
    ),
    Ok("2024-01-01T00:00:00Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01 00:30:00-01:00", "%Y-%m-%d %H:%M:%S%z",
    ),
    Ok("2024-01-01T01:30:00Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-03-01T00:30:00+01:00", "%Y-%m-%dT%H:%M:%S%z",
    ),
    Ok("2024-02-29T23:30:00Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01 00:00:00", "%Y-%m-%d %H:%M:%S",
    ),
    Ok("2024-01-01T00:00:00"),
  )
  assert_true(
    normalize_temporal_format(
      "datetime", "2024-01-01 00:00:00", "%Y-%m-%dT%H:%M:%S%z",
    )
    is Err(_),
  )
  assert_true(
    normalize_temporal_format(
      "datetime", "2024-01-01T00:00:00+24:00", "%Y-%m-%dT%H:%M:%S%z",
    )
    is Err(_),
  )
}

///|
test "strptime %f supports one to six digits with Python-style truncation" {
  assert_eq(
    normalize_temporal_format("time", "12:00:00.5", "%H:%M:%S.%f"),
    Ok("12:00:00.5"),
  )
  assert_eq(
    normalize_temporal_format("time", "12:00:00.500000", "%H:%M:%S.%f"),
    Ok("12:00:00.5"),
  )
  assert_eq(
    normalize_temporal_format("time", "12:00:00.000000", "%H:%M:%S.%f"),
    Ok("12:00:00"),
  )
  assert_eq(
    normalize_temporal_format("time", "12:00:00.000001", "%H:%M:%S.%f"),
    Ok("12:00:00.000001"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-01-01T00:00:00.250000+01:00", "%Y-%m-%dT%H:%M:%S.%f%z",
    ),
    Ok("2023-12-31T23:00:00.25Z"),
  )
  assert_true(
    normalize_temporal_format("time", "12:00:00.1234567", "%H:%M:%S.%f")
    is Err(_),
  )
  assert_true(
    normalize_temporal_format("time", "12:00:00.", "%H:%M:%S.%f") is Err(_),
  )
  assert_true(
    normalize_temporal_format("time", "12:00:00.a", "%H:%M:%S.%f") is Err(_),
  )
}

///|
test "any accepts only documented unambiguous forms" {
  assert_eq(
    normalize_temporal_format("date", "2024-12-31", "any"),
    Ok("2024-12-31"),
  )
  assert_eq(
    normalize_temporal_format("date", "2024/12/31", "any"),
    Ok("2024-12-31"),
  )
  assert_eq(
    normalize_temporal_format("date", "2024.12.31", "any"),
    Ok("2024-12-31"),
  )
  for
    text in [
      "31/12/2024", "12/31/2024", "20241231", "31 Dec 2024", "December 31, 2024",
      "𝟚𝟘𝟚𝟜/12/31",
    ] {
    assert_eq(normalize_temporal_format("date", text, "any"), Ok("2024-12-31"))
  }
  assert_eq(
    normalize_temporal_format("date", "2024-2-9", "any"),
    Ok("2024-02-09"),
  )
  for
    text in [
      "20230229", "20240230", "2024029", "29 February 2023", "1/2/2024", "03-04-2024",
      "2024/13/02",
    ] {
    assert_true(normalize_temporal_format("date", text, "any") is Err(_))
  }
  for text in [" 1/2/2024", "1/ 2/2024", "1- 2-2024", " 1.2.2024"] {
    assert_true(normalize_temporal_format("date", text, "any") is Err(_))
  }
  assert_eq(
    normalize_temporal_format("date", "29\tFebruary\t2024", "any"),
    Ok("2024-02-29"),
  )
  assert_eq(
    normalize_temporal_format("time", "12:34:56", "any"),
    Ok("12:34:56"),
  )
  assert_eq(
    normalize_temporal_format("datetime", "2024-01-01 01:30:00+01:00", "any"),
    Ok("2024-01-01T00:30:00Z"),
  )
  assert_eq(
    normalize_temporal_format("datetime", "2024-01-01 01:30:00.25+01:00", "any"),
    Ok("2024-01-01T00:30:00.25Z"),
  )
}

///|
test "any dates recognize English ordinal days with a month name and full year" {
  for
    (raw, expected) in [
      ("10th Jan 1969", "1969-01-10"),
      ("1st January, 2024", "2024-01-01"),
      ("02nd Feb 2024", "2024-02-02"),
      ("March 3rd, 2024", "2024-03-03"),
      ("April 11th 2024", "2024-04-11"),
      ("12th May 2024", "2024-05-12"),
      ("13th Jun 2024", "2024-06-13"),
      ("July 21st 2024", "2024-07-21"),
      ("22nd Aug 2024", "2024-08-22"),
      ("23rd September 2024", "2024-09-23"),
      ("29th February 2024", "2024-02-29"),
      ("31ST DEC 2024", "2024-12-31"),
    ] {
    assert_eq(normalize_temporal_format("date", raw, "any"), Ok(expected))
    assert_true(normalize_temporal_format("date", raw, "default") is Err(_))
  }
  for
    raw in [
      "0th Jan 2024", "Jan 1th, 2024", "11st May 2024", "June 12nd 2024", "13rd Jan 2024",
      "Feb 29th 2023", "Apr 31st 2024", "32nd May 2024", "Jan 1 2024th", "10th Jan nineteen sixty nine",
      "10th Jan 69", "10th Jan 1969 9 am", "1st/2/2024", "1thth May 2024",
    ] {
    assert_true(normalize_temporal_format("date", raw, "any") is Err(_))
  }
}

///|
test "any clocks accept standalone AM and PM" {
  for
    (raw, expected) in [
      ("3:00 am", "03:00:00"),
      ("12 AM", "00:00:00"),
      ("12pm", "12:00:00"),
      ("3:09PM", "15:09:00"),
      ("09:12:15\tPm", "21:12:15"),
      ("1:02:03.004500 pm", "13:02:03.0045"),
    ] {
    assert_eq(normalize_temporal_format("time", raw, "any"), Ok(expected))
    assert_true(normalize_temporal_format("time", raw, "default") is Err(_))
  }
  for
    raw in [
      "0 am", "00:00 PM", "13:00 pm", "3:60 am", "3:59:60 pm", "3:00", "3:00 am UTC",
      "3:00 pm+0100", "3:00 pm pm", "3:00:00.1234567 pm",
    ] {
    assert_true(normalize_temporal_format("time", raw, "any") is Err(_))
  }
}

///|
test "any local datetimes keep the full clock without relaxing the UTC default" {
  for
    (raw, expected) in [
      ("10th Jan 1969 9 am", "1969-01-10T09:00:00"),
      ("2014-01-01T06:00:00", "2014-01-01T06:00:00"),
      ("29th February 2024 12 am", "2024-02-29T00:00:00"),
      ("February 29th, 2024 12:30PM", "2024-02-29T12:30:00"),
      ("29 Feb 2024 9:01:02.123456 pm", "2024-02-29T21:01:02.123456"),
      ("2024-02-29 00:00:00", "2024-02-29T00:00:00"),
      ("9999-12-31T23:59:59.0000000010", "9999-12-31T23:59:59.000000001"),
    ] {
    assert_eq(normalize_temporal_format("datetime", raw, "any"), Ok(expected))
    assert_true(normalize_temporal_format("datetime", raw, "default") is Err(_))
  }
  for
    raw in [
      "29th February 2023 9 am", "31st Apr 2024 12 pm", "11st May 2024 9 am", "29 Feb 2024 13 pm",
      "29 Feb 2024 0 am", "29 Feb 2024 pm", "9 am", "01/02/2024 9 am", "2023-02-29 00:00:00",
      "2016-12-31T23:59:60", "2023-02-29T00:00:00", "2024-01-01T24:00:00", "2024-01-01T12:00:00.",
      "2024-01-01T12:00:00+24:00", "2024-01-01T12:00:00Zextra",
    ] {
    assert_true(normalize_temporal_format("datetime", raw, "any") is Err(_))
  }
}

///|
test "explicit datetime formats distinguish zone directives from literals" {
  for
    (raw, fmt, expected) in [
      ("21/11/06 16:30", "%d/%m/%y %H:%M", "2006-11-21T16:30:00"),
      ("29/02/24 16:30", "%d/%m/%y %H:%M", "2024-02-29T16:30:00"),
      ("2024-02-29 16:30Z", "%F %RZ", "2024-02-29T16:30:00"),
      ("2024-02-29 16:30%z", "%F %R%%z", "2024-02-29T16:30:00"),
      ("2024-02-29 16:30 UTC", "%F %R %Z", "2024-02-29T16:30:00Z"),
      ("2024-03-01 00:30+0800", "%F %R%z", "2024-02-29T16:30:00Z"),
    ] {
    assert_eq(normalize_temporal_format("datetime", raw, fmt), Ok(expected))
    assert_true(is_canonical_temporal("datetime", expected, format=fmt))
  }
  assert_true(
    normalize_temporal_format("datetime", "29/02/23 16:30", "%d/%m/%y %H:%M")
    is Err(_),
  )
}

///|
test "local datetime bounds and enums compare full fractions and reject UTC guesses" {
  let earlier = "2024-02-29T16:30:00.000000001"
  let later = "2024-02-29T16:30:00.000000002"
  assert_eq(temporal_order("datetime", earlier, later), Some(-1))
  assert_eq(temporal_order("datetime", later, earlier), Some(1))
  assert_eq(temporal_order("datetime", earlier, earlier + "Z"), None)
  assert_eq(temporal_order("datetime", later + "Z", earlier), None)
  assert_true(compare_temporal("datetime", earlier, earlier + "Z") != 0)
  let text =
    #|{"fields":[{"name":"t","type":"datetime","format":"any",
    #|"constraints":{"minimum":"2024-02-29T16:30:00.000000001","maximum":"2024-02-29T16:30:00.000000002",
    #|"enum":["2024-02-29T16:30:00.000000001","2024-02-29T16:30:00.000000002"]}}]}
  let schema = parse_table_schema(text).unwrap()
  let report = schema.validate("times", ["t"], [
    [earlier],
    [later],
    ["2024-02-29T16:30:00"],
    ["2024-02-29T16:30:00.000000003"],
    [earlier + "Z"],
  ])
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (3, "enum"),
    (3, "minimum"),
    (4, "enum"),
    (4, "maximum"),
    (5, "enum"),
    (5, "minimum"),
    (5, "maximum"),
  ])
  let pattern =
    #|{"fields":[{"name":"t","type":"datetime","format":"%d/%m/%y %H:%M",
    #|"constraints":{"minimum":"2006-11-21T16:30:00","maximum":"21/11/06 16:30","enum":["21/11/06 16:30"]}}]}
  let custom = parse_table_schema(pattern).unwrap()
  assert_true(custom.validate("times", ["t"], [["21/11/06 16:30"]]).valid())
  assert_true(
    parse_table_schema(pattern.replaced("16:30:00", "16:30:00Z")) is Err(_),
  )
  let wrong = { ..field("t", DateTime), temporal_minimum: Some(earlier), }
  assert_eq(
    validate_table("times", [wrong], ["t"], []).errors[0].code,
    "schema",
  )
}

///|
test "datetime bounds of different zone kinds contradict even on empty input" {
  let text =
    #|{"fields":[{"name":"t","type":"datetime","format":"any",
    #|"constraints":{"minimum":"2024-02-29T01:00:00","maximum":"2024-02-29T03:00:00"}}]}
  for time in ["01:00:00", "03:00:00"] {
    let errors = parse_table_schema(text.replaced(time, time + "Z")).unwrap_err()
    assert_true(errors.any(e => e.code == "descriptor" && e.field == "t"))
  }
  let unzoned = parse_table_schema(text).unwrap()
  let utc = parse_table_schema(text.replace_all(old=":00:00", new=":00:00Z")).unwrap()
  let rows = [["2024-02-29T02:00:00"], ["2024-02-29T04:00:00+02:00"]]
  assert_eq(
    utc.validate("times", ["t"], rows).errors.map(e => (e.row, e.code)),
    [(1, "minimum"), (1, "maximum")],
  )
  let changes = diff_table_schemas(unzoned, utc)
  assert_eq(changes.map(c => (c.rule, c.impact)), [
    ("minimum", "review"),
    ("maximum", "review"),
  ])
  for minimum in ["2024-02-29T01:00:00", "invalid"] {
    let wrong = { ..utc.fields[0], temporal_minimum: Some(minimum), }
    assert_eq(
      validate_table("times", [wrong], ["t"], []).errors[0].code,
      "schema",
    )
  }
}

///|
test "local and UTC datetime keys remain distinct across rows and resources" {
  let text =
    #|{"resources":[{"name":"calendar","path":"c.csv","schema":{"fields":[
    #|{"name":"t","type":"datetime","format":"%d/%m/%y %H:%M"}],"primaryKey":"t"}},
    #|{"name":"observations","path":"o.csv","schema":{"fields":[
    #|{"name":"t","type":"datetime","format":"any","constraints":{"unique":true}}],
    #|"foreignKeys":[{"fields":"t","reference":{"resource":"calendar","fields":"t"}}]}}]}
  let d = parse_descriptor(text).unwrap()
  let input : Array[InputTable] = [
    { name: "calendar", header: ["t"], rows: [["21/11/06 16:30"]], },
    {
      name: "observations",
      header: ["t"],
      rows: [["2006-11-21T16:30:00"], ["2006-11-21T16:30:00Z"]],
    },
  ]
  let report = validate_package(d, input)
  assert_eq(report.errors.map(e => (e.row, e.code)), [(2, "foreign-key")])
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"t","type":"datetime","format":"any","constraints":{"unique":true}}]}
    ),
  ).unwrap()
  let json = input_from_json(
    "t",
    (
      #|[["2006-11-21T16:30:00"],["2006-11-21T16:30:00Z"],["21st November 2006 4:30 pm"],["2006-11-21T17:30:00+01:00"]]
    ),
  ).unwrap()
  assert_eq(schema.validate_json("t", json).errors.map(e => (e.row, e.code)), [
    (3, "unique"),
    (4, "unique"),
  ])
}

///|
test "any clock and ordinal fields preserve typed keys and ISO offsets" {
  let descriptor =
    #|{"fields":[{"name":"day","type":"date"},{"name":"time","type":"time"},{"name":"observed","type":"date","format":"any"},{"name":"at","type":"time","format":"any"}],"primaryKey":["day","time"],"foreignKeys":[{"fields":["observed","at"],"reference":{"resource":"","fields":["day","time"]}}]}
  let schema = parse_table_schema(descriptor).unwrap()
  let rows = [
    ["1969-01-10", "03:00:00", "10th Jan 1969", "3:00 am"],
    ["1969-01-10", "15:00:00", "Jan 10th, 1969", "3 PM"],
    ["1969-01-10", "00:15:00+08:00", "10th Jan 1969", "00:00:00+07:45"],
    ["1969-01-10", "03:00:00Z", "10th Jan 1969", "11:00:00+08:00"],
    ["1969-01-11", "03:00:00", "11th Jan 1969", "3:00 pm"],
    ["1969-01-12", "03:00:00Z", "12th Jan 1969", "3 am"],
  ]
  let report = schema.validate(
    "events",
    ["day", "time", "observed", "at"],
    rows,
  )
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (5, "foreign-key"),
    (6, "foreign-key"),
  ])
}

///|
test "unsupported type and format combinations fail explicitly" {
  assert_true(normalize_temporal_format("year", "2024", "any") is Err(_))
  assert_true(normalize_temporal_format("date", "2024-01-01", "%b") is Err(_))
  assert_true(
    normalize_temporal_format("duration", "2024-01-01", "default") is Err(_),
  )
  assert_eq(normalize_temporal_format("year", "2024", "default"), Ok("2024"))
  assert_eq(
    normalize_temporal_format("yearmonth", "2024-01", "default"),
    Ok("2024-01"),
  )
}

///|
test "calendar names, ordinal dates, week dates and locale time formats normalize" {
  for
    (kind, raw, format, expected) in [
      ("date", "29 Feb 2024", "%d %b %Y", "2024-02-29"),
      ("date", "THURSDAY, February 29, 2024", "%A, %B %d, %Y", "2024-02-29"),
      ("date", "2024-060", "%Y-%j", "2024-02-29"),
      ("date", "2024-366", "%Y-%j", "2024-12-31"),
      ("date", "2023-366", "%Y-%j", "2024-01-01"),
      (
        "datetime", "2023-366 00:15+0100", "%Y-%j %H:%M%z", "2023-12-31T23:15:00Z",
      ),
      ("date", "2020-W53-7", "%G-W%V-%u", "2021-01-03"),
      ("date", "2024 00 1", "%Y %U %w", "2024-01-01"),
      ("date", "2024 01 1", "%Y %W %w", "2024-01-01"),
      ("date", "2024 00 1", "%Y %W %w", "2024-01-01"),
      ("date", "2023 00 1", "%Y %W %w", "2022-12-26"),
      ("date", "2024 53 3", "%Y %W %w", "2025-01-01"),
      ("date", "2024 00 0", "%Y %U %w", "2023-12-31"),
      ("date", "2023 53 1", "%Y %U %w", "2024-01-01"),
      (
        "datetime", "2024 53 3 12:00+0000", "%Y %W %w %H:%M%z", "2025-01-01T12:00:00Z",
      ),
      ("date", "2024-2-9", "%F", "2024-02-09"),
      ("date", "02/29/24", "%x", "2024-02-29"),
      ("time", "7:05 PM", "%I:%M %p", "19:05:00"),
      ("time", "12:05:18 AM", "%r", "00:05:18"),
      (
        "datetime", "Thu Feb  29 12:01:02 2024 GMT", "%c %Z", "2024-02-29T12:01:02Z",
      ),
    ] {
    assert_eq(normalize_temporal_format(kind, raw, format), Ok(expected))
  }
  for
    (kind, raw, format) in [
      ("date", "29 Feb 2023", "%d %b %Y"),
      ("date", "2024-367", "%Y-%j"),
      ("date", "2024-000", "%Y-%j"),
      ("date", "9999-366", "%Y-%j"),
      ("date", "2021-W53-1", "%G-W%V-%u"),
      ("date", "2020-W01-0", "%G-W%V-%u"),
      ("date", "2024 54 1", "%Y %W %w"),
      ("date", "0001 00 0", "%Y %U %w"),
      ("date", "9999 53 1", "%Y %W %w"),
      ("date", "2020-W01-1", "%Y-W%V-%u"),
      ("time", "13:05 PM", "%I:%M %p"),
      ("time", "12:05 ME", "%I:%M %p"),
      ("datetime", "2024-02-29 12:05 EST", "%F %R %Z"),
    ] {
    assert_true(normalize_temporal_format(kind, raw, format) is Err(_))
  }
}

///|
test "explicit ordinal resolves redundant, partial and contradictory calendar fields" {
  for
    (raw, format, expected) in [
      ("2024-02-29 (060)", "%Y-%m-%d (%j)", "2024-02-29"),
      ("2024-03-01 (060)", "%Y-%m-%d (%j)", "2024-02-29"),
      ("2023-02-29 (060)", "%Y-%m-%d (%j)", "2023-03-01"),
      ("2023-12-31 (366)", "%Y-%m-%d (%j)", "2024-01-01"),
      ("060 24年02月", "%j %y年%m月", "2024-02-29"),
      ("2024 30 60", "%Y %d %j", "2024-02-29"),
      ("20240229060", "%Y%m%d%j", "2024-02-29"),
      ("Feb 060", "%b %j", "1900-03-01"),
      ("29 060", "%d %j", "1900-03-01"),
      ("02-29 (061)", "%m-%d (%j)", "1900-03-01"),
      ("02-28 (366)", "%m-%d (%j)", "1901-01-01"),
      ("1900-02-29 060", "%Y-%m-%d %j", "1900-03-01"),
      ("2024-02-29 060 11 5", "%Y-%m-%d %j %U %w", "2024-02-29"),
      ("2024-02-29 11 5", "%Y-%m-%d %U %w", "2024-03-22"),
      ("2024-02-29 11", "%Y-%m-%d %W", "2024-02-29"),
      ("11 5", "%U %w", "1900-03-23"),
      ("2024-02-29 2025-W11-5", "%Y-%m-%d %G-W%V-%u", "2025-03-14"),
    ] {
    assert_eq(normalize_temporal_format("date", raw, format), Ok(expected))
  }
  assert_eq(
    normalize_temporal_format(
      "datetime", "2023-12-31 (366) 00:15+0100", "%Y-%m-%d (%j) %H:%M%z",
    ),
    Ok("2023-12-31T23:15:00Z"),
  )
}

///|
test "an ordinal cannot relax field ranges, defaults or ISO week requirements" {
  for
    raw in [
      "2024-02-29 (000)", "2024-02-29 (367)", "0000-02-29 (060)", "9999-12-31 (366)",
      "2024-13-01 (060)", "2024-01-32 (060)",
    ] {
    assert_true(
      normalize_temporal_format("date", raw, "%Y-%m-%d (%j)") is Err(_),
    )
  }
  for
    (raw, format) in [
      ("2023-02-29", "default"),
      ("2023-02-29", "%Y-%m-%d"),
      ("02-29 (060)", "%m-%d (%j)"),
      ("2024 060 54 1", "%Y %j %U %w"),
      ("2024-02-29 2021-W53-1", "%Y-%m-%d %G-W%V-%u"),
    ] {
    assert_true(normalize_temporal_format("date", raw, format) is Err(_))
  }
  for format in ["%G-W%V-%u %j", "%G-W%V-%u %W", "%Y-%m %V", "%j %j", "%U"] {
    assert_false(supports_temporal_format("date", format))
  }
  assert_false(supports_temporal_format("time", "%H:%M %j"))
}

///|
test "ordinal date and datetime foreign keys compare the resolved day and instant" {
  let descriptor =
    #|{"fields":[{"name":"day","type":"date"},{"name":"time","type":"datetime"},{"name":"observed","type":"date","format":"%Y-%m-%d (%j)"},{"name":"at","type":"datetime","format":"%Y-%m-%d (%j) %H:%M%z"}],"primaryKey":["day","time"],"foreignKeys":[{"fields":["observed","at"],"reference":{"resource":"","fields":["day","time"]}}]}
  let schema = parse_table_schema(descriptor).unwrap()
  let header = ["day", "time", "observed", "at"]
  for
    (day, time, valid) in [
      ("2024-02-29", "2023-12-31T23:15:00Z", true),
      ("2024-03-01", "2023-12-31T23:15:00Z", false),
      ("2024-02-29", "2023-12-31T23:15:00.000001Z", false),
    ] {
    let report = schema.validate("events", header, [
      [day, time, "2024-03-01 (060)", "2023-12-31 (366) 00:15+0100"],
    ])
    assert_eq(
      report.errors.map(e => e.code),
      if valid {
        []
      } else {
        ["foreign-key"]
      },
    )
  }
}

///|
test "custom UTC offsets preserve seconds, microseconds and calendar rollover" {
  let format = "%Y-%m-%dT%H:%M:%S%z"
  for
    (raw, expected) in [
      ("2024-11-26T12:00:00+01:02:03", "2024-11-26T10:57:57Z"),
      ("2024-11-26T12:00:00+010203", "2024-11-26T10:57:57Z"),
      ("2024-03-01T00:00:00+00:00:00.000001", "2024-02-29T23:59:59.999999Z"),
      ("2024-12-31T23:59:59-000001.9", "2025-01-01T00:00:00.9Z"),
    ] {
    assert_eq(normalize_temporal_format("datetime", raw, format), Ok(expected))
  }
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-11-26T12:00:00.25-00:00:00.999999", "%Y-%m-%dT%H:%M:%S.%f%z",
    ),
    Ok("2024-11-26T12:00:01.249999Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime",
      "2024-11-26T12:00:00+0100123",
      format + "123",
    ),
    Ok("2024-11-26T11:00:00Z"),
  )
  for
    offset in [
      "+00:00:60", "+01:0203", "+0102:03", "+00:00:00.1234567", "+00:00:00.", "+24:00:00",
      "+01:02:9", "+01:02.5",
    ] {
    assert_true(
      normalize_temporal_format(
        "datetime",
        "2024-11-26T12:00:00" + offset,
        format,
      )
      is Err(_),
    )
  }
}

///|
test "fractional UTC offsets use the same logical instant for bounds and uniqueness" {
  let descriptor =
    #|{"fields":[{"name":"when","type":"datetime","format":"%Y-%m-%dT%H:%M:%S.%f%z","constraints":{"minimum":"2024-03-01T00:00:00.000001Z","unique":true}}]}
  let schema = parse_table_schema(descriptor).unwrap()
  let report = validate_table("times", schema.fields, ["when"], [
    ["2024-03-01T01:02:03.200001+01:02:03.2"],
    ["2024-03-01T00:00:00.000001Z"],
    ["2024-03-01T00:00:00.000001+00:00:00.000001"],
  ])
  assert_eq(report.errors.map(error => (error.row, error.code)), [
    (2, "unique"),
    (3, "minimum"),
  ])
}

///|
test "fractional digits leave space for a literal, calendar or offset suffix" {
  assert_eq(
    normalize_temporal_format("time", "12:34:56.10", "%H:%M:%S.%f0"),
    Ok("12:34:56.1"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "12:34:56.120240229", "%H:%M:%S.%f%Y%m%d",
    ),
    Ok("2402-02-09T12:34:56.12"),
  )
  assert_eq(
    normalize_temporal_format("time", "12:34:56.0001200", "%H:%M:%S.%f0"),
    Ok("12:34:56.00012"),
  )
  assert_true(
    normalize_temporal_format("time", "12:34:56.0", "%H:%M:%S.%f0") is Err(_),
  )
  assert_true(
    normalize_temporal_format("time", "12:34:56.12345670", "%H:%M:%S.%f0")
    is Err(_),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-02-29T00:00:00+000000.10", "%Y-%m-%dT%H:%M:%S%z0",
    ),
    Ok("2024-02-28T23:59:59.9Z"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024-02-29T00:00:00+00:00:00.12", "%Y-%m-%dT%H:%M:%S%z.12",
    ),
    Ok("2024-02-29T00:00:00Z"),
  )
}

///|
test "explicit patterns use missing components, Unicode decimal positions and ASCII literal case" {
  for
    (kind, raw, pattern, expected) in [
      ("date", "DEC", "%b", "1900-12-01"),
      ("date", "2/28", "%m/%d", "1900-02-28"),
      (
        "date", "𝟚𝟘𝟚𝟜年02月2９日", "%Y年%m月%d日", "2024-02-29",
      ),
      (
        "datetime", "aT ٢٠٢٤年02月", "At %Y年%m月", "2024-02-01T00:00:00",
      ),
      ("datetime", "12", "%I", "1900-01-01T00:00:00"),
      ("time", "٥:0７", "%M:%S", "00:05:07"),
      ("time", "11", "%I", "11:00:00"),
    ] {
    assert_eq(normalize_temporal_format(kind, raw, pattern), Ok(expected))
  }
  for
    (kind, raw, pattern) in [
      ("date", "2/29", "%m/%d"),
      ("date", "2024/０２/29", "%Y/%m/%d"),
      ("date", "2024/02/0９", "%Y/%m/%d"),
      ("date", "𝟚𝟘𝟚𝟜/2/29", "default"),
      ("date", "²024", "%Y"),
      ("date", "0000", "%Y"),
      ("time", "13", "%I"),
      ("time", "00:59:60", "%H:%M:%S"),
      ("time", "12:00:00+08:60", "default"),
    ] {
    assert_true(normalize_temporal_format(kind, raw, pattern) is Err(_))
  }
}

///|
test "normalized aware times keep their day displacement and exact offset microseconds" {
  let pattern = "%H:%M:%S.%f%z"
  let a = normalize_temporal_format(
    "time", "00:00:00.0+00:00:00.000001", pattern,
  ).unwrap()
  let b = normalize_temporal_format(
    "time", "23:59:59.999999-00:00:00.000001", pattern,
  ).unwrap()
  assert_eq(a, "00:00:00+00:00:00.000001")
  assert_eq(b, "23:59:59.999999-00:00:00.000001")
  assert_eq(
    normalize_temporal_format("time", "00:00:01.0+00:00:01.000001", pattern),
    Ok(a),
  )
  assert_eq(
    normalize_temporal_format("time", "23:59:58.0-00:00:02", pattern),
    Ok(b),
  )
  assert_eq(
    normalize_temporal_format(
      "time", "23:59:59.999999-23:59:59.999999", pattern,
    ),
    Ok("23:59:59.999999-23:59:59.999999"),
  )
  assert_eq(
    normalize_temporal_format("time", "00:00:00.0+23:59:59.999999", pattern),
    Ok("00:00:00+23:59:59.999999"),
  )
  assert_eq(temporal_order("time", a, "00:00:00Z"), Some(-1))
  assert_eq(temporal_order("time", b, "23:59:59.999999Z"), Some(1))
  assert_eq(temporal_order("time", "00:00:00", "00:00:00Z"), None)
  assert_false(is_canonical_temporal("time", "00:00:00Zjunk"))
  for
    (raw, expected) in [
      ("12:00:00+𝟘𝟙:0٠:0７.𝟠", "10:59:52.2Z"),
      ("12:00:00+٠١:0٠", "11:00:00Z"),
      ("01:00:00+01:00", "00:00:00Z"),
    ] {
    assert_eq(
      normalize_temporal_format("time", raw, "%H:%M:%S%z"),
      Ok(expected),
    )
  }
}

///|
test "custom time bounds can also use canonical offset time strings" {
  let descriptor =
    #|{"fields":[{"name":"t","type":"time","format":"%H时%M分%z","constraints":{"minimum":"00:00:00Z"}}]}
  let schema = parse_table_schema(descriptor).unwrap()
  let result = validate_table("clocks", schema.fields, ["t"], [
    ["00时15分+01:00"],
    ["01时00分+01:00"],
  ])
  assert_eq(result.errors.map(error => (error.row, error.code)), [
    (1, "minimum"),
  ])
  for
    (fmt, minimum) in [
      ("any", "00:00:00Z!"),
      ("%H%%z", "00:00:00Z"),
      ("%H时%M分%z", "00:00:00"),
    ] {
    let descriptor = "{\"fields\":[{\"name\":\"t\",\"type\":\"time\",\"format\":\"" +
      fmt +
      "\",\"constraints\":{\"minimum\":\"" +
      minimum +
      "\"}}]}"
    assert_true(parse_table_schema(descriptor) is Err(_))
  }
}

///|
test "microseconds can precede the hour or stand alone under strptime" {
  assert_eq(normalize_temporal_format("time", "4", "%f"), Ok("00:00:00.4"))
  assert_eq(
    normalize_temporal_format("time", "03:21.5", "%H:%M.%f"),
    Ok("03:21:00.5"),
  )
  assert_eq(
    normalize_temporal_format("time", "12345613:45:01", "%f%H:%M:%S"),
    Ok("13:45:01.123456"),
  )
  assert_eq(
    normalize_temporal_format(
      "datetime", "2024年02月29日_123_003020+0800", "%Y年%m月%d日_%f_%H%M%S%z",
    ),
    Ok("2024-02-28T16:30:20.123Z"),
  )
  assert_true(normalize_temporal_format("time", "1234567", "%f") is Err(_))
  assert_true(normalize_temporal_format("time", "00:01.", "%H:%M.%f") is Err(_))
  assert_true(
    normalize_temporal_format("datetime", "20230229-01", "%Y%m%d-%f") is Err(_),
  )
}
