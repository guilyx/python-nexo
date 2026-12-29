"""Client tests against a mocked Nexo Pro API (no network, no API key).

Every request goes through ``client.session.<method>``; these tests swap that
for a fake that records the call and returns a canned ``requests.Response``.
"""
import json
import sys
from os import path
from unittest import mock

sys.path.append(path.dirname(path.dirname(path.abspath(__file__))))

import pytest
import requests

import nexo
from nexo.response_serializers import (
    AdvancedOrderResponse,
    Balances,
    OrderDetails,
    OrderResponse,
    Orders,
    Pairs,
    Quote,
    TradeHistory,
    Transaction,
)

API = "https://pro-api.nexo.io/api/v1"


def make_response(payload=None, status=200, raw=None, body=None):
    response = requests.Response()
    response.status_code = status
    if raw is not None:
        response._content = raw.encode("utf-8")
    else:
        response._content = json.dumps(payload if payload is not None else {}).encode(
            "utf-8"
        )
    response.request = requests.Request("POST", API).prepare()
    response.request.body = body
    return response


@pytest.fixture
def client():
    return nexo.Client("key", "secret")


def mock_session(client, method, response):
    fake = mock.Mock(return_value=response)
    setattr(client.session, method, fake)
    return fake


# --------------------------------------------------------------- requests ---


def test_get_sends_auth_headers_and_query_params(client):
    fake = mock_session(client, "get", make_response({"balances": []}))

    client.get_account_balances()

    (uri,), kwargs = fake.call_args
    assert uri == f"{API}/accountSummary"
    assert kwargs["timeout"] == 10
    assert kwargs["headers"]["X-NONCE"].isdigit()
    assert kwargs["headers"]["X-SIGNATURE"] == client._generate_signature(
        kwargs["headers"]["X-NONCE"]
    )
    assert client.session.headers["X-API-KEY"] == "key"


def test_get_moves_data_into_params(client):
    fake = mock_session(client, "get", make_response({"price": 1}))

    client.get_price_quote("ETH/USDT", 1.5, "buy")

    _, kwargs = fake.call_args
    assert "data" not in kwargs
    assert kwargs["params"] == {"side": "buy", "amount": 1.5, "pair": "ETH/USDT"}


def test_post_sends_compact_json_body(client):
    fake = mock_session(client, "post", make_response({"orderId": "abc"}))

    client.place_order("ETH/USDT", "buy", "market", 10.0)

    _, kwargs = fake.call_args
    assert kwargs["data"] == '{"pair":"ETH/USDT","side":"buy","type":"market","quantity":10.0}'


def test_post_without_data_sends_no_body(client):
    fake = mock_session(client, "post", make_response({}))

    client.close_all_future_positions()

    (uri,), kwargs = fake.call_args
    assert uri == f"{API}/futures/close-all-positions"
    assert kwargs["data"] == {}


# ------------------------------------------------------ optional parameters ---


def body_of(fake):
    return json.loads(fake.call_args[1]["data"])


def test_quote_exchanges_is_optional(client):
    fake = mock_session(client, "get", make_response({}))

    client.get_price_quote("ETH/USDT", 1, "sell")
    assert "exchanges" not in fake.call_args[1]["params"]

    client.get_price_quote("ETH/USDT", 1, "sell", exchanges="BINANCE")
    assert fake.call_args[1]["params"]["exchanges"] == "BINANCE"


def test_order_price_is_optional(client):
    fake = mock_session(client, "post", make_response({"orderId": "1"}))

    client.place_order("ETH/USDT", "buy", "market", 1)
    assert "price" not in body_of(fake)

    client.place_order("ETH/USDT", "buy", "limit", 1, price=1800.5)
    assert body_of(fake)["price"] == 1800.5


def test_trigger_order_trailing_fields_are_optional(client):
    fake = mock_session(client, "post", make_response({"orderId": "1"}))

    client.place_trigger_order("ETH/USDT", "sell", "stopLoss", 1, 1500)
    body = body_of(fake)
    assert body["triggerType"] == "stopLoss"
    assert body["triggerPrice"] == 1500
    assert "trailingDistance" not in body and "trailingPercentage" not in body

    client.place_trigger_order(
        "ETH/USDT", "sell", "trailing", 1, 1500, trailing_distance=10, trailing_percentage=2
    )
    body = body_of(fake)
    assert body["trailingDistance"] == 10
    assert body["trailingPercentage"] == 2


