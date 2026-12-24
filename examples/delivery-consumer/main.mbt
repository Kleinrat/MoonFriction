///|
/// For this JavaScript consumer only. The library accepts a host callback.
extern "js" fn sha(text : String) -> String =
  #| text => process.getBuiltinModule("node:crypto").createHash("sha256").update(text, "utf8").digest("hex")

///|
/// Content digests come from the offline airport extracts. The receiver
/// checks both the old receipt and the two entries, even though only the
/// airports file changed size. In a service, supply a trusted old receipt.
fn main {
  let previous = [
    (
      "runways.csv", "0be40752dc16e1620ef841953824be56d9ded0181780c05bb5dd2fede2bbfd2c",
    ),
    (
      "airports.csv", "b314222aa866a1d273304a23780c60c8d1053d85ba7a2a56ca618437081963b1",
    ),
  ]
  let tree = @core.ShardTree::new(previous, sha).unwrap()
  let approved = "d93d5ae10a2ccfd8598e6f3b856f966b01deea50bcd865c2a4fb36bf18f6b14a"
  let changes = [
    (
      "airports.csv", "f6c29177fafb527bf56c8d5b5bd03a50b1d1af4810965a06d704c4a2c726a346",
    ),
    (
      "runways.csv", "6fd54ef1a178908a041538ebad6aaf90f1f5ae74778d3363a23796f012199990",
    ),
  ]
  let next = tree.apply(approved, changes).unwrap()
  let slot = tree.index_of("runways.csv").unwrap()
  let (name, digest) = tree.entry_at(slot).unwrap()
  let proof = tree.proof(name).unwrap()
  println("revised files: " + next.changed.to_string())
  println(
    "verified: " + proof.verify(name, digest, next.receipt, sha).to_string(),
  )
  println(
    "old receipt accepted: " +
    proof.verify(name, digest, approved, sha).to_string(),
  )
  println(next.receipt)
}
