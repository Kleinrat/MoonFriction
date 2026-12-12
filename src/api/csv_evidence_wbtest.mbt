///|
test "the evidence JSON bridge rejects ignored approval flags" {
  let before = open_lookup_csv("old", "key,id\nA,1")
  let after = open_lookup_csv("new", "key,id\nB,1")
  let raw = csv_evidence_json(
    before,
    after,
    before,
    after,
    (
      #|{"keys":["key"],"identity":["id"],"child_keys":[],"references":[],"approvals":[
      #|{"kind":"rekey","identity":["1"],"before":["A"],"after":["B"],"ticket":"R","approved":false}]}
    ),
  )
  assert_true(raw.contains("Unexpected CSV evidence or approval field"))
}
