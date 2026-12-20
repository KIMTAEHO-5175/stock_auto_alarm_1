# 작업 스케줄러(StockAlarm_Strategy_1400)에서 평일 14:00에 자동 실행됨.
# [최고수익조합]/[안정형조합] 전략(config/strategies.json) 매수/매도 조건을 1회 점검하고 출력을 data\strategy.log 에 이어쓴다.
# (PowerShell 5.1의 *>> 는 python의 UTF-8 출력을 깨뜨리므로 cmd 리다이렉션으로 바이트를 그대로 기록)
Set-Location -Path "C:\workspace\stock_auto_alarm"
$env:PYTHONIOENCODING = "utf-8"

cmd /c "python main.py strategy-check >> data\strategy.log 2>&1"
Add-Content -Path "data\strategy.log" -Encoding UTF8 -Value "---- done: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') (exit $LASTEXITCODE) ----"
