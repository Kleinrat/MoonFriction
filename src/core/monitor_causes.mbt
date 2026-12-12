///|
/// Complete counts for one delivery in one period. Never substitute lengths
/// of bounded samples. Primary row/key counts are relative to the most recent
/// accepted peer. Relationship reasons count links across all declared edges.
#derive(ToJson, @json.FromJson)
pub(all) struct MonitorCauseFacts {
  stable_keys : Bool
  has_baseline : Bool
  volume_ready : Bool
  total_drop : Bool
  examples_truncated : Bool
  old_rows : Int32
  rows : Int32
  added : Int32
  missing : Int32
  missing_sequences : Int32
  disappeared_keys : Int32
  all_keys_missing_groups : Int32
  moved_keys : Int32
  volume_drops : Int32
  empty_groups : Int32
  blank_keys : Int32
  duplicate_keys : Int32
  target_removed : Int32
  source_added : Int32
  reference_changed : Int32
  already_missing : Int32
  ambiguous_target : Int32
  potential_rows : Int32
  unverified_references : Int32
  unverified_missing_keys : Int32
  active_count : Int32
  resolved : Int32
  recurring : Int32
}

///|
/// Evidence names fields of the input. A hypothesis is an investigation lead
/// only. History and coverage observations may have no hypothesis.
#derive(ToJson)
pub(all) struct MonitorCauseFinding {
  pattern : String
  evidence : Array[String]
  observation : String
  hypothesis : String?
  next_check : String
}

///|
#derive(ToJson)
pub(all) struct MonitorCauseReview {
  facts : MonitorCauseFacts
  findings : Array[MonitorCauseFinding]
}

///|
fn validate_monitor_facts(f : MonitorCauseFacts) -> Result[Unit, String] {
  let counts = [
    f.old_rows,
    f.rows,
    f.added,
    f.missing,
    f.missing_sequences,
    f.disappeared_keys,
    f.all_keys_missing_groups,
    f.moved_keys,
    f.volume_drops,
    f.empty_groups,
    f.blank_keys,
    f.duplicate_keys,
    f.target_removed,
    f.source_added,
    f.reference_changed,
    f.already_missing,
    f.ambiguous_target,
    f.potential_rows,
    f.unverified_references,
    f.unverified_missing_keys,
    f.active_count,
    f.resolved,
    f.recurring,
  ]
  if counts.any(n => n < 0) {
    return Err("Negative monitor evidence count")
  }
  if f.added > f.rows ||
    f.missing > f.old_rows ||
    f.missing_sequences > f.missing / 2 ||
    f.disappeared_keys > f.missing ||
    f.all_keys_missing_groups > f.disappeared_keys ||
    f.moved_keys > f.old_rows - f.missing ||
    f.moved_keys > f.rows - f.added ||
    f.unverified_missing_keys > f.duplicate_keys ||
    (
      !f.stable_keys &&
      (f.missing > 0 || f.moved_keys > 0 || f.unverified_missing_keys > 0)
    ) {
    return Err("Inconsistent primary key evidence")
  }
  if (
      !f.has_baseline &&
      (
        f.volume_ready ||
        f.old_rows != f.rows ||
        f.added > 0 ||
        f.missing > 0 ||
        f.moved_keys > 0 ||
        f.target_removed > 0 ||
        f.source_added > 0 ||
        f.reference_changed > 0
      )
    ) ||
    (!f.volume_ready && (f.total_drop || f.volume_drops > 0)) ||
    f.empty_groups > f.volume_drops ||
    (f.potential_rows > 0 && f.target_removed == 0) {
    return Err("Inconsistent baseline, volume or downstream evidence")
  }
  // Watches overlap findings when an already open link is still broken.
  // A hidden missing key, however, remains a distinct issue from a conflict.
  let references = f.target_removed.to_int64() +
    f.source_added.to_int64() +
    f.reference_changed.to_int64() +
    f.already_missing.to_int64() +
    f.ambiguous_target.to_int64()
  let other = f.missing.to_int64() +
    f.volume_drops.to_int64() +
    f.blank_keys.to_int64() +
    f.duplicate_keys.to_int64() +
    f.unverified_missing_keys.to_int64() +
    (if f.total_drop { 1L } else { 0L })
  let links = f.active_count.to_int64() - other
  if f.recurring > f.active_count ||
    links < references ||
    links < f.unverified_references.to_int64() ||
    links > references + f.unverified_references.to_int64() {
    return Err("Inconsistent active issue count")
  }
  Ok(())
}

