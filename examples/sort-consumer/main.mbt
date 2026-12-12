///|
/// A source delivered a block of length-delimited product IDs. Keep the
/// original spelling, duplicates, and embedded punctuation when reordering.
fn main {
  let products = ["仓库🌊", "A10", "A1", "A10", "A,2"]
  let ends = []
  let block = StringBuilder()
  let mut offset = 0
  for id in products {
    block.write_string(id)
    offset += id.length()
    ends.push(offset)
  }
  @core.sort_external_block(block.to_string(), ends.length(), i => ends[i], record => {
    println(record)
  }).unwrap()
}
