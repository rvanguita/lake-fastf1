"""Páginas renderizadas com AppTest sobre o mini-lake; a API é simulada via `requests`."""

import json
from pathlib import Path

import pytest
import requests
from conftest import FEATURES
from streamlit.testing.v1 import AppTest

from paddock import api, settings

MAIN = str(Path(__file__).resolve().parents[1] / "main.py")
DESCRIPTIVE = [
    "views/visao_geral.py",
    "views/corridas.py",
    "views/pilotos.py",
    "views/dados.py",
]
FULL_CARD = {
    "status": "validated",
    "trained_through": 2023,
    "training_seasons": [2000, 2023],
    "validation_strategy": "rolling_origin_by_season",
    "probability_calibration": "sigmoid_on_latest_completed_season",
    "baseline": "recent_points_20_sessions",
    "evaluations": [
        {
            "season": 2022,
            "top1_accuracy": 0.8,
            "baseline_accuracy": 0.6,
            "roc_auc": 0.9,
            "brier": 0.05,
            "log_loss": 0.2,
            "snapshots": 22,
        },
        {
            "season": 2023,
            "top1_accuracy": 0.7,
            "baseline_accuracy": 0.7,
            "roc_auc": 0.85,
            "brier": 0.06,
            "log_loss": 0.25,
            "snapshots": 22,
        },
    ],
    "calibration": [
        {"predicted": 0.1, "observed": 0.12},
        {"predicted": 0.8, "observed": 0.7},
    ],
    "limitations": ["Somente teste."],
    "generated_at": "2024-01-02T00:00:00+00:00",
}


def reply(body, status=200):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    return response


@pytest.fixture
def api_online(monkeypatch):
    """Instala a API simulada; devolve a lista de chamadas. `card` troca o model card."""
    calls = []
    state = {"card": {"status": "experimental", "limitations": ["Somente teste."]}}

    def get(url, **_):
        calls.append(url)
        if url.endswith("/model_info"):
            return reply(
                {
                    "n_features": len(FEATURES),
                    "features": FEATURES,
                    "importances": dict(zip(FEATURES, [0.5, 0.3, 0.2], strict=True)),
                }
            )
        return reply(state["card"])

    def post(url, data, **_):
        calls.append(url)
        rows = json.loads(data)["values"]
        if url.endswith("/v1/explain"):
            return reply(
                {
                    "explanations": {
                        rows[0]["id"]: {
                            "base_value": 0.1,
                            "contributions": [
                                {
                                    "feature": FEATURES[0],
                                    "value": 3.0,
                                    "contribution": 0.2,
                                },
                                {
                                    "feature": FEATURES[1],
                                    "value": 40.0,
                                    "contribution": 0.05,
                                },
                                {
                                    "feature": FEATURES[2],
                                    "value": 6.0,
                                    "contribution": -0.1,
                                },
                            ],
                        }
                    }
                }
            )
        groups: dict[str, list] = {}
        for row in rows:
            groups.setdefault(row["prediction_group"], []).append(row)
        predictions = {}
        for members in groups.values():
            total = sum(member[FEATURES[0]] + 1 for member in members)
            for member in members:
                share = (member[FEATURES[0]] + 1) / total
                predictions[member["id"]] = {
                    "probability": share,
                    "lower": share * 0.8,
                    "upper": min(share * 1.2, 1),
                }
        return reply({"predictions": predictions, "metadata": {}})

    monkeypatch.setattr(api.requests, "get", get)
    monkeypatch.setattr(api.requests, "post", post)

    def install(card=None):
        if card is not None:
            state["card"] = card
        return calls

    return install


@pytest.fixture
def api_offline(monkeypatch):
    def down(*_, **__):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(api.requests, "get", down)
    monkeypatch.setattr(api.requests, "post", down)


def run(page=None, **params):
    """Abre a página como um link direto `/<página>?param=valor`."""
    app = AppTest.from_file(MAIN, default_timeout=60)
    if page:
        app.run()
        app.switch_page(page)
    for key, value in params.items():
        app.query_params[key] = value
    app.run()
    assert not app.exception, [error.message for error in app.exception]
    return app


def metric(app, label):
    return next(item for item in app.metric if item.label == label)


