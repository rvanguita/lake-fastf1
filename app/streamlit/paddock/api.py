"""Cliente da API de previsão.

Só respostas válidas entram em cache: a validação do contrato (`lake_contracts`) roda dentro
das funções cacheadas, então uma resposta HTTP 200 fora do contrato vira `ModelUnavailable` e a
próxima renderização tenta de novo.
"""

from __future__ import annotations

import json

import pandas as pd
import requests
import streamlit as st
from lake_contracts import ContractError, validate_predictions

from paddock import settings


class ModelUnavailable(RuntimeError):
    """A API não entregou uma resposta utilizável; a mensagem explica o motivo."""


def _reason(exc: Exception) -> str:
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        try:
            detail = exc.response.json().get("detail")
        except ValueError:
            detail = None
        suffix = f" ({detail})" if isinstance(detail, str) else ""
        return f"A API respondeu {exc.response.status_code}{suffix}."
    if isinstance(exc, requests.RequestException):
        return f"A API de previsão não respondeu em {settings.api_url()}."
    if isinstance(exc, ContractError):
        return f"A API devolveu previsões fora do contrato: {exc}."
    return f"Resposta fora do contrato esperado: {exc}"


def _json_object(response: requests.Response) -> dict:
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise TypeError("a resposta deve ser um objeto JSON")
    return body


@st.cache_data(ttl=settings.API_GET_TTL, show_spinner=False)
def _get(api: str, endpoint: str) -> dict:
    return _json_object(requests.get(f"{api}/{endpoint}", timeout=(3, 30)))


def _post_json(api: str, endpoint: str, body: str) -> dict:
    return _json_object(
        requests.post(
            f"{api}/{endpoint}",
            data=body,
            headers={"Content-Type": "application/json"},
            timeout=(3, 120),
        )
    )


@st.cache_data(ttl=settings.API_POST_TTL, max_entries=24, show_spinner=False)
def _predict(api: str, body: str) -> dict:
    result = _post_json(api, "v1/predict", body)
    validate_predictions(result, json.loads(body)["values"])
    return result


@st.cache_data(ttl=settings.API_POST_TTL, max_entries=64, show_spinner=False)
def _explain(api: str, body: str) -> dict:
    result = _post_json(api, "v1/explain", body)
    if not isinstance(result.get("explanations"), dict):
        raise TypeError("a resposta não traz explicações")
    return result


def _call(function, *args) -> dict:
    try:
        return function(settings.api_url(), *args)
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise ModelUnavailable(_reason(exc)) from exc


def model_info() -> dict:
    return _call(_get, "model_info")


def model_card() -> dict:
    return _call(_get, "v1/model-card")


def payload(candidates: pd.DataFrame, features: list[str]) -> list[dict]:
    """Linhas `id`, `prediction_group` e features, na ordem exigida pelo modelo."""
    missing = [name for name in features if name not in candidates.columns]
    if missing:
        raise ModelUnavailable(
            f"A ABT não tem {len(missing)} features exigidas pelo modelo publicado."
        )
    frame = candidates[["id", "prediction_group", *features]].copy()
    frame[features] = frame[features].astype(float).fillna(settings.FEATURE_FILL)
    return json.loads(frame.to_json(orient="records"))


def predict(
    candidates: pd.DataFrame, features: list[str], *, intervals: bool = True
) -> dict[str, dict]:
    """Probabilidade normalizada por data (e faixa p10–p90) de cada candidato."""
    rows = payload(candidates, features)
    body = json.dumps({"values": rows, "include_intervals": intervals}, sort_keys=True)
    return _call(_predict, body)["predictions"]


def explain(row: pd.DataFrame, features: list[str], top_n: int = 30) -> dict:
    """Contribuições SHAP de um candidato (`row` com uma linha)."""
    body = json.dumps(
        {"values": payload(row, features), "top_n": top_n, "include_intervals": False},
        sort_keys=True,
    )
    explanations = _call(_explain, body)["explanations"]
    identifier = str(row["id"].iloc[0])
    if identifier not in explanations:
        raise ModelUnavailable("A API não devolveu explicação para o piloto.")
    return explanations[identifier]


def clear_caches() -> None:
    for cached in (_get, _predict, _explain):
        cached.clear()
