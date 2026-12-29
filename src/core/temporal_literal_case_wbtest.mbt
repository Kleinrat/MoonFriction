///|
test "date literals ignore case without changing the leap day" {
  for
    (pattern, raw) in [
      ("%Y-Été-%m-%d", "2024-été-02-29"),
      ("%Y ГОД %m %d", "2024 год 02 29"),
      ("%Y.ß.%m.%d", "2024.ẞ.02.29"),
      ("%d Ö %Y %m", "29 ö 2024 02"),
    ] {
    assert_eq(normalize_temporal_format("date", raw, pattern), Ok("2024-02-29"))
  }
  for
    (pattern, raw) in [
      ("%Y ГОД %m %d", "2023 год 02 29"),
      ("%Y-Été-%m-%d", "2024-Ete-02-29"),
      ("%Y-Été-%m-%d", "2024-èté-02-29"),
      ("%Y-Été-%m-%d", "2024-e\u0301té-02-29"),
      ("%Y.ß.%m.%d", "2024.SS.02.29"),
      ("%d Ö %Y %m", "29 о 2024 02"),
    ] {
    assert_true(normalize_temporal_format("date", raw, pattern) is Err(_))
  }
}

///|
test "strptime literal case uses one Unicode scalar in either direction" {
  for
    (left, right) in [
      ("İıIi", "iIıİ"),
      ("Σς", "σΣ"),
      ("µKſ", "Μks"),
      ("Ꭰ", "ꭰ"),
      ("ﬅ", "ﬆ"),
      ("𐐀📅𞤀", "𐐨📅𞤢"),
    ] {
    for (pattern, raw) in [(left, right), (right, left)] {
      assert_eq(
        normalize_temporal_format(
          "time",
          "23" + raw + "45",
          "%H" + pattern + "%M",
        ),
        Ok("23:45:00"),
      )
    }
  }
  assert_eq(
    normalize_temporal_format("datetime", "𐐨2024É11%", "𐐀%Yé%H%%"),
    Ok("2024-01-01T11:00:00"),
  )
  for raw in ["23𐐩45", "23𐐨𐐨45", "23📅45", "2345"] {
    assert_true(normalize_temporal_format("time", raw, "%H𐐀%M") is Err(_))
  }
}
