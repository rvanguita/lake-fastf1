import json
from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from paddock import api, settings


def response(body, status=200):
    reply = requests.Response()
    reply.status_code = status
    reply._content = json.dumps(body).encode()
    return reply


CANDIDATES = pd.DataFrame(
    {
        "id": ["2024-03-01:a", "2024-03-01:b"],
        "prediction_group": ["2024-03-01", "2024-03-01"],
        "feature": [1.0, None],
        "extra": [9, 9],
    }
)
VALID = {
    "predictions": {
        "2024-03-01:a": {"probability": 0.7, "lower": 0.6, "upper": 0.8},
        "2024-03-01:b": {"probability": 0.3, "lower": 0.2, "upper": 0.4},
    }
}


def test_payload_keeps_model_features_and_fills_missing():
    rows = api.payload(CANDIDATES, ["feature"])
    assert rows[0] == {
        "id": "2024-03-01:a",
        "prediction_group": "2024-03-01",
        "feature": 1.0,
    }
    assert rows[1]["feature"] == settings.FEATURE_FILL
    with pytest.raises(api.ModelUnavailable, match="1 features"):
        api.payload(CANDIDATES, ["feature", "missing"])


def test_predict_sends_intervals_and_caches_success(monkeypatch):
    post = Mock(return_value=response(VALID))
    monkeypatch.setattr(api.requests, "post", post)
    first = api.predict(CANDIDATES, ["feature"])
    assert first["2024-03-01:a"]["probability"] == 0.7
    assert '"include_intervals": true' in post.call_args.kwargs["data"]
    api.predict(CANDIDATES, ["feature"])
    assert post.call_count == 1


@pytest.mark.parametrize(
    "body",
    [
        {"predictions": {"2024-03-01:a": {"probability": 1.0}}},  # falta um candidato
        {
            "predictions": {
                "2024-03-01:a": {"probability": 0.7},
                "2024-03-01:b": {"probability": 0.7},
            }
        },  # soma 1,4 na mesma data
        {
            "predictions": {
                "2024-03-01:a": {"probability": 0.7, "lower": 0.9, "upper": 0.8},
                "2024-03-01:b": {"probability": 0.3},
            }
        },  # faixa invertida
    ],
)
def test_contract_violations_are_rejected_and_not_cached(monkeypatch, body):
    post = Mock(side_effect=[response(body), response(VALID)])
    monkeypatch.setattr(api.requests, "post", post)
    with pytest.raises(api.ModelUnavailable, match="fora do contrato"):
        api.predict(CANDIDATES, ["feature"])
    # A resposta inválida não ficou em cache: a próxima chamada consulta a API de novo.
    assert api.predict(CANDIDATES, ["feature"])["2024-03-01:b"]["probability"] == 0.3
    assert post.call_count == 2


def test_failure_is_not_cached_and_reason_is_readable(monkeypatch):
    get = Mock(
        side_effect=[
            response({"detail": "Model not found"}, status=500),
            response({"features": ["feature"]}),
        ]
    )
    monkeypatch.setattr(api.requests, "get", get)
    with pytest.raises(api.ModelUnavailable, match=r"500 \(Model not found\)"):
        api.model_info()
    assert api.model_info() == {"features": ["feature"]}
    assert api.model_info() == {"features": ["feature"]}  # sucesso em cache
    assert get.call_count == 2


def test_offline_api_message(monkeypatch):
    monkeypatch.setattr(
        api.requests, "get", Mock(side_effect=requests.ConnectionError("down"))
    )
    with pytest.raises(api.ModelUnavailable, match="não respondeu em"):
        api.model_card()


def test_non_object_body_is_rejected(monkeypatch):
    monkeypatch.setattr(api.requests, "get", Mock(return_value=response([1, 2])))
    with pytest.raises(api.ModelUnavailable, match="objeto JSON"):
        api.model_info()


def test_explain_returns_driver_entry(monkeypatch):
    body = {"explanations": {"2024-03-01:a": {"base_value": 0.1, "contributions": []}}}
    post = Mock(return_value=response(body))
    monkeypatch.setattr(api.requests, "post", post)
    assert api.explain(CANDIDATES.head(1), ["feature"])["base_value"] == 0.1
    assert '"top_n": 30' in post.call_args.kwargs["data"]
    api.clear_caches()
    post.return_value = response({"explanations": {}})
    with pytest.raises(api.ModelUnavailable, match="explicação"):
        api.explain(CANDIDATES.head(1), ["feature"])
