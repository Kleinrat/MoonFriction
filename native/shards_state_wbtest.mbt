///|
/// The public CLI also checks real paths and trust. Keep these cases at the
/// decoder boundary so they can exercise arbitrary JSON and long names.
fn state_sample(pairs : String) -> Bytes {
  @utf8.encode(
    "{\"format\":\"MFD1-json-v1\",\"revision\":1,\"files\":[" + pairs + "]}\n",
  )
}

///|
test "MFD1 recognizes structural delimiters, not punctuation inside names" {
  let hash = "0123456789abcdef".repeat(4)
  let prefix = "[\"A\",\"\{hash}\"],"
  let name = "],["
  // First path byte may be on either side of the old 64 KiB search point.
  for at in [65534, 65535, 65536, 65537] {
    let gap = " ".repeat(at - prefix.length() - 1)
    let text = prefix + gap + "[\"\{name}\",\"\{hash}\"],[\"z\",\"\{hash}\"]"
    let data = state_sample(text)
    let state = decode_state(data, "state.json")
    assert_eq(state.files, [("A", hash), (name, hash), ("z", hash)])
  }
}

///|
test "MFD1 same data at the two sides of the size gate" {
  let hash = "f".repeat(64)
  let pair = "[\"a\",\"\{hash}\"]"
  let padding = " ".repeat(65536 - state_sample(pair).length())
  let compact = state_sample(padding + pair)
  let spaced = state_sample(padding + " " + pair)
  assert_eq(compact.length(), 65536)
  assert_eq(spaced.length(), 65537)
  let expected = [("a", hash)]
  assert_eq(decode_state(compact, "state.json").files, expected)
  assert_eq(decode_state(spaced, "state.json").files, expected)
}

///|
test "MFD1 mixed escaped and plain batches agree with strict JSON" {
  let hash = "b".repeat(64)
  let pairs = StringBuilder()
  for i in 0..<2200 {
    if i > 0 {
      pairs.write_char(',')
    }
    let name = match i {
      3 => "甲\\\"],[\\\""
      70 => "\\ud83d\\udca1"
      930 => "\\uFEFFabc"
      2001 => "\uFEFFabc"
      _ => "站点/\{i}.csv"
    }
    pairs.write_string("[\"\{name}\",\"\{hash}\"]")
  }
  let data = state_sample(pairs.to_string())
  let expected = parse_state(decode(data, "state.json"), "state.json")
  let state = decode_state(data, "state.json")
  assert_eq(state.files, expected.files)
  assert_eq(state.files[70].0, "💡")
  assert_eq(state.files[930].0, "\uFEFFabc")
  assert_eq(state.files[2001].0, "\uFEFFabc")
}

///|
test "MFD1 enforces the entry limit on both compact and escaped paths" {
  let hash = "0".repeat(64)
  let pair = "[\"a\",\"\{hash}\"]"
  let prefix = (pair + ",").repeat(100000)
  for extra in [pair, "[\"\\u0061\",\"\{hash}\"]"] {
    let diagnostic = try {
      ignore(decode_state(state_sample(prefix + extra), "state.json"))
      "accepted"
    } catch {
      Invalid(reason) => reason
      error => error.to_string()
    }
    assert_true(diagnostic.contains("At most 100000"))
  }
}

///|
test "MFD1 validates untouched names even when updating just one file" {
  let hash = "b".repeat(64)
  for
    name in [
      "", ".", "a/.", "a//b", "a/../b", ".folder/a", "a/.b/c", "/b", "b/", "https://x",
      "a\\b", "a\u0000b", "a\tb", "a\u007fb",
    ] {
    let rejected = try {
      ignore(load_tree([("A", hash), (name, hash)], 1))
      false
    } catch {
      Invalid(_) => true
    }
    assert_true(rejected)
  }
  let valid = [("A", hash), ("dir/.note", hash), ("站点/🚍", hash)]
  assert_eq(load_tree(valid, 1).entries(), valid)
}