///|
/// Explain simultaneous patterns without assigning probabilities, inferring
/// record pairs, or changing the monitor's acceptance or recovery decisions.
pub fn explain_monitor_causes(
  facts : MonitorCauseFacts,
) -> Result[MonitorCauseReview, String] {
  if validate_monitor_facts(facts) is Err(e) {
    return Err(e)
  }
  let f = facts
  let findings : Array[MonitorCauseFinding] = []
  fn add(
    pattern : String,
    evidence : Array[String],
    observation : String,
    hypothesis : String?,
    next_check : String,
  ) -> Unit {
    findings.push({ pattern, evidence, observation, hypothesis, next_check, })
  }
  if f.blank_keys > 0 {
    add(
      "blank_key",
      ["blank_keys"],
      "有 \{f.blank_keys} 个键含空字段，无法唯一识别记录。",
      Some("导出时可能遗漏了键列的值。"),
      "按 tables.conflicts 的行号回查源表，逐列核对复合键。",
    )
  }
  if f.duplicate_keys > 0 {
    add(
      "duplicate_key",
      ["duplicate_keys"],
      "有 \{f.duplicate_keys} 个非空键重复，相关记录未配对。",
      Some(
        "批次可能重复拼接，也可能缺少用于区分记录的键列。",
      ),
      "对照 tables.conflicts 的各行与批次号，确认业务键是否完整。",
    )
  }
  if f.all_keys_missing_groups > 0 {
    add(
      "whole_group_missing",
      ["all_keys_missing_groups", "disappeared_keys"],
      "有 \{f.all_keys_missing_groups} 个原分组现在为空，组内原有键全部缺失。",
      Some("可能漏交了整个分区，也可能已按计划停用该组。"),
      "按 missing.group 对照分区交付清单和停用记录，核实相应文件是否到齐。",
    )
  }
  if f.moved_keys > 0 {
    add(
      "group_movement",
      ["moved_keys"],
      "有 \{f.moved_keys} 个键仍存在，但分组值已改变。",
      Some("可能发生业务调组或分组映射变更。"),
      "以相同键对照两期分组列和调组记录。分组下降时单独核对缺失键。",
    )
  }
  if f.missing_sequences > 0 {
    add(
      "contiguous_key_gap",
      ["missing_sequences", "missing"],
      "缺失键中有 \{f.missing_sequences} 段连续数字编号。",
      Some(
        "范围筛选或分页边界可能跳过一段编号，编号连续不能证明文件行连续。",
      ),
      "按 missing_sequences 的首尾键回查源表及分页条件，核对两侧记录。",
    )
  }
  if f.missing > 0 && f.added > 0 {
    if f.old_rows == f.rows && f.missing == f.added {
      add(
        "equal_count_replacement",
        ["old_rows", "rows", "missing", "added"],
        "主表仍有 \{f.rows} 行，缺失和新增的唯一键各有 \{f.missing} 个。",
        Some(
          "可能发生换号，也可能同时下架和新增了不同记录。两组键尚未配对。",
        ),
        "核对换号映射和独立业务标识，再查上下架记录。不能仅凭行数相等认定已补齐。",
      )
    } else {
      add(
        "key_turnover",
        ["missing", "added"],
        "主表缺失 \{f.missing} 个原有键，同时新增 \{f.added} 个唯一键。",
        Some("可能包含换号，也可能是独立的新增和删除。"),
        "先按独立业务标识核对换号记录，再查未匹配的删除和新增清单。",
      )
    }
  } else if f.missing > 0 && f.disappeared_keys < f.missing {
    add(
      "missing_keys",
      ["missing", "disappeared_keys"],
      "有 \{f.missing - f.disappeared_keys} 个原有键缺失，原分组仍有记录。",
      Some("可能是记录停用、筛选变化或漏交。"),
      "用 missing.key 和 old_lines 对照最近合格快照、停用清单与本次导出条件。",
    )
  } else if f.missing > 0 && f.all_keys_missing_groups == 0 {
    add(
      "missing_keys",
      ["missing", "disappeared_keys"],
      "有 \{f.missing} 个原有键缺失，所在原分组已为空。",
      Some("同组其他记录可能已调组或存在身份冲突。"),
      "核对该组全部原有键，分别统计缺失、调组与冲突记录。",
    )
  }
  if f.total_drop || f.volume_drops > 0 {
    add(
      "volume_drop",
      ["total_drop", "volume_drops", "empty_groups", "rows"],
      (if f.total_drop {
        "主表总量触发下降告警。"
      } else {
        "主表总量未触发下降告警。"
      }) +
      "有 \{f.volume_drops} 个分组触发下降告警，其中 \{f.empty_groups} 个当前为空。",
      Some("实际业务量、交付完整性或分组口径都可能变化。"),
      "对照 volume 中的中位数、MAD 和同周期业务日历，核对源表计数与分组变更。",
    )
  }
  if f.target_removed > 0 {
    add(
      "target_removed",
      ["target_removed"],
      "有 \{f.target_removed} 条引用保持不变，但原来唯一匹配的目标已消失。",
      Some("父表可能漏交记录，或删除时未同步处理子表。"),
      "从 relationships 和 affected 回查原目标键、父表删除日志与子表引用。",
    )
  }
  if f.source_added > 0 {
    add(
      "source_added",
      ["source_added"],
      "新增子记录中有 \{f.source_added} 条引用指向不存在的目标。",
      Some("父表与子表可能使用了不同的截止时间。"),
      "按 relationships 中的 new_reference 查父表到达时间与子表录入值。",
    )
  }
  if f.reference_changed > 0 {
    add(
      "reference_changed",
      ["reference_changed"],
      "有 \{f.reference_changed} 条引用发生变化，新目标不存在。",
      Some("外键更新或映射转换可能有误。"),
      "对照 old_reference 与 new_reference，检查字段顺序、前导零和映射表。",
    )
  }
  if f.already_missing > 0 {
    if f.has_baseline {
      add(
        "already_missing",
        ["already_missing", "has_baseline"],
        "有 \{f.already_missing} 条引用在对照期和本次均找不到相同目标。",
        None,
        "向前查找最后一次有效匹配，核对更早的父表交付记录。",
      )
    } else {
      add(
        "unresolved_without_baseline",
        ["already_missing", "has_baseline"],
        "有 \{f.already_missing} 条引用找不到目标。缺少合格对照，无法判断何时断链。",
        None,
        "核对本次父表和引用值，再补充更早的合格快照以判断发生时间。",
      )
    }
  }
  if f.ambiguous_target > 0 {
    add(
      "ambiguous_target",
      ["ambiguous_target"],
      "有 \{f.ambiguous_target} 条引用涉及目标键冲突，无法唯一匹配。",
      Some("父表键可能不唯一。"),
      "先核对父表冲突行，修复键后重新检查引用。",
    )
  }
  if f.potential_rows > 0 {
    add(
      "potential_downstream",
      ["potential_rows", "target_removed"],
      "沿断链路径可达 \{f.potential_rows} 条间接关联记录，实际影响尚未确认。",
      None,
      "沿 affected 中的多跳路径逐表核对，确认下游业务是否使用了受影响的数据。",
    )
  }
  if f.unverified_references > 0 || f.unverified_missing_keys > 0 {
    add(
      "recovery_unverified",
      ["unverified_references", "unverified_missing_keys"],
      "仍待核实的历史问题涉及 \{f.unverified_references} 条引用和 \{f.unverified_missing_keys} 个缺失键。",
      None,
      "查 unverified_references.reason 和 unverified_missing_keys，恢复唯一身份和有效引用后复验。",
    )
  }
  if f.resolved > 0 {
    add(
      if f.active_count == 0 {
        "recovered"
      } else {
        "issues_resolved"
      },
      ["resolved", "active_count"],
      "本期有 \{f.resolved} 项历史问题解除，当前仍有 \{f.active_count} 项待处理。",
      None,
      "按 resolved 核对修订内容和本周期仍在跟踪的问题。",
    )
  }
  if f.recurring > 0 {
    add(
      "recurring",
      ["recurring"],
      "有 \{f.recurring} 项问题解除后再次出现。",
      Some("相同批次条件或导出规则可能再次触发异常。"),
      "按 recurring.previous 对照上次异常、其后修订和本次任务参数。",
    )
  }
  Ok({ facts, findings, })
}