def badges(app):
    return " ".join(item.value for item in app.markdown if "-badge[" in item.value)


def test_overview_defaults_to_latest_season(lake_root):
    app = run()
    assert app.title[0].value == "Temporada 2024"
    assert metric(app, "Líder").value == "A. Alpha"
    assert metric(app, "Vantagem").value == "24 pts"
    assert metric(app, "Vencedores diferentes").value == "2"
    assert "Encerrada" in badges(app)
    assert "**Ana Alpha** lidera" in next(
        m.value for m in app.markdown if "Leitura rápida" in m.value
    )
    table = app.dataframe[0].value
    assert table["Piloto"].tolist()[:2] == ["Ana Alpha", "Bruno Beta"]
    assert table["Δ"].tolist()[:2] == ["▲ 1", "▼ 1"]
    assert not app.warning


def test_partial_season_shows_callout(lake_root):
    app = run(ano="2023")
    assert app.title[0].value == "Temporada 2023"
    assert metric(app, "Líder").value == "B. Beta"
    assert "Cobertura parcial" in badges(app)
    assert app.warning[0].value.startswith("O lake tem só 1 corridas de 2023")


def test_title_fight_controls(lake_root):
    app = run()
    app.segmented_control(key="modo_disputa").set_value("rank").run()
    app.pills(key="top_disputa").set_value("Top 3").run()
    assert not app.exception


def test_season_persists_across_pages(lake_root):
    app = run(ano="2023")
    app.switch_page("views/corridas.py").run()
    assert app.title[0].value == "Corridas de 2023"
    assert app.selectbox(key="corridas_ano").value == 2023
    app.switch_page("views/visao_geral.py").run()
    assert app.title[0].value == "Temporada 2023"


def test_races_year_selector_syncs_with_global_season(lake_root):
    app = run("views/corridas.py")
    assert any("Temporada" in item.value for item in app.markdown)
    assert app.title[0].value == "Corridas de 2024"
    assert app.selectbox(key="corridas_ano").value == 2024

    app.selectbox(key="corridas_ano").set_value(2023).run()
    assert not app.exception
    assert app.title[0].value == "Corridas de 2023"
    assert app.selectbox(key="ano").value == 2023
    assert app.selectbox(key="corridas_ano").value == 2023

    app.switch_page("views/visao_geral.py").run()
    assert app.title[0].value == "Temporada 2023"

    app.switch_page("views/corridas.py").run()
    app.selectbox(key="ano").set_value(2024).run()
    assert not app.exception
    assert app.title[0].value == "Corridas de 2024"
    assert app.selectbox(key="corridas_ano").value == 2024


def test_races_page_follows_gp_param(lake_root):
    app = run("views/corridas.py", gp="R01 · GP Um")
    assert app.title[0].value == "Corridas de 2024"
    assert metric(app, "1º lugar").value == "A. Alpha"
    assert metric(app, "Margem da vitória").value == "2,5 s"
    assert metric(app, "Pole").delta == "terminou em 2º"
    result = app.dataframe[0].value
    assert result["Situação"].tolist()[-1] == "Abandono · Motor"
    latest = run("views/corridas.py")  # sem ?gp=: o GP mais recente
    assert metric(latest, "Maior recuperação").value == "+2"
    assert metric(latest, "Abandonos").delta == "de 3 largadas"


def test_driver_page_follows_url(lake_root):
    app = run("views/pilotos.py", piloto="Bruno Beta", vs="Carla Gamma")
    assert app.title[0].value == "Bruno Beta"
    assert metric(app, "Vitórias").value == "1"
    assert metric(app, "Posição").delta == "24 pts atrás do líder"
    assert app.selectbox(key="vs").value == "Carla Gamma"
    form, career = app.dataframe[0].value, app.dataframe[1].value
    assert form["window"].tolist()[0] == "Últimas 5 rodadas"
    assert career["Temporada"].tolist() == [2024, 2023]
    assert career["Cobertura"].tolist() == ["completa", "parcial"]


def test_descriptive_pages_never_call_the_api(lake_root, api_online):
    calls = api_online()
    for page in DESCRIPTIVE:
        run(page)
    assert calls == []


