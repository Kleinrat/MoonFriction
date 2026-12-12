///|
/// Store a signed word in four bytes on every backend. This also avoids
/// boxed/64-bit JS array slots for 32-bit metadata. All accesses are checked.
priv struct LookupWords(FixedArray[Byte])

///|
fn LookupWords::new(count : Int32, initial : Byte) -> LookupWords {
  LookupWords(FixedArray::make(count * 4, initial))
}

///|
fn LookupWords::length(self : LookupWords) -> Int32 {
  self.0.length() / 4
}

///|
#alias("_[_]")
fn LookupWords::get(self : LookupWords, i : Int32) -> Int32 {
  let j = 4 * i
  let bytes = self.0
  bytes[j].to_int() |
  (bytes[j + 1].to_int() << 8) |
  (bytes[j + 2].to_int() << 16) |
  (bytes[j + 3].to_int() << 24)
}

///|
#alias("_[_]=_")
fn LookupWords::set(self : LookupWords, i : Int32, value : Int32) -> Unit {
  let j = 4 * i
  let bytes = self.0
  bytes[j] = value.to_byte()
  bytes[j + 1] = (value >> 8).to_byte()
  bytes[j + 2] = (value >> 16).to_byte()
  bytes[j + 3] = (value >> 24).to_byte()
}

///|
/// Rows stay in fixed pages when the bucket table grows. The page width is
/// chosen on the first insertion so a very wide tuple cannot force a huge
/// initial allocation. Only pages with duplicate keys need second spans.
priv struct LookupPage {
  links : LookupWords
  hashes : LookupWords
  parts : FixedArray[String]
  starts : LookupWords
  ends : LookupWords
  mut second : FixedArray[(Int32, Int32)?]?
}

///|
/// Append-only hash index. Chain links and bucket heads are row ordinals.
/// Once probing begins no more master rows can be added. A negative first
/// line then marks a used key (physical lines are strictly positive).
priv struct LookupIndex {
  mut heads : LookupWords
  pages : Array[LookupPage]
  mut capacity : Int32
  mut size : Int32
  originals : Map[Int32, Array[String]]
}

///|
fn LookupIndex::new() -> LookupIndex {
  {
    heads: LookupWords::new(16, 255),
    pages: [],
    capacity: 1,
    size: 0,
    originals: Map([]),
  }
}

///|
fn LookupIndex::find(
  self : LookupIndex,
  key : Array[String],
  hash : Int32,
) -> Int32 {
  let mut i = self.heads[hash & (self.heads.length() - 1)]
  while i >= 0 {
    let page = self.pages[i / self.capacity]
    let row = i % self.capacity
    if page.hashes[row] == hash {
      // A hash is only a filter. Check each component even on a full collision.
      let base = row * key.length()
      for j, value in key {
        if value != page.parts[base + j] {
          break
        }
      } nobreak {
        return i
      }
    }
    i = page.links[row]
  }
  -1
}

///|
fn LookupIndex::insert(
  self : LookupIndex,
  key : Array[String],
  hash : Int32,
  start : Int32,
  end : Int32,
) -> Unit {
  let slot = self.size
  if slot == 0 {
    self.capacity = (4096 / key.length()).clamp(min=1, max=1024)
  }
  let cap = self.capacity
  if slot == self.heads.length() && slot < 268435456 {
    let grown : LookupWords = LookupWords::new(slot * 2, 255)
    for i in 0..<slot {
      let page = self.pages[i / cap]
      let row = i % cap
      let bucket = page.hashes[row] & (grown.length() - 1)
      page.links[row] = grown[bucket]
      grown[bucket] = i
    }
    self.heads = grown
  }
  let row = slot % cap
  if row == 0 {
    self.pages.push({
      links: LookupWords::new(cap, 255),
      hashes: LookupWords::new(cap, 0),
      parts: FixedArray::make(cap * key.length(), ""),
      starts: LookupWords::new(cap, 0),
      ends: LookupWords::new(cap, 0),
      second: None,
    })
  }
  let page = self.pages[slot / cap]
  let bucket = hash & (self.heads.length() - 1)
  page.links[row] = self.heads[bucket]
  self.heads[bucket] = slot
  page.hashes[row] = hash
  let base = row * key.length()
  for j, value in key {
    page.parts[base + j] = value
  }
  page.starts[row] = start
  page.ends[row] = end
  self.size += 1
}

///|
fn LookupIndex::raw(
  self : LookupIndex,
  slot : Int32,
  width : Int32,
) -> Array[String] {
  if self.originals.get(slot) is Some(original) {
    return original
  }
  let page = self.pages[slot / self.capacity]
  let base = slot % self.capacity * width
  Array::makei(width, j => page.parts[base + j])
}