///|
/// Explain an in-memory delivery directly. With no history, the default assumes
/// a self-comparison. Pass has_baseline=true when supplying a real earlier
/// snapshot without a rolling window. Callers that keep their own ledger may
/// supply the prior missing keys, resolved count and recurrence count.
pub fn CsvDeliveryEvidence::explain(
  self : CsvDeliveryEvidence,
  has_baseline? : Bool,
  pending_missing_keys~ : Array[Array[String]] = [],
  resolved~ : Int32 = 0,
  recurring~ : Int32 = 0,
) -> Result[MonitorCauseReview, String] {
  let step = self.step
  guard step.trace.tables.get(0) is Some(primary) else {
    return Err("Expected a primary table")
  }
  let mut blank_keys = 0
  let mut duplicate_keys = 0
  let mut unverified_missing_keys = 0
  let mut potential_rows = 0
  let pending = @hashset.HashSet::from_iter(pending_missing_keys.iter())
  for i, t in step.trace.tables {
    potential_rows += t.potential_affected_rows
    for c in t.conflicts {
      if c.reason == "empty_key" {
        blank_keys += 1
      } else {
        duplicate_keys += 1
        if i == 0 && pending.contains(c.key) {
          unverified_missing_keys += 1
        }
      }
    }
  }
  let watches : Map[(Int32, Array[String]), Bool] = Map([])
  for u in step.unverified {
    watches[(u.watch.relationship, u.watch.key)] = true
  }
  let unverified_references = watches.length()
  let reasons : Map[String, Int32] = Map([])
  let mut broken = 0
  for i, rel in step.trace.relationships {
    for r in rel.findings {
      if r.new_status == "missing" || r.new_status == "ambiguous" {
        reasons[r.reason] = reasons.get(r.reason).unwrap_or(0) + 1
        broken += 1
        watches.remove((i, r.key))
      }
    }
  }
  let total_drop = step.volume.total.map(v => v.alert).unwrap_or(false)
  let volume_drops = step.volume.drops.length()
  let missing = step.missing.length()
  let active_count = (if total_drop { 1 } else { 0 }) +
    volume_drops +
    missing +
    unverified_missing_keys +
    blank_keys +
    duplicate_keys +
    broken +
    watches.length()
  explain_monitor_causes({
    stable_keys: self.stable_keys,
    has_baseline: has_baseline.unwrap_or(step.volume.history_size > 0),
    volume_ready: step.volume.ready,
    total_drop,
    examples_truncated: false,
    old_rows: primary.old_rows,
    rows: primary.new_rows,
    added: primary.added,
    missing,
    missing_sequences: step.missing_sequences.length(),
    disappeared_keys: step.missing
    .iter()
    .filter(m => m.reason == "group_disappeared")
    .count(),
    all_keys_missing_groups: self.all_keys_missing_groups,
    moved_keys: self.moved_keys,
    volume_drops,
    empty_groups: step.volume.drops.iter().filter(v => v.observed == 0).count(),
    blank_keys,
    duplicate_keys,
    target_removed: reasons.get("target_removed").unwrap_or(0),
    source_added: reasons.get("source_added").unwrap_or(0),
    reference_changed: reasons.get("reference_changed").unwrap_or(0),
    already_missing: reasons.get("already_missing").unwrap_or(0),
    ambiguous_target: reasons.get("ambiguous_target").unwrap_or(0),
    potential_rows,
    unverified_references,
    unverified_missing_keys,
    active_count,
    resolved,
    recurring,
  })
}
