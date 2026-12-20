# 국내주식 매수/매도 알림 프로그램

관심종목(최대 20개)마다 매수 조건(최대 10개), 매도 조건(최대 10개)을 등록해두면,
장중에 조건을 만족하는 종목이 생길 때 텔레그램으로 알림을 보내주는 프로그램입니다.

- 시세 데이터: 한국투자증권(KIS) Open API
- 알림: 텔레그램 봇
- 실행 방식: 내 PC에서 장중(09:00~15:30) 동안 계속 실행 (폴링 방식, 기본 15초 주기)
- 종목/조건 관리: 구글시트에서 폰으로 편집 (평상시 언제든 가능, 장 시작 시/장중 30분마다 자동 반영)

> 이 프로그램은 **알림만** 보냅니다. 자동으로 매수/매도 주문을 넣지 않습니다.

## 1. 사전 준비

### 1-1. 한국투자증권 Open API 키 발급
1. https://apiportal.koreainvestment.com 접속 후 회원가입 (증권 계좌 필요)
2. "모의투자" 또는 "실전투자" 서비스 신청 → App Key / App Secret 발급
   - 처음에는 **모의투자** 키로 테스트하는 것을 권장합니다 (`.env`에서 `KIS_IS_VIRTUAL=true`)
3. 시세 조회만 사용하므로 계좌 연동 없이 App Key/Secret만 있으면 됩니다.

### 1-2. 텔레그램 봇 만들기
1. 텔레그램에서 `@BotFather` 검색 후 대화 시작
2. `/newbot` 입력 → 봇 이름 설정 → **Bot Token** 발급받기
3. 만든 봇과 대화방을 열고 아무 메시지나 전송 (예: "안녕")
4. 브라우저에서 `https://api.telegram.org/bot<발급받은토큰>/getUpdates` 접속
5. 응답 JSON에서 `"chat":{"id": 123456789, ...}` 의 숫자가 **Chat ID**

### 1-3. 구글시트 연동 (폰에서 종목/조건 관리용)
1. "stock_auto_alarm 종목·조건 관리" 시트를 연다 → 우측 상단 **공유 → 일반 액세스 → "링크가 있는 모든 사용자" → 뷰어**로 설정
   (동기화가 인증 없이 CSV로 읽어오는 방식이라, 이 설정이 안 되어 있으면 동기화가 실패합니다.)
2. 시트 주소의 `/d/`와 `/edit` 사이 문자열이 시트 ID → `.env`의 `SHEETS_SPREADSHEET_ID`에 채워넣기

## 2. 설치

```powershell
cd C:\workspace\stock_auto_alarm
python -m pip install -r requirements.txt
copy .env.example .env
```

`.env` 파일을 열어 아래 값을 채워주세요.

```
KIS_APP_KEY=발급받은 App Key
KIS_APP_SECRET=발급받은 App Secret
KIS_IS_VIRTUAL=true      # 모의투자 키면 true, 실전투자 키면 false
TELEGRAM_BOT_TOKEN=발급받은 봇 토큰
TELEGRAM_CHAT_ID=확인한 chat id
SHEETS_SPREADSHEET_ID=구글시트 ID
```

## 3. 연결 테스트

```powershell
python main.py test-telegram      # 텔레그램으로 테스트 메시지 전송
python main.py test-connection    # 삼성전자(005930) 현재가 조회 테스트
```

## 4. 관심종목 / 조건 설정

관심종목과 조건은 **구글시트에서 관리하는 것을 기본으로 합니다** (폰에서 평소에 편집).
시트가 설정의 원본(source of truth)이고, `config/watchlist.json`은 거기서 자동 생성되는 캐시 파일입니다.

### 4-1. 구글시트로 관리 (기본)

시트에는 탭이 6개 있습니다: `종목`, `MA괴리율`, `전일대비등락률`, `목표가`, `이동평균교차`, `거래량급증`.