def test_twap_exchanges_is_optional(client):
    fake = mock_session(client, "post", make_response({"orderId": "1"}))

    client.place_twap_order("ETH/USDT", "buy", 10, 5, 60)
    assert fake.call_args[0][0] == f"{API}/orders/twap"
    assert "exchanges" not in body_of(fake)

    client.place_twap_order("ETH/USDT", "buy", 10, 5, 60, exchanges=["BINANCE"])
    assert body_of(fake)["exchanges"] == ["BINANCE"]


def test_advanced_order_body(client):
    fake = mock_session(client, "post", make_response({"orderId": "1"}))

    client.place_advanced_order("ETH/USDT", "buy", "1", "1500", "2500")

    assert body_of(fake) == {
        "pair": "ETH/USDT",
        "side": "buy",
        "amount": "1",
        "stopLossPrice": "1500",
        "takeProfitPrice": "2500",
    }


def test_cancel_and_futures_endpoints(client):
    post = mock_session(client, "post", make_response({}))
    get = mock_session(client, "get", make_response({}))

    client.cancel_order("abc")
    assert post.call_args[0][0] == f"{API}/orders/cancel"
    assert body_of(post) == {"orderId": "abc"}

    client.cancel_all_orders("ETH/USDT")
    assert post.call_args[0][0] == f"{API}/orders/cancel/all"

    client.place_future_order("BTC-PERP", "open", "long", "market", 1)
    assert post.call_args[0][0] == f"{API}/futures/order"
    assert body_of(post)["positionSide"] == "long"

    client.get_all_future_instruments()
    assert get.call_args[0][0] == f"{API}/futures/instruments"

    client.get_future_positions("active")
    assert get.call_args[1]["params"] == {"status": "active"}


# ---------------------------------------------------------- input checks ---


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.get_price_quote("ETH/USDT", 1, "hold"),
        lambda c: c.get_price_quote("ETHUSDT", 1, "buy"),
        lambda c: c.place_trigger_order("ETH/USDT", "hold", "stopLoss", 1, 1),
        lambda c: c.place_trigger_order("ETH/USDT", "buy", "oco", 1, 1),
        lambda c: c.place_trigger_order("ETHUSDT", "buy", "stopLoss", 1, 1),
        lambda c: c.place_advanced_order("ETH/USDT", "hold", "1", "1", "1"),
        lambda c: c.place_advanced_order("ETHUSDT", "buy", "1", "1", "1"),
        lambda c: c.place_twap_order("ETH/USDT", "hold", 1, 1, 1),
        lambda c: c.place_twap_order("ETHUSDT", "buy", 1, 1, 1),
        lambda c: c.cancel_all_orders("ETHUSDT"),
        lambda c: c.get_future_positions("open"),
        lambda c: c.place_future_order("BTC-PERP", "flip", "long", "market", 1),
        lambda c: c.place_future_order("BTC-PERP", "open", "up", "market", 1),
        lambda c: c.place_future_order("BTC-PERP", "open", "long", "limit", 1),
    ],
)
def test_invalid_input_never_reaches_the_api(client, call):
    get = mock_session(client, "get", make_response({}))
    post = mock_session(client, "post", make_response({}))

    with pytest.raises(nexo.NexoRequestException):
        call(client)

    get.assert_not_called()
    post.assert_not_called()


# -------------------------------------------------------- error responses ---


def test_known_error_code_raises_api_exception(client):
    mock_session(
        client,
        "get",
        make_response(
            {"errorCode": 100, "errorMessage": "API Key doesn't exist"}, status=401
        ),
    )

    with pytest.raises(nexo.NexoAPIException) as e:
        client.get_account_balances()

    assert e.value.code == 100
    assert e.value.message == "API Key doesn't exist"
    assert str(e.value) == (
        "APIError(code=100): API Key doesn't exist, API-Key is malformed or invalid."
    )


def test_unknown_error_code_raises_request_exception(client):
    mock_session(
        client,
        "post",
        make_response({"errorCode": 999, "errorMessage": "nope"}, status=400, body="{}"),
    )

    with pytest.raises(nexo.NexoRequestException) as e:
        client.cancel_order("abc")

    assert "status: 999, message: nope" in e.value.message


