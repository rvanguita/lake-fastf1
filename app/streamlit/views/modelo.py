"""Modelo: o que o model card publicado diz sobre validação, calibração e importância."""

import pandas as pd
import streamlit as st

from paddock import api, charts, components, features, fmt, theme
from paddock.components import Stat, note

VALIDATION = {"rolling_origin_by_season": "Backtest por temporada (origem móvel)"}
CALIBRATION = {
    "sigmoid_on_latest_completed_season": "Sigmoide na última temporada concluída"
}
BASELINE = {"recent_points_20_sessions": "Mais pontos nas últimas 20 rodadas"}
STATUS = {
    "validated": ("Validado", "green"),
    "experimental": ("Experimental", "orange"),
}

year = components.season()
try:
    info = api.model_info()
except api.ModelUnavailable as exc:
    components.page_header("Modelo de previsão")
    components.callout("offline", str(exc), title="Modelo indisponível")
    st.stop()
try:
    card = api.model_card()
except api.ModelUnavailable as exc:
    card = {}
    components.callout("offline", str(exc), title="Model card indisponível")

label, color = STATUS.get(
    card.get("status"), (str(card.get("status", "sem card")), "gray")
)
seasons = card.get("training_seasons") or []
badges = [(label, color, ":material/verified:")]
if card.get("trained_through") is not None:
    badges.append(
        (f"Treinado até {card['trained_through']}", "blue", ":material/event:")
    )
if len(seasons) == 2:
    badges.append((f"Temporadas {seasons[0]}–{seasons[1]}", "gray", None))
badges.append(
    (
        f"{info.get('n_features', len(info.get('features') or []))} features",
        "gray",
        None,
    )
)
components.page_header(
    "Modelo de previsão",
    caption="Random forest calibrado que estima, a cada data, a chance de cada piloto "
    "terminar a temporada como líder em pontos. As chances de uma data somam 100%.",
    badges=badges,
)
facts = [
    (
        "Validação",
        VALIDATION.get(
            card.get("validation_strategy"), card.get("validation_strategy")
        ),
    ),
    (
        "Calibração",
        CALIBRATION.get(
            card.get("probability_calibration"), card.get("probability_calibration")
        ),
    ),
    ("Baseline", BASELINE.get(card.get("baseline"), card.get("baseline"))),
    ("Gerado em", fmt.day(card["generated_at"]) if card.get("generated_at") else None),
]
facts = [(name, value) for name, value in facts if value]
if facts:
    st.markdown(" · ".join(f"**{name}:** {value}" for name, value in facts))

evaluations = pd.DataFrame(card.get("evaluations") or [])
components.section(
    "Backtests",
    caption="Cada temporada é prevista por um modelo treinado só com as anteriores. Acerto = "
    "fração das datas em que o favorito do modelo foi o líder final em pontos.",
)
if evaluations.empty:
    components.callout(
        "empty",
        "O model card publicado não traz backtests nem curva de calibração. Treine e "
        "registre um novo modelo com `uv run python -m src.train_driver_champion` para "
        "vê-los aqui; as chances da página Previsão continuam disponíveis.",
        title="Sem avaliação publicada",
    )
else:
    evaluations = evaluations.sort_values("season")
    model_mean = evaluations["top1_accuracy"].mean()
    baseline_mean = evaluations["baseline_accuracy"].mean()
    components.stat_row(
        [
            note(
                "Acerto médio do modelo",
                fmt.percent(model_mean, 0),
                delta=f"{fmt.pp((model_mean - baseline_mean) * 100, 0)} sobre o baseline",
            ),
            Stat("Acerto do baseline", fmt.percent(baseline_mean, 0)),
            Stat(
                "ROC-AUC médio",
                fmt.number(evaluations["roc_auc"].mean(), 3),
                help="Separação entre campeões e não campeões (1 = perfeita, 0,5 = acaso).",
            ),
            Stat(
                "Brier médio",
                fmt.number(evaluations["brier"].mean(), 3),
                help="Erro quadrático das probabilidades brutas (menor é melhor).",
            ),
        ]
    )
    components.plot(charts.backtests(evaluations, highlight=year), key="backtests")
    table = pd.DataFrame(
        {
            "Temporada": evaluations["season"].astype(int),
            "Acerto": evaluations["top1_accuracy"].map(lambda v: fmt.percent(v, 0)),
            "Baseline": evaluations["baseline_accuracy"].map(
                lambda v: fmt.percent(v, 0)
            ),
            "ROC-AUC": evaluations["roc_auc"].map(lambda v: fmt.number(v, 3)),
            "Brier": evaluations["brier"].map(lambda v: fmt.number(v, 4)),
            "Log loss": evaluations["log_loss"].map(lambda v: fmt.number(v, 3)),
            "Datas": evaluations["snapshots"].map(fmt.number),
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        column_config={
            "Temporada": st.column_config.NumberColumn(format="%d"),
            **{column: components.number_text() for column in table.columns[1:]},
        },
    )

calibration = pd.DataFrame(card.get("calibration") or [])
if not calibration.empty:
    components.section(
        "Calibração nos backtests",
        caption="Pontuação bruta do estimador × frequência real de campeões. Na diagonal, "
        "a probabilidade bate com a realidade.",
    )
    components.plot(charts.calibration(calibration), key="calibracao")

importances = pd.Series(info.get("importances") or {}, dtype=float)
components.section(
    "O que o modelo mais usa",
    caption="Importância global das features no estimador de árvores (soma 100%). Janelas "
    "contam as últimas N rodadas antes de cada data.",
)
if importances.empty:
    components.callout(
        "empty", "O modelo publicado não expõe importâncias de features."
    )
else:
    shares = features.importance_shares(importances)
    left, right = st.columns([2, 3], gap="large")
    with left:
        components.plot(
            charts.horizontal_bars(
                shares["family"].tolist(),
                shares["share"].tolist(),
                theme.ACCENT,
                [fmt.percent(value) for value in shares["share"]],
            ),
            key="familias",
        )
    with right:
        components.plot(
            charts.importance_matrix(features.importance_matrix(importances)),
            key="matriz",
        )
    top = features.top_importances(importances, n=12)
    with st.expander("12 features mais importantes", icon=":material/list:"):
        st.dataframe(
            pd.DataFrame(
                {
                    "Feature": top["label"],
                    "Importância": top["importance"].map(fmt.percent),
                    "Coluna": top["feature"],
                }
            ),
            hide_index=True,
            column_config={"Importância": components.number_text(width="small")},
        )

limitations = card.get("limitations") or []
if limitations:
    components.section("Limitações")
    st.markdown("\n".join(f"- {item}" for item in limitations))