def test_forecast_page_with_api(lake_root, api_online, monkeypatch):
    api_online(FULL_CARD)
    monkeypatch.setattr(settings, "current_year", lambda: 2026)
    app = run("views/previsao.py")
    assert app.title[0].value == "Previsão do campeão 2024"
    assert "Fora do treino" in badges(app)  # treinado até 2023
    assert app.select_slider(key="ref").value == "R03 · GP Três"
    assert metric(app, "Favorito").value == "A. Alpha"
    assert metric(app, "Favorito").delta == "46,2% de chance"
    assert metric(app, "Maior variação").value == "+15,4 pp"
    odds = app.dataframe[0].value
    assert odds["Piloto"].tolist()[0] == "Ana Alpha"
    assert odds["Δ"].tolist()[0] == "+15,4 pp"
    assert app.selectbox(key="explicar").value == "Ana Alpha"
    assert any("30 features" in caption.value for caption in app.caption)


def test_forecast_reference_date_from_url(lake_root, api_online):
    api_online({"status": "experimental", "trained_through": 2024})
    app = run("views/previsao.py", ref="R02 · GP Dois · sprint")
    assert "Simulação dentro do treino" in badges(app)
    assert metric(app, "Favorito").value == "B. Beta"
    assert metric(app, "Líder em pontos na data").value == "A. Alpha"
    insight = next(m.value for m in app.markdown if "Leitura rápida" in m.value)
    assert "Ana Alpha lidera em pontos (32)" in insight


def test_forecast_explanation_detail_toggle(lake_root, api_online):
    api_online()
    app = run("views/previsao.py")
    app.toggle(key="shap_detalhe").set_value(True).run()
    assert not app.exception
    assert any("15 features de maior efeito absoluto." in c.value for c in app.caption)
    assert any("mediana dos pilotos na data" in c.value for c in app.caption)


def test_forecast_page_without_api(lake_root, api_offline):
    app = run("views/previsao.py")
    assert app.warning[0].value.startswith("A API de previsão não respondeu em")


def test_model_page_with_full_card(lake_root, api_online):
    api_online(FULL_CARD)
    app = run("views/modelo.py", ano="2023")
    assert "Validado" in badges(app) and "Treinado até 2023" in badges(app)
    assert metric(app, "Acerto médio do modelo").value == "75%"
    assert metric(app, "Acerto médio do modelo").delta == "+10 pp sobre o baseline"
    assert app.dataframe[0].value["Temporada"].tolist() == [2022, 2023]


def test_model_page_with_empty_card(lake_root, api_online):
    api_online()
    app = run("views/modelo.py")
    assert app.info[0].value.startswith("O model card publicado não traz backtests")
    assert "Experimental" in badges(app)


def test_model_page_without_api(lake_root, api_offline):
    app = run("views/modelo.py")
    assert "não respondeu" in app.warning[0].value


def test_data_page(lake_root):
    app = run("views/dados.py")
    assert app.title[0].value == "Dados do lake"
    assert metric(app, "Sessões Raw").value == "1"
    assert metric(app, "Última etapa nos marts").value == "20/03/2024"
    assert metric(app, "Silver desatualizado").value == "0"
    checks = app.dataframe[0].value
    assert checks["status"].eq("✓ ok").all()
    assert "Leitura direta (legacy)" in badges(app)


def test_published_release_is_used(published_root):
    app = run()
    assert app.title[0].value == "Temporada 2024"
    data = run("views/dados.py")
    assert "Release r1" in badges(data) and "Qualidade: passed" in badges(data)
    assert metric(data, "Sessões Raw").value == "2"


def test_missing_lake_keeps_data_and_model_pages(tmp_path, monkeypatch, api_offline):
    monkeypatch.setenv("LAKE_ROOT", str(tmp_path / "vazio"))
    app = run()
    assert app.warning[0].value.startswith("Tabela Delta indisponível")
    assert "Lake indisponível" in badges(app)
    data = run("views/dados.py")
    assert data.title[0].value == "Dados do lake"
    assert data.warning[0].value.startswith("Nenhuma tabela Delta encontrada")
    model = run("views/modelo.py")
    assert model.title[0].value == "Modelo de previsão"