def test_http_error_with_json_body_raises_request_exception(client):
    mock_session(client, "get", make_response({"detail": "x"}, status=503))

    with pytest.raises(nexo.NexoRequestException) as e:
        client.get_pairs()

    assert "Code: 503" in e.value.message


def test_http_error_with_non_json_body_raises_request_exception(client):
    mock_session(client, "get", make_response(raw="<html>Bad gateway</html>", status=502))

    with pytest.raises(nexo.NexoRequestException) as e:
        client.get_pairs()

    assert "Code: 502" in e.value.message


def test_ok_non_json_body_returns_empty_dict(client):
    mock_session(client, "get", make_response(raw="", status=200))

    assert client.get_pairs() == {}


# ------------------------------------------------------------ serializers ---


@pytest.mark.parametrize(
    "method, call, payload, cls, attr, expected",
    [
        (
            "get",
            lambda c: c.get_account_balances(serialize_json_to_object=True),
            {"balances": [{"assetName": "BTC", "totalBalance": "1"}]},
            Balances,
            lambda o: o.balances[0].asset_name,
            "BTC",
        ),
        (
            "get",
            lambda c: c.get_pairs(serialize_json_to_object=True),
            {"pairs": ["ETH/USDT"], "minLimits": {}, "maxLimits": {}},
            Pairs,
            lambda o: o.pairs,
            ["ETH/USDT"],
        ),
        (
            "get",
            lambda c: c.get_price_quote("ETH/USDT", 1, "buy", serialize_json_to_object=True),
            {"pair": "ETH/USDT", "amount": 1, "price": 1800},
            Quote,
            lambda o: o.pair,
            "ETH/USDT",
        ),
        (
            "get",
            lambda c: c.get_order_history(["ETH/USDT"], 0, 1, 10, 0, serialize_json_to_object=True),
            {"orders": []},
            Orders,
            lambda o: o.json_dictionary,
            {"orders": []},
        ),
        (
            "get",
            lambda c: c.get_order_details("abc", serialize_json_to_object=True),
            {"id": "abc"},
            OrderDetails,
            lambda o: o.json_dictionary["id"],
            "abc",
        ),
        (
            "get",
            lambda c: c.get_trade_history(["ETH/USDT"], 0, 1, 10, 0, serialize_json_to_object=True),
            {"trades": []},
            TradeHistory,
            lambda o: o.json_dictionary,
            {"trades": []},
        ),
        (
            "get",
            lambda c: c.get_transaction_info("tx", serialize_json_to_object=True),
            {"transactionId": "tx"},
            Transaction,
            lambda o: o.json_dictionary["transactionId"],
            "tx",
        ),
        (
            "post",
            lambda c: c.place_order("ETH/USDT", "buy", "market", 1, serialize_json_to_object=True),
            {"orderId": "o1"},
            OrderResponse,
            lambda o: o.order_id,
            "o1",
        ),
        (
            "post",
            lambda c: c.place_trigger_order(
                "ETH/USDT", "sell", "takeProfit", 1, 2500, serialize_json_to_object=True
            ),
            {"orderId": "o2"},
            OrderResponse,
            lambda o: o.order_id,
            "o2",
        ),
        (
            "post",
            lambda c: c.place_advanced_order(
                "ETH/USDT", "buy", "1", "1500", "2500", serialize_json_to_object=True
            ),
            {"orderId": "o3"},
            AdvancedOrderResponse,
            lambda o: o.json_dictionary["orderId"],
            "o3",
        ),
        (
            "post",
            lambda c: c.place_twap_order("ETH/USDT", "buy", 1, 2, 60, serialize_json_to_object=True),
            {"orderId": "o4"},
            AdvancedOrderResponse,
            lambda o: o.json_dictionary["orderId"],
            "o4",
        ),
    ],
)
def test_serialize_json_to_object(client, method, call, payload, cls, attr, expected):
    mock_session(client, method, make_response(payload))

    result = call(client)

    assert isinstance(result, cls)
    assert attr(result) == expected


def test_raw_json_is_returned_by_default(client):
    mock_session(client, "get", make_response({"pairs": ["ETH/USDT"]}))

    assert client.get_pairs() == {"pairs": ["ETH/USDT"]}
