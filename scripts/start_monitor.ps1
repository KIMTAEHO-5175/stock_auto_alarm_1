# 작업 스케줄러(StockAlarm_Monitor_Start)에서 평일 장 시작 전 자동 실행됨.
# python main.py run 을 실행하고 출력을 data\monitor.log 에 이어쓰기로 기록한다.
Set-Location -Path "C:\workspace\stock_auto_alarm"

$logFile = "data\monitor.log"
"---- 시작: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ----" | Out-File -FilePath $logFile -Append -Encoding utf8

python main.py sync-sheet *>> $logFile
python main.py run *>> $logFile
