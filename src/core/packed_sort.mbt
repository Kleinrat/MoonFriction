///|
/// Sort spans in one UTF-16 block without holding a heap string per event.
/// Each exclusive end offset is relative to the start of the block. Invalid
/// partitions produce no output. Equal records use their original input order.
pub fn sort_external_block(
  block : String,
  count : Int32,
  end_at : (Int32) -> Int32,
  write : (String) -> Unit,
) -> Result[Unit, String] {
  guard count >= 0 && count <= block.length() else {
    return Err("Invalid external record count")
  }
  let offsets = FixedArray::make(count + 1, 0)
  for i in 0..<count {
    let next = end_at(i)
    guard next > offsets[i] && next <= block.length() else {
      return Err("Invalid external record span")
    }
    // Slicing at a surrogate pair would lose the scalar at both boundaries.
    if next < block.length() &&
      block.code_unit_at(next - 1).is_leading_surrogate() &&
      block.code_unit_at(next).is_trailing_surrogate() {
      return Err("External record splits a UTF-16 surrogate pair")
    }
    offsets[i + 1] = next
  }
  guard offsets[count] == block.length() else {
    return Err("Incomplete external sort block")
  }
  let ids = FixedArray::makei(count, i => i)
  ids.sort_by((i, j) => {
    let mut a = offsets[i]
    let mut b = offsets[j]
    let x = offsets[i + 1]
    let y = offsets[j + 1]
    while a < x && b < y {
      let delta = block.code_unit_at(a).to_int() -
        block.code_unit_at(b).to_int()
      if delta != 0 {
        return delta
      }
      a += 1
      b += 1
    }
    let remaining = x - a - (y - b)
    if remaining != 0 {
      remaining
    } else {
      i - j
    }
  })
  for id in ids {
    write(block[offsets[id]:offsets[id + 1]].to_owned())
  }
  Ok(())
}
