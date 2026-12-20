# 작업 스케줄러에서 자동 실행됨.
#  - StockAlarm_UpdateRestartWarn : System 이벤트 1074(재시작 시작) 발생 시 → -Mode restarting
#  - StockAlarm_UpdatePendingCheck: 매일 20:00 → -Mode pending
# Windows 업데이트 재시작으로 로그아웃되면 로그인 전까지 매수/매도 알림이 중단된다는 경고를 텔레그램으로 보낸다.
param([string]$Mode = "pending")
Set-Location -Path "C:\workspace\stock_auto_alarm"
$env:PYTHONIOENCODING = "utf-8"

Add-Content -Path "data\update_guard.log" -Encoding UTF8 -Value "---- update-guard $Mode : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ----"
cmd /c "python main.py update-guard $Mode >> data\update_guard.log 2>&1"
Add-Content -Path "data\update_guard.log" -Encoding UTF8 -Value "---- done (exit $LASTEXITCODE) ----"