- `종목` 탭에 종목코드/종목명을 먼저 등록하고 활성화 체크
- 조건 탭 중 원하는 곳에 종목코드(드롭다운) / 매수·매도 / 활성화 / 파라미터 값을 입력
- 열 제목(`ma_period`, `threshold_pct` 등)은 코드의 파라미터 이름과 동일하므로 수정하지 마세요
- 활성화 체크 해제된 종목/조건은 동기화에서 제외됩니다 (삭제하지 않고 잠시 꺼두기 가능)

시트 수정 사항은 **다음 장 시작(08:58)** 또는 **장중 30분마다** 자동으로 `watchlist.json`에 반영됩니다.
반영되면(또는 실패하면) 텔레그램으로 알림이 옵니다. 지금 바로 반영해서 확인하고 싶으면:

```powershell
python main.py sync-sheet
```

값에 오타가 있거나 필수 파라미터가 빠지면 동기화가 실패하고 **기존 설정이 그대로 유지**되며,
텔레그램으로 실패 사유가 옵니다 — 프로그램이 중단되거나 잘못된 설정으로 돌아가지 않습니다.

같은 조건(타입+파라미터가 동일)은 시트에서 행 순서를 바꾸거나 다시 정렬해도 항상 같은 내부 id를
유지하므로, 하루 중복 알림 방지 기록이 꼬이지 않습니다.

### 4-2. CLI로 직접 관리 (보조 수단)

스크립트로 초기 데이터를 넣거나 시트 없이 테스트할 때 사용합니다. CLI로 수정한 내용은
다음 시트 동기화 때 **시트 내용으로 덮어써집니다** (시트가 원본이므로).

```powershell
python main.py add-stock --code 005930 --name 삼성전자
python main.py remove-stock --code 005930
python main.py list
python main.py add-condition --code 005930 --side sell --type ma_disparity `
    --param ma_period=5 --param direction=above --param threshold_pct=3
python main.py remove-condition --code 005930 --side sell --id s1
python main.py enable-condition --code 005930 --side sell --id s1
python main.py disable-condition --code 005930 --side sell --id s1
python main.py list-condition-types   # 사용 가능한 조건 타입과 필수 파라미터 확인
```

### 지원하는 조건 타입

| type | 설명 | 파라미터 |
|---|---|---|
| `ma_disparity` | N일 이동평균 대비 이격도 | `ma_period`, `direction`(above/below), `threshold_pct` |
| `price_change_pct` | 전일 대비 등락률 | `direction`(above/below), `threshold_pct` |
| `price_target` | 특정 가격 돌파 | `direction`(above/below), `target_price` |
| `ma_cross` | 골든/데드크로스 | `short_period`, `long_period`, `direction`(golden/dead) |
| `volume_spike` | 거래량 급증 | `avg_period`, `multiplier` |

예시:
```powershell
# 삼성전자가 80000원 이상이면 매도 알림
python main.py add-condition --code 005930 --side sell --type price_target --param direction=above --param target_price=80000

# 전일 대비 -5% 이하로 하락하면 매수(저가매수) 알림
python main.py add-condition --code 005930 --side buy --type price_change_pct --param direction=below --param threshold_pct=5

# 5일선이 20일선을 상향 돌파(골든크로스)하면 매수 알림
python main.py add-condition --code 005930 --side buy --type ma_cross --param short_period=5 --param long_period=20 --param direction=golden

