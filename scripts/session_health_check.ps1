# Claude Code SessionStart hook.
# 주식 알림 프로그램(평일 14:00 strategy-check)의 최근 로그와 관련 작업 스케줄러 상태를 점검해서
# 이상이 있을 때만 JSON(hookSpecificOutput.additionalContext)으로 요약을 출력한다.
# 정상이면 아무 출력도 하지 않는다 (Claude 세션에 불필요한 잡음을 넣지 않기 위함).

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

# 15초 주기 감시(main.py run, data\monitor.log)는 2026-11-01부터 꺼져 있다 (Monitor_Start/Stop 작업 비활성화).
$logPath = "C:\workspace\stock_auto_alarm\data\strategy.log"
$issues = New-Object System.Collections.Generic.List[string]

if (-not (Test-Path $logPath)) {
    $issues.Add("14:00 전략 점검(strategy-check)이 아직 한 번도 실행된 기록이 없습니다 (data\strategy.log 없음). 처음 설정 중이라면 정상입니다.")
} else {
    $lines = @(Get-Content -Path $logPath -Encoding UTF8)
    if ($lines.Count -gt 0) {
        $startIdx = -1
        for ($i = $lines.Count - 1; $i -ge 0; $i--) {
            if ($lines[$i] -like "*---- 전략 점검:*") { $startIdx = $i; break }
        }
        if ($startIdx -ge 0) {
            $recent = $lines[$startIdx..($lines.Count - 1)]
        } else {
            $tailCount = [Math]::Min(50, $lines.Count)
            $recent = $lines[($lines.Count - $tailCount)..($lines.Count - 1)]
        }

        # -like 의 [..]는 문자 클래스라 "[경고]" 문자열 자체를 찾으려면 정규식으로 이스케이프해야 한다
        $warnings = @($recent | Where-Object { $_ -match '\[경고\]|\[오류\]' })
        if ($warnings.Count -gt 0) {
            $sample = $warnings | Select-Object -Last 10
            $issues.Add("최근 실행 로그에서 경고/오류 $($warnings.Count)건 발견 (최근 10건):")
            foreach ($w in $sample) { $issues.Add("  $w") }
        }

        $lastLine = $recent[$recent.Count - 1]
        if ($lastLine -notlike "*----*") {
            $issues.Add("마지막 로그 줄이 정상 종료 마커가 아닙니다 (비정상 종료 가능성): $lastLine")
        }
    }
}

$taskNames = @(
    "StockAlarm_Monitor_Start",
    "StockAlarm_Monitor_Stop",
    "StockAlarm_DisableSleep_MarketOpen",
    "StockAlarm_RestoreSleep_MarketClose",
    "StockAlarm_Strategy_1400",
    "StockAlarm_SellWatch",
    "StockAlarm_UpdateRestartWarn",
    "StockAlarm_UpdatePendingCheck"
)

# 장중 실시간 매도 감시(sell-watch) 로그: 마지막 실행 구간의 경고/오류만 확인
$watchLog = "C:\workspace\stock_auto_alarm\data\sell_watch.log"
if (Test-Path $watchLog) {
    $wl = @(Get-Content -Path $watchLog -Encoding UTF8)
    $ws = -1
    for ($i = $wl.Count - 1; $i -ge 0; $i--) {
        if ($wl[$i] -like "*---- 실시간 매도 감시 시작:*") { $ws = $i; break }
    }
    if ($ws -ge 0) {
        $wWarn = @($wl[$ws..($wl.Count - 1)] | Where-Object { $_ -match '\[경고\]|\[오류\]' })
        if ($wWarn.Count -gt 0) {
            $issues.Add("실시간 매도 감시 로그에서 경고/오류 $($wWarn.Count)건 발견 (최근 5건):")
            foreach ($w in ($wWarn | Select-Object -Last 5)) { $issues.Add("  $w") }
        }
    }
}
$NOT_YET_RUN = 267011  # 0x41303: Task Scheduler "작업이 아직 실행되지 않았습니다"

foreach ($name in $taskNames) {
    try {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction Stop
        if ($task.State -eq "Disabled") { continue }  # 의도적으로 꺼둔 작업은 점검하지 않음
        $info = Get-ScheduledTaskInfo -TaskName $name -ErrorAction Stop
        if ($info.LastTaskResult -ne 0 -and $info.LastTaskResult -ne $NOT_YET_RUN) {
            $issues.Add("작업 스케줄러 '$name' 마지막 실행 실패 (LastTaskResult=$($info.LastTaskResult), LastRunTime=$($info.LastRunTime)).")
        }
    } catch {
        $issues.Add("작업 스케줄러 '$name'을(를) 찾을 수 없습니다 (삭제되었거나 이름이 변경됨).")
    }
}

if ($issues.Count -eq 0) {
    exit 0
}

$summary = ($issues -join "`n")
$contextText = "[주식 알림 프로그램 상태 점검 결과 - 이상 발견]`n$summary`n`n세션 시작 시 사용자에게 이 내용을 간단히 알려주세요."

$result = @{
    hookSpecificOutput = @{
        hookEventName     = "SessionStart"
        additionalContext = $contextText
    }
}
$result | ConvertTo-Json -Depth 5 -Compress
