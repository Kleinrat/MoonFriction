///|
/// Assign a whole equality class to one bucket. Never hash file positions,
/// reference/probe roles or rule suffixes. Collisions only share a sort:
/// the cursor compares the complete typed tuple within that sort.
fn key_bucket(line : String, mask : Int32) -> Int32 {
  if mask == 0 {
    return 0
  }
  let mut bucket = 0
  for i in 0..<line.length() {
    let c = line.code_unit_at(i).to_int()
    if c == 9 {
      break
    }
    bucket = (bucket * 31 + c) & mask
  }
  bucket
}

///|
priv struct RunSpace {
  mut disk : Int64
  mut peak : Int64
}

///|
priv struct PartitionSort {
  buckets : Array[NativeSort]
  space : RunSpace
  budget : Int32
  journal : Journal
}

///|
fn PartitionSort::new(
  root : String,
  flags : ValidationFlags,
  journal : Journal,
) -> PartitionSort {
  let space = journal.space
  let share = flags.budget / flags.partitions
  let buckets = Array::makei(flags.partitions, i => {
    NativeSort::new(root, share, space, i)
  })
  { space, buckets, budget: flags.budget, journal, }
}

///|
fn PartitionSort::add(self : PartitionSort, line : String) -> Unit {
  self.buckets[key_bucket(line, self.buckets.length() - 1)].add(line)
}

///|
async fn PartitionSort::flush(self : PartitionSort) -> Unit {
  if self.journal.ready() {
    self.journal.drain()
  }
  for bucket in self.buckets {
    if bucket.overflow || bucket.charged >= bucket.budget {
      bucket.flush()
    }
  }
}

///|
async fn PartitionSort::finish(
  self : PartitionSort,
  findings : Findings,
) -> Json {
  let mut runs = 0
  let mut merges = 0
  for bucket in self.buckets {
    let cursor = @core.ExternalKeyCursor::new()
    bucket.finish(
      line => {
        cursor.feed(line, (id, here, prior) => findings.key(id, here, prior))
      },
      self.journal,
    )
    runs += bucket.runs
    merges += bucket.merges
  }
  self.journal.drain()
  {
    "runs": runs,
    "merges": merges,
    "partitions": self.buckets.length(),
    "peakTempBytes": Json::number(self.space.peak.to_double()),
    "sortBufferBytes": self.budget,
    "journalBytes": Json::number(self.journal.writer.size.to_double()),
  }
}
