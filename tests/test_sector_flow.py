from nse_pipeline.sector_flow import calculate_stock_metrics


def test_directional_turnover_proxy_uses_turnover_and_close_return():
    row = {
        "TckrSymb": "ABC",
        "SctySrs": "EQ",
        "ClsPric": "102",
        "PrvsClsgPric": "100",
        "TtlTrfVal": "100000000",
        "DlvryQty": "1000",
        "%DlyQttoTradedQty": "40.5",
    }
    result = calculate_stock_metrics(row)
    assert result is not None
    assert result["change_pct"] == 2.0
    assert result["turnover_cr"] == 10.0
    assert result["flow_proxy_cr"] == 0.2
    assert result["delivery_qty"] == 1000
    assert result["delivery_pct"] == 40.5


def test_negative_close_return_produces_negative_proxy():
    row = {
        "TckrSymb": "XYZ",
        "SctySrs": "EQ",
        "ClsPric": "95",
        "PrvsClsgPric": "100",
        "TtlTrdVal": "50000000",
    }
    result = calculate_stock_metrics(row)
    assert result is not None
    assert result["flow_proxy_cr"] == -0.25


def test_trade_to_trade_equity_series_is_retained():
    row = {"TckrSymb": "ABC", "SctySrs": "BE", "ClsPric": "102", "PrvsClsgPric": "100", "TtlTrfVal": "100000000"}
    # BE is a valid series and is retained when it is the only record.
    assert calculate_stock_metrics(row)["symbol"] == "ABC"


def test_unsupported_series_is_ignored():
    row = {"TckrSymb": "ABC", "SctySrs": "SM", "ClsPric": "102", "PrvsClsgPric": "100", "TtlTrfVal": "100000000"}
    assert calculate_stock_metrics(row) is None


def test_missing_price_or_turnover_is_ignored():
    row = {"TckrSymb": "ABC", "SctySrs": "EQ", "ClsPric": "102", "PrvsClsgPric": "0", "TtlTrfVal": "100000000"}
    assert calculate_stock_metrics(row) is None
