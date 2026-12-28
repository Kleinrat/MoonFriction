param([Parameter(Mandatory)][string]$Archive)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$work = Join-Path ([IO.Path]::GetTempPath()) ("MoonFriction 中文 " + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
$stderrPath = Join-Path $work 'stderr.txt'

function Run-Cli([int]$Expected, [string[]]$Arguments, [string]$Program = $launcher) {
    $lines = & $Program @Arguments 2> $stderrPath
    $code = $LASTEXITCODE
    $errorText = Get-Content -LiteralPath $stderrPath -Raw
    if ($code -ne $Expected) { throw "Exit $code for $Arguments. $lines $errorText" }
    if ($Expected -eq 2) { return $errorText }
    return (($lines -join [Environment]::NewLine) | ConvertFrom-Json)
}

function Require($Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$originalPath = $env:Path
try {
    Expand-Archive -LiteralPath $Archive -DestinationPath $work
    $app = Join-Path $work 'MoonFriction'
    $launcher = Join-Path $app 'moonfriction.cmd'
    # Only system tools remain on PATH. The CLI must use its bundled runtime.
    $env:Path = "$env:SystemRoot\System32"
    $env:NODE_NO_WARNINGS = '1'
    Copy-Item (Join-Path $app 'examples\shop') (Join-Path $work '订单 数据') -Recurse
    Push-Location $work
    try {
        $air = Join-Path $app 'examples/openflights'
        $drift = Run-Cli 1 @('csv','code-drift',(Join-Path $air 'before.csv'),(Join-Path $air 'after.csv'),(Join-Path $air 'ends.csv'),'--code','code','--owner','id','--ref','code','--expected','id')
        Require ($drift.complete -and $drift.report.changed_references -eq 719) 'OpenFlights reassignment count changed'
        $escaped = Run-Cli 0 @('validate', (Join-Path $app 'examples\escaped-csv\datapackage.json'))
        Require ($escaped.ok -and $escaped.resources[0].rows -eq 3) 'Escaped dialect failed in the offline package'
        $importExample = Join-Path $app 'examples/frictionless-import/datapackage.json'
        $compatible = Run-Cli 0 @('validate', $importExample)
        Require ($compatible.ok -and $compatible.warning_count -eq 2 -and $compatible.warnings.code -contains 'datetime-no-zone' -and $compatible.warnings.code -contains 'topojson-fragment') 'Missing compatibility warnings'
        $strictReport = Run-Cli 1 @('validate', $importExample, '--strict')
        Require (-not $strictReport.ok -and $strictReport.errors.Count -eq 2) 'Strict field checks changed'
        $example = Join-Path $app 'examples\escaped-csv'
        $normalized = Join-Path $work '规范 输出.csv'
        $arguments = @('csv', 'normalize', (Join-Path $example 'readings.csv'), $normalized, '--dialect', (Join-Path $example 'dialect.json'))
        $written = Run-Cli 0 $arguments
        Require ($written.ok -and $written.records -eq 4 -and $written.rows -eq 3 -and $written.columns -eq 3) 'CSV normalization counts changed'
        $contents = [IO.File]::ReadAllText($normalized)
        Require ($contents.StartsWith("id,station,note`r`nS01,东站,") -and $contents.Contains('""A""')) 'CSV normalization changed text or record separators'
        $digest = (Get-FileHash -LiteralPath $normalized).Hash
        $null = Run-Cli 2 $arguments
        Require ((Get-FileHash -LiteralPath $normalized).Hash -eq $digest) 'CSV normalization replaced an existing file'
        $snapshots = Join-Path $app 'examples/csv-versions'
        $oldProducts = Join-Path $snapshots 'old-products.csv'
        $newProducts = Join-Path $snapshots 'new-products.csv'
        $trip = Join-Path $app 'examples/corrections/timetable'
        $correction = Run-Cli 0 @('csv', 'diff', (Join-Path $trip 'before.csv'), (Join-Path $trip 'after.csv'), '--key', 'trip_id', '--key', 'stop_sequence')
        Require ($correction.report.removed.Count -eq 3 -and $correction.report.unchanged -eq 3) 'Timetable difference'
        $diff = Run-Cli 0 @('csv', 'diff', $oldProducts, $newProducts, '--key', 'sku')
        Require ($diff.report.removed[0].key[0] -ceq '001' -and $diff.report.changed[0].key[0] -ceq '1') 'CSV diff lost a textual key'
        $change = $diff.report.changed[0]
        Require ($change.fields[0].after -ceq "Blue`npen" -and ($change.new_lines -join ',') -ceq '2,3') 'CSV diff lost the multiline field or its location'
        $impact = Run-Cli 1 @('csv', 'impact', $oldProducts, $newProducts, (Join-Path $snapshots 'old-orders.csv'), (Join-Path $snapshots 'new-orders.csv'), '--parent-key', 'sku', '--child-key', 'order_id', '--ref', 'product')
        $affected = @($impact.report.findings | Where-Object { $_.reason -eq 'target_removed' })
        Require ($affected.Count -eq 1 -and $affected[0].key[0] -ceq 'A') 'CSV impact should attribute only order A to the removed product'
        $beforeCounts = Join-Path $app 'examples/transit-replay/week-1/stop_times.txt'
        $afterCounts = Join-Path $app 'examples/transit-replay/missing-stop/stop_times.txt'
        $countArgs = @('csv', 'counts', $beforeCounts, $afterCounts, '--group', 'trip_id')
        $counts = Run-Cli 1 $countArgs
        $group = $counts.report.changes[0]
        Require ($counts.complete -and $counts.report.alert_count -eq 1 -and $group.key[0] -ceq 'T1' -and $group.old_count -eq 3 -and $group.new_count -eq 2 -and $group.alert) 'Transit T1 should have one fewer stop'
        $tolerated = Run-Cli 0 ($countArgs + @('--min-drop', '2'))
        Require ($tolerated.ok -and $tolerated.report.alert_count -eq 0 -and $tolerated.report.changes[0].delta -eq -1) 'Threshold should suppress only the alert'
        $stores = Join-Path $app 'examples/store-counts'
        $byProduct = @('csv', 'counts', (Join-Path $stores 'before.csv'), (Join-Path $stores 'after.csv'), '--group', '商品')
        $totals = Run-Cli 0 $byProduct
        Require ($totals.report.unchanged_groups -eq 2) 'Product totals should be unchanged'
        $byStore = Run-Cli 1 ($byProduct + @('--group', '门店'))
        $loss = $byStore.report.changes[0]
        Require ($byStore.report.alert_count -eq 1 -and $loss.key[0] -ceq '001' -and $loss.key[1] -ceq '北店' -and $loss.delta -eq -2) 'Store loss hidden by product totals'
        $diagnoseFiles = @('csv', 'diagnose', (Join-Path $stores 'before.csv'), (Join-Path $stores 'after.csv'))
        $lines = & $launcher @diagnoseFiles '--key' '流水号' '--group' '商品' '--external' '--memory-mib' '1'
        $externalStatus = $LASTEXITCODE
        $summary = $lines[-1] | ConvertFrom-Json
        Require ($externalStatus -eq 1 -and $summary.complete -and $summary.missing -eq 2 -and $summary.alerts -eq 0) 'External diagnosis lost offset changes'
        $graph = Run-Cli 1 @('csv','trace',(Join-Path $app 'examples/csv-trace/plan.json'))
        Require ($graph.report.roots[0].affected.Count -eq 5) 'Dependency graph did not deduplicate paths'
        $lineage = Run-Cli 1 @('csv','lineage',(Join-Path $app 'examples/csv-lineage/plan.json'))
        $pair = Join-Path $app 'examples/pair-audit'
        $score = Run-Cli 1 @('csv','events',"$pair/prior.csv","$pair/goals.csv","$pair/goalscorers.json")
        Require ($score.report.groups[0].status -eq 'excess') 'Missed a historical score correction'
        $fixedScore = Run-Cli 0 @('csv','events',"$pair/fixed.csv","$pair/goals.csv","$pair/goalscorers.json")
        Require ($fixedScore.report.groups[0].status -eq 'matched') 'Corrected total did not pass'
        $persisted = @('csv','lineage',(Join-Path $app 'examples/csv-lineage/plan.json'),'--external','--state-dir',(Join-Path $work '字段追踪 索引'))
        $firstTrace = Run-Cli 1 $persisted
        $nextTrace = Run-Cli 1 $persisted
        Require ($nextTrace.report.checkpoint.mode -eq 'reuse' -and $nextTrace.report.checkpoint.parsed_rows -eq 0 -and $nextTrace.report.checkpoint.receipt -eq $firstTrace.report.checkpoint.receipt) 'Offline lineage did not reuse its verified checkpoint'
        $copies = $lineage.report.mappings[0].mismatches
        Require ($lineage.complete -and ($copies.kind -join ',') -ceq 'introduced,preexisting,unpaired') 'Lineage copy classification changed'
        $cell = $lineage.report.cells[$copies[0].source]
        Require ($cell.before -ceq '10.00' -and $cell.after -ceq '12.00' -and ($cell.record.new_lines -join ',') -ceq '4,5') 'Lineage value or source lines changed'
        $priceRoot = $lineage.report.roots | Where-Object { $_.cell -eq $copies[0].source }
        $direct = @($priceRoot.affected | Where-Object { $_.kind -ceq 'direct_mismatch' })
        $review = @($priceRoot.affected | Where-Object { $_.hops -eq 3 -and $_.kind -ceq 'potential_downstream' })
        Require ($priceRoot.affected.Count -eq 6 -and $direct.Count -eq 1 -and $review.Count -eq 1) 'Lineage did not distinguish direct and potential effects'
        $plain = [Text.UTF8Encoding]::new($false)
        $dialectFile = Join-Path $work 'tokens.json'
        $wire = Join-Path $work 'tokens.csv'
        $standard = Join-Path $work 'converted.csv'
        [IO.File]::WriteAllText($dialectFile, '{"delimiter":"||","lineTerminator":"<E>","doubleQuote":true}', $plain)
        [IO.File]::WriteAllText($wire, 'id||note<E>1||"A||B<E>C"<E>2||ok<E>', $plain)
        $tokens = Run-Cli 0 @('csv','normalize',$wire,$standard,'--dialect',$dialectFile)
        Require ($tokens.records -eq 3 -and $tokens.columns -eq 2 -and [IO.File]::ReadAllText($standard).Contains('A||B<E>C')) 'Delimited tokens did not survive normalization'
        # Exercise the bundled executable without relying on POSIX process signals.
        $shards = Join-Path $app 'shard-integrity.cmd'
        $inventory = Join-Path $work '分片 交接'
        $null = New-Item -ItemType Directory -Path $inventory
        $piece = Join-Path $inventory 'item.csv'
        $db = Join-Path $work 'files.sqlite'
        $proof = Join-Path $work 'membership.json'
        [IO.File]::WriteAllText($piece, 'original', $plain)
        $base = Run-Cli 0 @('build',$inventory,$db) $shards
        $checked = Run-Cli 0 @('verify',$inventory,$db,'--expect',$base.receipt) $shards
        Require ($base.format -ceq 'MFD1' -and $checked.checkedFiles -eq 1 -and $checked.coverage -ceq 'full') 'Shard inventory check failed'
        $member = Run-Cli 0 @('prove',$inventory,$db,'--expect',$base.receipt,'--path','item.csv') $shards
        [IO.File]::WriteAllText($proof, ($member | ConvertTo-Json -Depth 10 -Compress), $plain)
        $null = Run-Cli 0 @('check-proof',$piece,$proof,'--expect',$base.receipt,'--path','item.csv') $shards
        [IO.File]::WriteAllText($piece, 'modified', $plain)
        $corrupt = Run-Cli 1 @('verify',$inventory,$db,'--expect',$base.receipt) $shards
        Require ($corrupt.errors -eq 1 -and $corrupt.mismatches[0].reason -ceq 'checksum') 'Shard change escaped full verification'
        $null = Run-Cli 2 @('check-proof',$piece,$proof,'--expect',$base.receipt,'--path','item.csv') $shards
        $approved = Join-Path $work 'approved.json'
        $newHash = (Get-FileHash -LiteralPath $piece -Algorithm SHA256).Hash.ToLowerInvariant()
        $changes = @{base=$base.receipt; files=,@('item.csv',$newHash)}
        [IO.File]::WriteAllText($approved, ($changes | ConvertTo-Json -Depth 5 -Compress), $plain)
        $next = Run-Cli 0 @('update',$inventory,$db,'--trusted-changes',$approved) $shards
        Require ($next.revision -eq 2 -and $next.changedFiles -eq 1 -and $next.coverage -ceq 'selected') 'Shard update failed'
        $null = Run-Cli 0 @('verify',$inventory,$db,'--expect',$next.receipt) $shards
        $delivery = Join-Path $app 'examples/csv-manifest'
        $checked = Run-Cli 0 @('csv','manifest','verify',(Join-Path $delivery 'manifest.json'),(Join-Path $delivery 'producer.csv'))
        Require ($checked.file_match) 'Bundled producer bytes do not match manifest'
        $brokenDelivery = Run-Cli 1 @('csv','manifest','verify',(Join-Path $delivery 'manifest.json'),(Join-Path $delivery 'received.csv'))
        Require ($brokenDelivery.report.missing.Count -eq 4) 'Incomplete delivery was not diagnosed'
        $graphDisk = Run-Cli 1 @('csv','trace',(Join-Path $app 'examples/csv-trace/plan.json'),'--external')
        Require ($graphDisk.report.affected_count -eq 5) 'External propagation count changed'
        $ledger = Join-Path $work '收件.ndjson'
        $producer = Join-Path $delivery 'producer.csv'
        $issued = Run-Cli 0 @('csv','manifest','create',$producer,$ledger,'--external','--key','tenant','--key','order','--group','date','--group','store','--batch-id','batch1')
        $received = Run-Cli 1 @('csv','manifest','verify',$ledger,(Join-Path $delivery 'received.csv'),'--external','--manifest-sha256',$issued.manifest_sha256)
        Require ($received.integrity_pin_checked -and $received.report.counts.missing -eq 4) 'External manifest counts changed'
        $fixed = Run-Cli 0 @('csv','manifest','verify',$ledger,$producer,'--external','--manifest-sha256',$issued.manifest_sha256)
        Require ($fixed.file_match) 'Repaired delivery was not recognized'
        $timeline = Run-Cli 0 @('csv','monitor',(Join-Path $app 'examples/csv-monitor/plan.json'),'--history',(Join-Path $work '历史'))
        Require ($timeline.flagged_deliveries -eq 3 -and $timeline.timeline[8].status -eq 'recovered') 'Monitor failed to recover'
        $onDisk = Run-Cli 0 @('csv','monitor',(Join-Path $app 'examples/csv-monitor/plan.json'),'--external','--memory-mib','1','--history',(Join-Path $work '历史'),'--expect-history',$timeline.history_sha256)
        Require ($onDisk.mode -eq 'external' -and $onDisk.history_sha256 -eq $timeline.history_sha256) 'Disk replay lost the pinned history'
        Require ($onDisk.timeline[3].counts.affected_pairs -eq 4 -and $onDisk.timeline[7].status -eq 'recurring' -and $onDisk.timeline[8].status -eq 'recovered') 'Disk replay lost affected pairs or recurrence'
        $resumeArgs = @('csv','monitor',(Join-Path $app 'examples/csv-monitor/plan.json'),'--external','--row-delta','--state-dir',(Join-Path $work 'state'))
        $firstPass = Run-Cli 0 $resumeArgs
        Require ($firstPass.incremental.row_delta.sparse_deliveries -gt 0) 'No sparse monitor replay'
        $evidence = Run-Cli 1 @('csv','evidence',(Join-Path $app 'examples/csv-evidence/plan.json'))
        Require ($evidence.report.summary.broken_orders -eq 2 -and $evidence.report.summary.authorized_rekeys -eq 1) 'Unexpected evidence'
        $reused = Run-Cli 0 $resumeArgs
        Require ($firstPass.incremental.computed_deliveries -eq 9 -and $reused.incremental.reused_deliveries -eq 9) 'Checkpoint did not survive restart'
        Require ($reused.history_sha256 -eq $timeline.history_sha256 -and $reused.timeline[7].causes.findings.pattern -contains 'recurring') 'Lost verified history or anomaly explanation'
        $childFiles = @((Join-Path $stores 'before-orders.csv'), (Join-Path $stores 'after-orders.csv'))
        $diagnoseOptions = @('--key', '流水号', '--group', '商品', '--group', '门店')
        $childOptions = @('--child-key', '订单号', '--ref', '流水号')
        $diagnosis = Run-Cli 1 ($diagnoseFiles + $childFiles + $diagnoseOptions + $childOptions)
        $missing = @($diagnosis.report.missing | Where-Object { $_.key[0] -ceq 'B02' })
        Require ($diagnosis.complete -and -not $diagnosis.ok -and $missing.Count -eq 1 -and
                 ($missing[0].old_lines -join ',') -ceq '3,3' -and
                 ($missing[0].group -join ',') -ceq '001,北店' -and
                 $missing[0].affected_keys.Count -eq 1 -and $missing[0].affected_keys[0][0] -ceq 'A') 'CSV diagnosis lost missing record B02 or its attributable reference'
        $removed = @($diagnosis.report.impact.findings | Where-Object { $_.reason -eq 'target_removed' })
        Require ($removed.Count -eq 1 -and $removed[0].key[0] -ceq 'A') 'CSV diagnosis attributed unrelated missing references to a record deletion'
        $belowThreshold = Run-Cli 1 ($diagnoseFiles + $diagnoseOptions + @('--min-drop', '3'))
        Require ($belowThreshold.report.counts.alert_count -eq 0 -and $belowThreshold.report.missing.Count -eq 2) 'Threshold hid a missing record'
        $diagnosedClean = Run-Cli 0 (@('csv', 'diagnose', $diagnoseFiles[2], $diagnoseFiles[2]) + $diagnoseOptions)
        Require ($diagnosedClean.complete -and $diagnosedClean.ok -and $null -eq $diagnosedClean.report.impact) 'CSV diagnosis threshold or optional child tables failed'
        $null = Run-Cli 2 ($diagnoseFiles + $childFiles[0] + $diagnoseOptions + $childOptions)
        $null = Run-Cli 2 ($diagnoseFiles + $childFiles + $diagnoseOptions)
        $null = Run-Cli 2 ($diagnoseFiles + $diagnoseOptions + $childOptions)
        $missingChild = Run-Cli 2 ($diagnoseFiles + $childFiles[0] + @('missing-orders.csv') + $diagnoseOptions + $childOptions)
        Require ($missingChild -match 'missing-orders\.csv') 'CSV diagnosis failed to identify the missing child input'
        $cycleDir = Join-Path $app 'examples/row-rules'
        $rule = Join-Path $cycleDir 'cycles.schema.json'
        $cycleFile = Join-Path $cycleDir 'cycles.csv'
        $ok = Run-Cli 0 @('validate-stream', $rule, $cycleFile)
        Require ($ok.ok -and $ok.rows -eq 7) 'Original cycle rows failed'
        $badCycle = Join-Path $work '同点.csv'
        [IO.File]::WriteAllText($badCycle, [IO.File]::ReadAllText($cycleFile).Replace('4,5,4,1,2','4,4,4,1,2'))
        $failed = Run-Cli 1 @('validate-stream', $rule, $badCycle)
        Require ($failed.error_count -eq 1 -and $failed.errors[0].code -eq 'row-rule' -and $failed.errors[0].source.startLine -eq 4) 'Cross-column failure lost its source row'
        $sarif = Run-Cli 0 @('reconcile', (Join-Path $app 'examples\iana-tzdb\countries.csv'), (Join-Path $app 'examples\iana-tzdb\memberships.csv'), '--key', 'country', 'country', '--format', 'sarif')
        Require ($sarif.version -eq '2.1.0' -and $sarif.runs[0].results.Count -eq 2) 'SARIF readback failed'
        $region = $sarif.runs[0].results[0].locations[0].physicalLocation.region
        Require ($region.startLine -eq 35 -and $region.endLine -eq 35) 'SARIF source position mismatch'
        $audit = Run-Cli 0 @('reconcile', (Join-Path $app 'examples\iana-tzdb\countries.csv'), (Join-Path $app 'examples\iana-tzdb\memberships.csv'), '--key', 'country', 'country')
        Require ($audit.report.matched -eq 423) 'Offline reconciliation failed'
        $manifest = '.\订单 数据\datapackage.json'
        $csv = Join-Path $work '订单 数据\products.csv'
        $unicode = [Text.UTF8Encoding]::new($true)
        [IO.File]::WriteAllText($csv, ("id,title","1,笔记本","2,钢笔","" -join [Environment]::NewLine), $unicode)
        $valid = Run-Cli 0 @('validate', $manifest)
        Require ($valid.ok -and $valid.resources[0].rows -eq 2) 'UTF-8 BOM/CRLF sample failed'
        $iana = Join-Path $app 'examples/iana-tzdb'
        $change = Run-Cli 1 @('schema', 'impact', "$iana/schema.json", "$iana/single-country.schema.json", "$iana/zones.csv", '--max-examples', '1')
        Require ($change.complete -and $change.impact.newly_invalid -eq 34 -and $change.impact.regressions.Count -eq 1) 'Schema impact mismatch'
        $plan = Run-Cli 0 @('plan', $manifest, '--analyze')
        Require ($plan.relationships.plan.relationshipCount -eq 1) 'Missing relationship'
        $bad = Run-Cli 1 @('validate', '.\MoonFriction\examples\broken-foreign-key\datapackage.json')
        Require ($bad.errors[0].code -eq 'foreign-key' -and $bad.errors[0].source.startLine -eq 2) 'Missing row diagnostic'
        $missing = Run-Cli 2 @('validate', '.\missing.json')
        Require ($missing -match 'ENOENT') 'Missing file error not reported'
        $null = Run-Cli 0 @('export', $manifest, '.\导出 数据')
        $copy = Run-Cli 0 @('validate', '.\导出 数据\datapackage.json')
        Require $copy.ok 'Export failed to round-trip'
        $temp = New-Item -ItemType Directory '临时 数据'
        $disk = Run-Cli 0 @('validate-external', $manifest, '--memory-mib', '1', '--temp-dir', $temp.FullName)
        Require ($disk.complete -and @(Get-ChildItem $temp.FullName -Force).Count -eq 0) 'External validation left temporary files'
        $index = '.\商品 索引.sqlite'
        $built = Run-Cli 0 @('index', 'build', $manifest, $index, 'products', 'id')
        Require ($built.revision -eq 1) 'Snapshot was not published'
        $original = (Get-FileHash -LiteralPath $index).Hash
        $null = Run-Cli 2 @('index', 'build', $manifest, $index, 'products', 'id')
        Require ((Get-FileHash -LiteralPath $index).Hash -eq $original) 'Existing snapshot was overwritten'
        [IO.File]::AppendAllText($csv, "3,纸张" + [Environment]::NewLine)
        $stale = Run-Cli 2 @('index', 'validate', $manifest, $index)
        Require ($stale -match 'stale') 'Stale snapshot unexpectedly accepted'
        $updated = Run-Cli 0 @('index', 'update', $manifest, $index)
        Require ($updated.revision -eq 2 -and $updated.stats.parsedRows -eq 1) 'Incremental update failed'
        $checked = Run-Cli 0 @('index', 'validate', $manifest, $index, '--verify-keys')
        Require $checked.ok 'Snapshot verification failed'
    } finally { Pop-Location }
} finally {
    $env:Path = $originalPath
    Remove-Item -LiteralPath $work -Recurse -Force
}
Write-Output 'Windows portable CLI passed offline launch, paths, BOM/CRLF, token dialects, lineage, shard proofs and updates, diagnostics, transit counts, export, external validation and indexed updates.'
