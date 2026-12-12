///|
fn DeliveryEvidence::detached(self : DeliveryEvidence) -> DeliveryEvidence {
  {
    ..self,
    key: self.key.copy(),
    group: self.group.copy(),
    target: self.target.copy(),
    volume: self.volume.map(v => { ..v, group: v.group.copy(), }),
  }
}

///|
fn delivery_issue(
  kind : String,
  point : DeliveryPoint,
  key~ : Array[String] = [],
  group~ : Array[String] = [],
  target~ : Array[String] = [],
  volume? : VolumeFinding,
) -> DeliveryEvidence {
  {
    kind,
    transition: "opened",
    key,
    group,
    target,
    volume,
    first_seen: point,
    previous: None,
  }
}

///|
fn DeliveryMonitor::update_evidence(
  self : DeliveryMonitor,
  touched : Map[Array[String], Bool],
  check_links : Map[Array[String], Bool],
  volume : VolumeReview,
  point : DeliveryPoint,
) -> (String, Array[DeliveryEvidence]) {
  let next : Map[(String, Array[String]), DeliveryEvidence] = Map([])
  // Carry unaffected open issues without scanning clean rows or child keys.
  for id, issue in self.active {
    if (id.0 == "missing_key" && !touched.contains(id.1)) ||
      (id.0 == "broken_reference" && !check_links.contains(id.1)) {
      next[id] = issue
    }
  }
  if self.policy.stable_keys {
    for key, _ in touched {
      if !self.rows.contains(key) && self.original.get(key) is Some(Some(group)) {
        next[("missing_key", key)] = delivery_issue(
          "missing_key",
          point,
          key~,
          group~,
        )
      }
    }
  }
  for child, _ in check_links {
    let id = ("broken_reference", child)
    match self.links.get(child) {
      Some(target) if !self.rows.contains(target) =>
        next[id] = delivery_issue("broken_reference", point, key=child, target~)
      None =>
        if self.active.get(id) is Some(old) {
          // A previously broken child disappeared. Only a valid link can close it.
          next[id] = { ..old, transition: "unverified", }
        }
      _ => ()
    }
  }
  if volume.total is Some(total) && total.alert {
    next[("volume_drop", [])] = delivery_issue(
      "volume_drop",
      point,
      volume=total,
    )
  }
  for v in volume.drops {
    next[("volume_drop", v.group.copy())] = delivery_issue(
      "volume_drop",
      point,
      group=v.group.copy(),
      volume={ ..v, group: v.group.copy(), },
    )
  }
  let evidence : Array[DeliveryEvidence] = []
  let mut resolved = 0
  let mut recurring = false
  for id, old in self.active {
    if !next.contains(id) {
      evidence.push({
        ..old.detached(),
        transition: "resolved",
        previous: self.seen.get(id),
      })
      resolved += 1
    }
  }
  let active : Map[(String, Array[String]), DeliveryEvidence] = Map([])
  for id, issue in next {
    let previous = self.seen.get(id)
    let first_seen = self.active.get(id).map(e => e.first_seen).unwrap_or(point)
    let transition = if issue.transition == "unverified" {
      "unverified"
    } else if self.active.contains(id) {
      "ongoing"
    } else if previous is Some(_) {
      recurring = true
      "recurring"
    } else {
      "opened"
    }
    let current = { ..issue, first_seen, previous, transition, }
    active[id] = current
    self.seen[id] = point
    evidence.push(current.detached())
  }
  self.active = active
  // Total drops have width zero. compare_csv_key expects equal widths.
  evidence.sort_by((a, b) => {
    let order = a.kind.lexical_compare(b.kind)
    if order != 0 {
      return order
    }
    if a.kind != "volume_drop" {
      return compare_csv_key(a.key, b.key)
    }
    let width = a.group.length() - b.group.length()
    if width != 0 {
      width
    } else {
      compare_csv_key(a.group, b.group)
    }
  })
  let status = if recurring {
    "recurring"
  } else if !next.is_empty() {
    if resolved > 0 {
      "partial_recovery"
    } else {
      "alert"
    }
  } else if resolved > 0 {
    "recovered"
  } else if volume.ready {
    "normal"
  } else {
    "warming_up"
  }
  (status, evidence)
}
