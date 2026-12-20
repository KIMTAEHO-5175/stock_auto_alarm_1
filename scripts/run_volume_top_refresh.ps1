# 작업 스케줄러(StockAlarm_VolumeTop_1610)에서 평일 16:10에 자동 실행됨.
# 그날 최종 코스피·코스닥 거래량 순위를 data\volume_top\<거래일>.json 에 저장 → 다음 거래일 14:00 strategy-check가
# 상위 10종목에 기존 전략을 적용한다. 출력은 data\volume_top.log 에 이어쓴다.
Set-Location -Path "C:\workspace\stock_auto_alarm"
$env:PYTHONIOENCODING = "utf-8"

cmd /c "python main.py volume-top-refresh >> data\volume_top.log 2>&1"
Add-Content -Path "data\volume_top.log" -Encoding UTF8 -Value "---- done: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') (exit $LASTEXITCODE) ----"
