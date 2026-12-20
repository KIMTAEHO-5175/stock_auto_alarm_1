import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from src import config as config_module
from src import paths


@pytest.fixture(autouse=True)
def isolated_watchlist(tmp_path, monkeypatch):
    watchlist_file = tmp_path / "watchlist.json"
    monkeypatch.setattr(paths, "WATCHLIST_FILE", watchlist_file)
    monkeypatch.setattr(config_module, "WATCHLIST_FILE", watchlist_file)
    yield watchlist_file


def test_add_and_list_stock():
    config_module.add_stock("005930", "삼성전자")
    stocks = config_module.load_watchlist()
    assert len(stocks) == 1
    assert stocks[0]["code"] == "005930"


def test_duplicate_stock_rejected():
    config_module.add_stock("005930", "삼성전자")
    with pytest.raises(ValueError):
        config_module.add_stock("005930", "삼성전자")


def test_max_20_stocks_enforced():
    for i in range(20):
        config_module.add_stock(f"{i:06d}", f"종목{i}")
    with pytest.raises(ValueError):
        config_module.add_stock("999999", "초과종목")


def test_add_condition_and_max_10_per_side():
    config_module.add_stock("005930", "삼성전자")
    for i in range(10):
        config_module.add_condition(
            "005930", "sell", "price_target", {"direction": "above", "target_price": 100 + i}
        )
    with pytest.raises(ValueError):
        config_module.add_condition(
            "005930", "sell", "price_target", {"direction": "above", "target_price": 999}
        )
    # buy 쪽은 별도 한도이므로 여전히 추가 가능
    config_module.add_condition(
        "005930", "buy", "price_target", {"direction": "below", "target_price": 50}
    )


def test_add_condition_invalid_params():
    config_module.add_stock("005930", "삼성전자")
    with pytest.raises(ValueError):
        config_module.add_condition("005930", "sell", "ma_disparity", {"ma_period": 5})


def test_remove_condition():
    config_module.add_stock("005930", "삼성전자")
    cond_id = config_module.add_condition(
        "005930", "sell", "price_target", {"direction": "above", "target_price": 100}
    )
    config_module.remove_condition("005930", "sell", cond_id)
    stocks = config_module.load_watchlist()
    assert stocks[0]["sell_conditions"] == []
