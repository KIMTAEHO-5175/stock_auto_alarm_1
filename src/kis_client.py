"""한국투자증권(KIS) Open API 클라이언트 (시세 조회 전용).

문서: https://apiportal.koreainvestment.com
"""
import json
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import requests

from .paths import TOKEN_CACHE_FILE
from .settings import KisSettings

REAL_BASE_URL = "https://openapi.koreainvestment.com:9443"
VIRTUAL_BASE_URL = "https://openapivts.koreainvestment.com:29443"


REQUEST_TIMEOUT_SEC = 20   # 응답 대기 시간(초)
RETRY_COUNT = 3          # 첫 시도 실패 후 다시 시도하는 횟수
RETRY_WAIT_SEC = 2.5     # 재시도 전 대기(초)


def _request(method: str, url: str, **kwargs) -> requests.Response:
    """타임아웃·연결 오류·5xx 응답이면 RETRY_WAIT_SEC 쉬고 최대 RETRY_COUNT번 다시 시도."""
    last_exc: Optional[Exception] = None
    for attempt in range(RETRY_COUNT + 1):
        if attempt:
            time.sleep(RETRY_WAIT_SEC)
        try:
            resp = requests.request(method, url, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            last_exc = e
            continue
        if resp.status_code >= 500 and attempt < RETRY_COUNT:
            continue
        return resp
    raise last_exc  # type: ignore[misc]


class KisApiError(RuntimeError):
    pass


class KisClient:
    def __init__(self, settings: KisSettings, min_interval_sec: float = 0.1):
        self.settings = settings
        self.base_url = VIRTUAL_BASE_URL if settings.is_virtual else REAL_BASE_URL
        self.min_interval_sec = min_interval_sec
        self._last_call_ts = 0.0
        self._access_token: Optional[str] = None
        self._token_expires_at: Optional[datetime] = None
        self._load_cached_token()

    def _load_cached_token(self) -> None:
        if not TOKEN_CACHE_FILE.exists():
            return
        try:
            data = json.loads(TOKEN_CACHE_FILE.read_text(encoding="utf-8"))
            expires_at = datetime.fromisoformat(data["expires_at"])
            if expires_at > datetime.now() + timedelta(minutes=5):
                self._access_token = data["access_token"]
                self._token_expires_at = expires_at
        except Exception:
            pass

    def _save_cached_token(self) -> None:
        TOKEN_CACHE_FILE.write_text(
            json.dumps(
                {"access_token": self._access_token, "expires_at": self._token_expires_at.isoformat()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def _ensure_token(self) -> str:
        if (
            self._access_token
            and self._token_expires_at
            and self._token_expires_at > datetime.now() + timedelta(minutes=5)
        ):
            return self._access_token
        resp = _request(
            "POST",
            f"{self.base_url}/oauth2/tokenP",
            headers={"content-type": "application/json"},
            json={
                "grant_type": "client_credentials",
                "appkey": self.settings.app_key,
                "appsecret": self.settings.app_secret,
            },
            timeout=REQUEST_TIMEOUT_SEC,
        )
        if resp.status_code != 200:
            raise KisApiError(f"토큰 발급 실패: {resp.status_code} {resp.text}")
        body = resp.json()
        if "access_token" not in body:
            raise KisApiError(f"토큰 발급 실패: {body}")
        self._access_token = body["access_token"]
        expires_in = int(body.get("expires_in", 86400))
        self._token_expires_at = datetime.now() + timedelta(seconds=expires_in)
        self._save_cached_token()
        return self._access_token

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_call_ts
        if elapsed < self.min_interval_sec:
            time.sleep(self.min_interval_sec - elapsed)
        self._last_call_ts = time.monotonic()

    def _headers(self, tr_id: str) -> Dict[str, str]:
        return {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self._ensure_token()}",
            "appkey": self.settings.app_key,
            "appsecret": self.settings.app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }

    def get_current_price(self, code: str) -> Dict[str, Any]:
        """주식현재가 시세 조회 (FHKST01010100)."""
        self._throttle()
        resp = _request(
            "GET",
            f"{self.base_url}/uapi/domestic-stock/v1/quotations/inquire-price",
            headers=self._headers("FHKST01010100"),
            params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code},
            timeout=REQUEST_TIMEOUT_SEC,
        )
        if resp.status_code != 200:
            raise KisApiError(f"현재가 조회 실패 ({code}): {resp.status_code} {resp.text}")
        body = resp.json()
        if body.get("rt_cd") != "0":
            raise KisApiError(f"현재가 조회 오류 ({code}): {body.get('msg1')}")
        out = body["output"]
        current_price = float(out["stck_prpr"])
        prdy_vrss = float(out["prdy_vrss"])
        return {
            "current_price": current_price,
            "prev_close": current_price - prdy_vrss,
            "change_pct": float(out["prdy_ctrt"]),
            "volume": int(out["acml_vol"]),
            "name": out.get("hts_kor_isnm", code),
            "open": float(out.get("stck_oprc") or 0),
            "high": float(out.get("stck_hgpr") or 0),
            "low": float(out.get("stck_lwpr") or 0),
            "trade_value": float(out.get("acml_tr_pbmn") or 0),  # 당일 누적 거래대금(원)
            "market_cap": float(out.get("hts_avls") or 0),  # 시가총액(억원)
        }

    def get_daily_closes(self, code: str, count: int = 30) -> List[Dict[str, Any]]:
        """주식일별 시세 조회 (FHKST03010100). 당일 데이터는 제외하고 반환."""
        self._throttle()
        end = datetime.now().strftime("%Y%m%d")
        start = (datetime.now() - timedelta(days=count * 3 + 15)).strftime("%Y%m%d")
        resp = _request(
            "GET",
            f"{self.base_url}/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
            headers=self._headers("FHKST03010100"),
            params={
                "FID_COND_MRKT_DIV_CODE": "J",
                "FID_INPUT_ISCD": code,
                "FID_INPUT_DATE_1": start,
                "FID_INPUT_DATE_2": end,
                "FID_PERIOD_DIV_CODE": "D",
                "FID_ORG_ADJ_PRC": "1",
            },
            timeout=REQUEST_TIMEOUT_SEC,
        )
        if resp.status_code != 200:
            raise KisApiError(f"일별시세 조회 실패 ({code}): {resp.status_code} {resp.text}")
        body = resp.json()
        if body.get("rt_cd") != "0":
            raise KisApiError(f"일별시세 조회 오류 ({code}): {body.get('msg1')}")
        rows = body.get("output2") or []
        today_str = datetime.now().strftime("%Y%m%d")
        parsed = [
            {"date": r["stck_bsop_date"], "close": float(r["stck_clpr"]), "volume": int(r["acml_vol"])}
            for r in rows
            if r.get("stck_bsop_date") and r["stck_bsop_date"] != today_str
        ]
        parsed.sort(key=lambda r: r["date"])
        return parsed[-count:]

    def get_daily_ohlcv(self, code: str, count: int = 260) -> List[Dict[str, Any]]:
        """수정주가 일봉 OHLCV (오래된 -> 최근 순, 당일 행이 있으면 포함).

        API가 한 번에 최대 100개만 돌려주므로 조회 구간을 과거로 옮겨가며 여러 번 호출한다.
        """
        by_date: Dict[str, Dict[str, Any]] = {}
        end = datetime.now()
        for _ in range(count // 100 + 2):
            self._throttle()
            start = end - timedelta(days=150)
            resp = _request(
                "GET",
                f"{self.base_url}/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
                headers=self._headers("FHKST03010100"),
                params={
                    "FID_COND_MRKT_DIV_CODE": "J",
                    "FID_INPUT_ISCD": code,
                    "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
                    "FID_INPUT_DATE_2": end.strftime("%Y%m%d"),
                    "FID_PERIOD_DIV_CODE": "D",
                    "FID_ORG_ADJ_PRC": "0",  # 0: 수정주가
                },
                timeout=REQUEST_TIMEOUT_SEC,
            )
            if resp.status_code != 200:
                raise KisApiError(f"일봉 조회 실패 ({code}): {resp.status_code} {resp.text}")
            body = resp.json()
            if body.get("rt_cd") != "0":
                raise KisApiError(f"일봉 조회 오류 ({code}): {body.get('msg1')}")
            rows = [r for r in (body.get("output2") or []) if r.get("stck_bsop_date")]
            if not rows:
                break
            for r in rows:
                by_date[r["stck_bsop_date"]] = {
                    "date": r["stck_bsop_date"],
                    "open": float(r["stck_oprc"]),
                    "high": float(r["stck_hgpr"]),
                    "low": float(r["stck_lwpr"]),
                    "close": float(r["stck_clpr"]),
                    "volume": int(r["acml_vol"]),
                }
            if len(by_date) >= count:
                break
            oldest = min(r["stck_bsop_date"] for r in rows)
            end = datetime.strptime(oldest, "%Y%m%d") - timedelta(days=1)
        return [by_date[d] for d in sorted(by_date)][-count:]
