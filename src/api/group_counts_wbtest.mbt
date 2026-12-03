///|
test "projected counts match the general CSV scanner at every Unicode split" {
  let header = "note,trip_id,dir\r\n"
  let rows = [
    "unused,001,东\nunused,1,西\rplain,001,东\r\n", "😀,🚍,西\r\n\u{FEFF},1,东",
    ",001,东\n,,东\n", "ok,T1,\n", "ok,T1\n", "ok,T1,西,extra\n", "ok,T1,西,ex\"tra\r\n",
    "bad\"quote,T1,西\n", "\"ok\"trailing,T1,西\n", "\"an unused\r\nfield with,\"\"quotes\"\"\",001,西\r\n",
    "\"before\rfield\",\"T\r\n1\",\"西\"\rok,T2,西\n", "ok,T1,西\r\n\r\nok,T2,东\r",
    "unused,T1,\"unterminated", "\"\"\"头\"\"\",\"x,\"\"y\"\"\",\"\"\"\"\r\n", "\"one\r\n\r\ntwo\rthree\nfour\",001,\"north\"\r\n",
    "\"line\none\",T1,东\r\n\"line\r\ntwo\"oops,T2,西", "\"\",T1,\"\"\r\n\"final\",T2,\"no newline\"",
    "unused,T1,\"bare\"x\n", "\"a\",T1,东,\"extra\r\nvalue\"",
  ]
  for keys in ["[\"trip_id\"]", "[\"dir\",\"trip_id\"]", "[\"note\"]"] {
    let empty = open_group_count_csv("empty", keys)
    assert_true(empty.push_csv_chars(header[:]))
    ignore(finish_csv_stream(empty))
    for row in rows {
      let csv = header + "good,first,西\r\n" + row
      for cut in 0..<=csv.length() {
        guard csv.get_view(end=cut) is Some(left) else { continue }
        let parts = [left.to_owned(), csv.exact_view(start=cut).to_owned()]
        let projected = open_group_count_csv("input", keys)
        let general = open_group_count_csv("input", keys)
        for part in parts {
          let consumed = push_csv_chunk(projected, part)
          assert_eq(consumed, general.push_csv_chars(part[:]))
          if !consumed {
            break
          }
        }
        assert_eq(finish_csv_stream(projected), finish_csv_stream(general))
        assert_eq(
          compare_group_count_streams(empty, projected, 1, 0),
          compare_group_count_streams(empty, general, 1, 0),
        )
      }
    }
  }
}
