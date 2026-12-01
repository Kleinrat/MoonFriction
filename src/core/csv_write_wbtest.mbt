///|
test "canonical writer distinguishes no record, one empty cell and multiple empty cells" {
  assert_eq(encode_csv_record([]), "")
  assert_eq(encode_csv_record([""]), "\"\"\r\n")
  assert_eq(encode_csv_record(["", ""]), ",\r\n")
}

///|
test "canonical writer preserves source tokens and quotes a leading literal BOM" {
  let values = [
    "\uFEFF001", "001", " 12 ", "N/A", "a, b", "a\"b", "c\r\nd", "e\nf", "g\rh",
    "云🙂",
  ]
  let encoded = encode_csv_record(values)
  assert_eq(
    encoded, "\"\uFEFF001\",001, 12 ,N/A,\"a, b\",\"a\"\"b\",\"c\r\nd\",\"e\nf\",\"g\rh\",云🙂\r\n",
  )
  assert_eq(input_from_csv("r", encoded).unwrap().header, values)
}
