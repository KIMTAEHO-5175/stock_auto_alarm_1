# 작업 스케줄러(StockAlarm_SellWatch)에서 평일 08:58에 자동 실행됨.
# 보유 중인 [최고수익조합]/[안정형조합] 전략의 손절·익절가 도달을 15초마다 감시하고(15:30 장 마감 후 자동 종료),
# 출력을 data\sell_watch.log 에 이어쓴다. 매수 점검과 이평선 이탈 매도는 14:00 run_strategy_check.ps1 이 담당.
Set-Location -Path "C:\workspace\stock_auto_alarm"
$env:PYTHONIOENCODING = "utf-8"

cmd /c "python main.py sell-watch >> data\sell_watch.log 2>&1"
Add-Content -Path "data\sell_watch.log" -Encoding UTF8 -Value "---- done: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') (exit $LASTEXITCODE) ----"
