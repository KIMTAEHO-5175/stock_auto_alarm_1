# 작업 스케줄러(StockAlarm_Monitor_Stop)에서 평일 장 마감 후 자동 실행됨.
# main.py run 으로 실행 중인 python 프로세스를 찾아서 종료한다.
$logFile = "C:\workspace\stock_auto_alarm\data\monitor.log"

$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*stock_auto_alarm*main.py*" }

foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force
}

"---- 종료: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') (종료된 프로세스 $($procs.Count)개) ----" |
    Out-File -FilePath $logFile -Append -Encoding utf8