# 거래량이 20일 평균 대비 3배 이상 급증하면 매도(차익실현 검토) 알림
python main.py add-condition --code 005930 --side sell --type volume_spike --param avg_period=20 --param multiplier=3
```

같은 조건은 하루 한 번만 알림이 전송됩니다(다음 날 자동 초기화). 종목당 조건이 계속 유지되길 원하면
날짜가 바뀌어도 조건 자체는 그대로 남아있고, 다시 조건을 만족하면 그날 또 알림이 옵니다.

## 5. 모니터링 실행

```powershell
python main.py run
python main.py run --interval 10   # 폴링 주기를 10초로 변경
```

- 평일 09:00~15:30(장중) 동안만 종목을 조회하고, 조건을 만족하면 텔레그램 알림을 보냅니다.
- 그 외 시간에는 대기만 하고 API를 호출하지 않습니다.
- 실행 중에는 30분마다 구글시트를 자동으로 재동기화합니다 (4-1절 참고).
- `Ctrl+C`로 종료합니다.
- **PC/터미널이 꺼지면 감시가 중단됩니다.** 장중 내내 켜두어야 합니다.
  (나중에 클라우드 서버 상시 배포로 전환하고 싶으면 말씀해주세요.)

## 5-1. [최고수익조합]/[안정형조합] 전략 알림 (매수 평일 14:00, 손절·익절 실시간)

백테스트로 찾은 두 가지 조합(`config/strategies.json`)을 종목(SK하이닉스·비나텍·OCI홀딩스)마다 각각 평일 14:00에 한 번 점검해서,
조건을 만족하면 텔레그램으로 알려줍니다. 알림 제목에 `[최고수익조합]` / `[안정형조합]`이 붙습니다.
작업 스케줄러 `StockAlarm_Strategy_1400`이 `scripts/run_strategy_check.ps1`을 실행하고, 결과는 `data\strategy.log`에 쌓입니다.

| 전략 id | 조합 | 매수 (모두 충족) | 매도 (먼저 걸리는 것) |
|---|---|---|---|
| `000660_best` | [최고수익조합] SK하이닉스 | 거래대금 1,000억↑, 200일선 위, 최근 5일 내 +5% 장대양봉/20일 신고가, 고점 대비 -10% 이내, 20일선 터치 후 지지, 장대양봉 시가 위 | 손절 -2%, 장대양봉 시가 이탈, +5% 익절(전량), 20일선 이탈 |
| `000660_stable` | [안정형조합] SK하이닉스 | 거래대금 1,000억↑, 200일선 위, 5일선>20일선, 최근 10일 내 +5% 장대양봉/20일 신고가, 고점 대비 -20% 이내, 20일선 터치 후 지지, 장대양봉 시가 위 | 손절 -3%, 장대양봉 시가 이탈, +5% 익절(전량), 5일선·10일선 모두 이탈 |
| `126340_best` | [최고수익조합] 비나텍 | 거래대금 ≥ 1,000억×(비나텍 시총÷SK하이닉스 시총), 최근 5일 내 +5% 장대양봉/20일 신고가, 고점 대비 -20% 이내, 10일선 터치 후 지지, 장대양봉 시가 위 | 손절 -8%, 익절 없음, 5일선·10일선 모두 이탈 |
| `126340_stable` | [안정형조합] 비나텍 | (최고수익조합과 같음) | 손절 -5%, 장대양봉 시가 이탈, +20% 익절(전량), 10일선 이탈 |
| `010060_best` | [최고수익조합] OCI홀딩스 | 거래대금 ≥ 1,000억×(OCI 시총÷SK하이닉스 시총), 200일선 위, 5일선>20일선, 최근 10일 내 +5% 장대양봉/20일 신고가, 고점 대비 -20% 이내, **5일선** 터치 후 지지, 반등 양봉(현재가>시가), 장대양봉 시가 위 | 손절 -8%, 장대양봉 시가 이탈, +10% 익절(전량), 5일선·10일선 모두 이탈 |
| `010060_stable` | [안정형조합] OCI홀딩스 | (최고수익조합과 같고 지지선만 **20일선**) | (최고수익조합과 같음) |

- 14:00의 시가/고가/저가/현재가를 '잠정 일봉'으로 붙여 평가합니다 (백테스트는 종가 기준).
- 매수 신호가 없는 날(보유하지 않은 조합)은 `[신호 없음]` 알림 한 통으로 종목·조합별 미충족 조건과 수치(예: 200일선 대비 -1.6%)를 보냅니다. 휴장일에는 보내지 않습니다.
- 두 조합은 서로 독립적입니다. 같은 종목이라도 조합마다 보유 기록이 따로 있고 알림도 따로 나갑니다.
- 매수 알림이 나가면 그 가격으로 **보유 기록**(`data/positions.json`, 키 = 전략 id)이 자동 저장되고,
  **다음 거래일부터 매도 신호가 나올 때까지 매 거래일 14:00에 매도 조건을 점검해서 결과를 알립니다**
  (매도 신호 → `[매도 알림]`, 없으면 → `[매도 점검] … 보유 유지` + 손절가·익절가·이탈선까지 거리).
  보유 중에는 그 조합의 매수 알림을 보내지 않고, 매도 알림 후 보유 기록은 자동 삭제됩니다 (익절 매도 당일엔 재매수 점검).
- **손절·익절은 장중 실시간 감시** (2026-11-10~): 작업 스케줄러 `StockAlarm_SellWatch`가 평일 08:58에
  `scripts/run_sell_watch.ps1`(= `python main.py sell-watch`)을 띄우고, 15:30 장 마감 후 스스로 종료합니다 (로그 `data\sell_watch.log`).
  - 보유 기록이 있는 종목만 15초마다 현재가를 조회해서, 당일 저가가 손절가 이하이거나 고가가 익절가 이상이면 즉시
    `[매도 알림 · HH:MM:SS 실시간]`을 보내고 보유 기록을 지웁니다. 보유 종목이 없으면 API를 호출하지 않습니다.
  - 장대양봉 시가 이탈·이평선 이탈은 종가 기준 조건이라 장중에 보지 않고 지금처럼 14:00 점검에서 봅니다.
    14:00 점검은 실시간 감시가 놓친 손절·익절도 다시 확인합니다 (같은 날 같은 매도 알림은 한 번만 전송).
  - 매수 당일은 감시하지 않고 다음 거래일부터 봅니다 (백테스트가 신호일 종가 매수라서). 장중 손절한 조합은 그날 14:00 재매수 점검을 건너뜁니다.
  - 테스트: `python main.py sell-watch --once --dry-run` (한 번만 점검, 전송·기록 없음)
- 실제로 다른 가격에 샀거나, 사지 않았거나, 직접 팔았다면 기록을 고쳐주세요:

```powershell
python main.py position-list
python main.py position-set --id 000660_best --price 1400000          # 실제 매수가로 수정
python main.py position-clear --id 126340_stable                      # 매수 안 함 / 이미 매도
python main.py strategy-check --dry-run                              # 지금 바로 점검(전송·기록 없음)
python main.py strategy-check --dry-run --last-session               # 휴장일에 마지막 거래일 기준 점검
```

- 장중(15초 주기) 감시인 `run`과는 별개로 동작합니다. 전략 수치는 `config/strategies.json`에서 바꿀 수 있습니다.
- **2026-11-01부터 15초 주기 감시(`run`)는 꺼져 있습니다**: 작업 스케줄러 `StockAlarm_Monitor_Start`/`StockAlarm_Monitor_Stop`을
  '사용 안 함'으로 바꿨습니다 (구글시트 조건도 더 이상 반영되지 않음). 다시 켜려면 두 작업을 '사용'으로 바꾸면 됩니다.
  절전 방지 작업(08:55~15:35)은 14:00 점검과 실시간 매도 감시를 위해 계속 켜 둡니다.

## 5-2. 전일 거래량·외국인 순매수 상위 종목 알림 (2026-11-30~, 종목당 조건 1개)

전일 코스피·코스닥 각각 **거래량 10위 + 외국인 순매수(금액) 10위**를 합친 종목(시장별 최대 20)에 대해,
기존 조건 8개(하이닉스·비나텍·OCI홀딩스·금호건설의 최고수익/안정형) 중 **그 종목의 최근 1년 백테스트 성적이 가장 좋은 조건 1개**로
종목당 매수 1건·매도 1건 알림을 보냅니다.

1. 평일 16:10 작업 스케줄러 `StockAlarm_VolumeTop_1610` → `scripts/run_volume_top_refresh.ps1` (= `python main.py volume-top-refresh`, 로그 `dataolume_top.log`)
   - KIS 거래량순위(FHPST01710000) + 외국인 순매수 순위(FHPTJ04400000)로 종목 선정
   - 종목마다 `src/backtest.py`로 8개 조건을 최근 1년 일봉에 돌려 1개 선정 → `dataolume_top\<거래일>.json`
     (실시간 알림과 같은 판정 함수 사용, 연구용 grid.py와 결과 일치 확인)
   - 선정 규칙: 매매 1회 이상·1년 수익 > 0 중 상·하반기 모두 손실이 아닌 조건 우선, 1년 수익 1위. 수익 난 조건이 없거나 일봉 120개 미만이면 점검 제외.
2. 다음 거래일 14:00 `strategy-check`: 저장된 종목마다 고른 조건으로 매수 점검, 보유 중이면 그 조건의 매도 규칙으로 점검.

- 알림 제목: `[매수 알림 · 14:00] [전일 코스닥 거래량 3위·외국인 5위] 종목명 · 금호건설 안정형 조건` + 조건 선정 백테스트 성적.
- 보유 기록 id: `V<종목코드>` (종목당 1개). 보유 중엔 조건을 바꾸지 않고, 순위에서 빠져도 매도 신호가 나올 때까지 `[보유 추적]`으로 계속 점검.
- ETF·ETN·스팩·우선주 제외(다음 순위로 채움). 개별 알림 종목(SK하이닉스 등)은 순위에 세되 중복 점검하지 않음.
- 신호 없는 날은 `[거래량·외국인 상위 신호 없음]`으로 종목마다 고른 조건의 미충족 사유를 보냄 (길면 여러 통).
- 미리보기: `python main.py strategy-check --dry-run --use-latest-rank` (오늘 저장한 순위·오늘 시세로 점검, 전송·기록 없음)
- 2026-11-23~27에는 종목 × 8개 조합 방식이었고, 그때 보유 기록 19건은 `scripts/migrate_volume_positions_20261127.py`로
  종목당 1건(가장 먼저 산 기록)으로 합쳤습니다 (백업 `data/positions.json.bak_20261127`).

## 6. 알아두어야 할 제약사항

- **공휴일 미반영**: 현재는 평일 여부만 확인합니다. 증권시장 휴장일(설/추석 등)에는 API 호출이 실패할 수 있으나,
  프로그램이 멈추지 않고 경고만 출력합니다.
- **이동평균 기준**: 장중에는 당일 캔들이 아직 확정되지 않았으므로, 이동평균은 "전일까지의 확정 종가"로 계산하고
  여기에 실시간 현재가를 비교합니다 (`ma_cross`만 예외적으로 당일 현재가를 마지막 값으로 포함해 계산).
- **API 호출 빈도**: 모의투자 키는 초당 호출 제한이 더 낮습니다. 종목 수가 많거나 오류가 잦으면 `--interval` 값을
  늘려주세요.
- **KIS 토큰/알림 상태 캐시**: `data/` 폴더에 접근 토큰과 당일 알림 발송 이력을 저장합니다. 이 폴더는 git에 커밋하지 마세요.

## 7. 프로젝트 구조

```
stock_auto_alarm/
  main.py                 진입점
  .env                     API 키/토큰 (직접 생성, git에 커밋 금지)
  config/watchlist.json    관심종목 + 조건 (구글시트에서 자동 생성되는 캐시, 직접 편집 X)
  config/strategies.json   최고수익/안정형 조합 조건 (직접 편집)
  data/                    토큰 캐시, 당일 알림 발송 상태 (자동 생성)
  src/
    settings.py            .env 로딩
    kis_client.py           KIS Open API 클라이언트 (인증/시세조회)
    conditions.py           조건 정의 및 평가 로직 (신규 조건 타입 추가 지점)
    config.py                관심종목/조건 저장소 (개수 제한 검증 포함)
    sheets_sync.py           구글시트 -> watchlist.json 동기화
    notifier.py              텔레그램 발송
    state_store.py           당일 중복 알림 방지
    monitor.py               장중 폴링 루프 (구글시트 자동 재동기화 포함)
    strategies.py            최고수익/안정형 조합 매수/매도 평가 (config/strategies.json)
    strategy_runner.py       평일 14:00 전략 점검 + 텔레그램 알림
    positions.py             전략 알림용 보유 기록 (data/positions.json)
    cli.py                   명령행 인터페이스
  tests/                    pytest 단위 테스트 (조건 평가 로직, 설정 CRUD, 시트 동기화)
```

## 8. 테스트 실행

```powershell
python -m pip install pytest
python -m pytest tests/ -v
```
