import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from src import config as config_module
from src import paths
from src import sheets_sync


@pytest.fixture(autouse=True)
def isolated_watchlist(tmp_path, monkeypatch):
    watchlist_file = tmp_path / "watchlist.json"
    monkeypatch.setattr(paths, "WATCHLIST_FILE", watchlist_file)
    monkeypatch.setattr(config_module, "WATCHLIST_FILE", watchlist_file)
    yield watchlist_file


STOCK_ROWS = [
    sheets_sync.STOCK_HEADERS,
    ["005930", "삼성전자", "TRUE"],
    ["000660", "SK하이닉스", "FALSE"],  # 비활성 -> 제외되어야 함
    ["(예시) 000000", "예시종목", "TRUE"],  # 예시 행 -> 무시되어야 함
]


def _empty_condition_rows(tab_name, cond_type, param_headers):
    return [["종목코드", "매수_매도", "활성화"] + param_headers]


def _fake_fetch(rows_by_tab):
    def _fetch(spreadsheet_id, tab_name):
        return rows_by_tab[tab_name]

    return _fetch


def _base_rows_by_tab(extra=None):
    rows_by_tab = {sheets_sync.STOCK_SHEET: STOCK_ROWS}
    for tab_name, cond_type, param_headers in sheets_sync.CONDITION_SHEETS:
        rows_by_tab[tab_name] = _empty_condition_rows(tab_name, cond_type, param_headers)
    if extra:
        rows_by_tab.update(extra)
    return rows_by_tab


def test_build_watchlist_skips_inactive_and_example_rows(monkeypatch):
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab()))
    stocks = sheets_sync.build_watchlist_from_sheet("dummy-id")
    assert [s["code"] for s in stocks] == ["005930"]


def test_build_watchlist_assigns_stable_condition_ids(monkeypatch):
    extra = {
        "목표가": [
            ["종목코드", "매수_매도", "활성화", "direction", "target_price"],
            ["005930", "sell", "TRUE", "above", "80000"],
            ["005930", "sell", "TRUE", "above", "90000"],
        ],
        "거래량급증": [
            ["종목코드", "매수_매도", "활성화", "avg_period", "multiplier"],
            ["005930", "buy", "TRUE", "1", "2"],
        ],
    }
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab(extra)))
    stocks = sheets_sync.build_watchlist_from_sheet("dummy-id")
    stock = stocks[0]
    sell_ids = [c["id"] for c in stock["sell_conditions"]]
    assert len(sell_ids) == 2
    assert len(set(sell_ids)) == 2  # 서로 다른 조건은 서로 다른 id
    assert all(cid.startswith("s_") for cid in sell_ids)
    assert stock["sell_conditions"][1]["params"]["target_price"] == 90000
    assert len(stock["buy_conditions"]) == 1
    assert stock["buy_conditions"][0]["id"].startswith("b_")


def test_condition_id_stable_across_row_reorder(monkeypatch):
    forward = {
        "목표가": [
            ["종목코드", "매수_매도", "활성화", "direction", "target_price"],
            ["005930", "sell", "TRUE", "above", "80000"],
            ["005930", "sell", "TRUE", "above", "90000"],
        ],
    }
    reversed_rows = {
        "목표가": [
            ["종목코드", "매수_매도", "활성화", "direction", "target_price"],
            ["005930", "sell", "TRUE", "above", "90000"],
            ["005930", "sell", "TRUE", "above", "80000"],
        ],
    }
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab(forward)))
    ids_forward = {c["id"] for c in sheets_sync.build_watchlist_from_sheet("dummy-id")[0]["sell_conditions"]}

    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab(reversed_rows)))
    ids_reversed = {c["id"] for c in sheets_sync.build_watchlist_from_sheet("dummy-id")[0]["sell_conditions"]}

    assert ids_forward == ids_reversed  # 행 순서가 바뀌어도 같은 조건은 같은 id


def test_duplicate_condition_raises(monkeypatch):
    extra = {
        "목표가": [
            ["종목코드", "매수_매도", "활성화", "direction", "target_price"],
            ["005930", "sell", "TRUE", "above", "80000"],
            ["005930", "sell", "TRUE", "above", "80000"],  # 완전히 동일한 조건 중복
        ],
    }
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab(extra)))
    with pytest.raises(sheets_sync.SheetSyncError):
        sheets_sync.build_watchlist_from_sheet("dummy-id")


def test_build_watchlist_invalid_params_raises(monkeypatch):
    extra = {
        "목표가": [
            ["종목코드", "매수_매도", "활성화", "direction", "target_price"],
            ["005930", "sell", "TRUE", "above", ""],  # target_price 누락(빈 문자열은 파라미터 검증에서 걸러지지 않지만 evaluator에서 걸러짐)
        ],
    }
    rows_by_tab = _base_rows_by_tab(extra)
    # 매수_매도 값이 잘못된 경우도 함께 확인
    rows_by_tab["MA괴리율"] = [
        ["종목코드", "매수_매도", "활성화", "ma_period", "direction", "threshold_pct"],
        ["005930", "hold", "TRUE", "5", "below", "3"],
    ]
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(rows_by_tab))
    with pytest.raises(sheets_sync.SheetSyncError):
        sheets_sync.build_watchlist_from_sheet("dummy-id")


def test_check_header_mismatch_raises(monkeypatch):
    rows_by_tab = _base_rows_by_tab()
    rows_by_tab[sheets_sync.STOCK_SHEET] = [["엉뚱한", "헤더"]]
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(rows_by_tab))
    with pytest.raises(sheets_sync.SheetSyncError):
        sheets_sync.build_watchlist_from_sheet("dummy-id")


def test_sync_from_sheet_no_change_returns_message(monkeypatch):
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab()))
    config_module.add_stock("005930", "삼성전자")
    result = sheets_sync.sync_from_sheet(notify_on_change=False)
    assert result == "변경 사항 없음."


def test_sync_from_sheet_writes_changes(monkeypatch):
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(_base_rows_by_tab()))
    result = sheets_sync.sync_from_sheet(notify_on_change=False)
    assert "삼성전자" in result
    stocks = config_module.load_watchlist()
    assert [s["code"] for s in stocks] == ["005930"]


def test_sync_from_sheet_error_keeps_old_config(monkeypatch):
    config_module.add_stock("999999", "기존종목")
    rows_by_tab = _base_rows_by_tab()
    rows_by_tab[sheets_sync.STOCK_SHEET] = [["엉뚱한", "헤더"]]
    monkeypatch.setattr(sheets_sync, "_fetch_tab_rows", _fake_fetch(rows_by_tab))
    with pytest.raises(sheets_sync.SheetSyncError):
        sheets_sync.sync_from_sheet(notify_on_change=False)
    stocks = config_module.load_watchlist()
    assert [s["code"] for s in stocks] == ["999999"]
