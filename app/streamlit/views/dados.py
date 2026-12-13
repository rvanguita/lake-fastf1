"""Dados: frescor, qualidade, cobertura, catálogo e linhagem do lake.

Funciona sem a API e mostra o que der quando parte do lake está indisponível.
"""

import pandas as pd
import streamlit as st

from paddock import charts, components, data, fmt, lake, quality, settings
from paddock.components import Stat, note

LINEAGE = """
digraph {
  rankdir=LR; bgcolor="transparent"; nodesep=0.25; ranksep=0.45;
  node [shape=box, style="rounded,filled", fillcolor="#1a1a19", color="#3a3a37",
        fontcolor="#f2f1ec", fontname="Helvetica", fontsize=11];
  edge [color="#8a8a84", arrowsize=0.6];
  fastf1 [label="FastF1", fillcolor="#262624"];
  raw [label="Raw\\nParquet por sessão"];
  bronze [label="Bronze\\nresults (Delta)"];
  stats [label="Silver\\ndriver_statistic_5…50"];
  champions [label="Silver\\nchampions"];
  abt [label="Silver\\ntb_abt"];
  marts [label="Silver\\nmart_standings\\nmart_driver_round"];
  release [label="Release publicado\\nmanifesto + versões", fillcolor="#262624"];
  mlflow [label="MLflow\\nmodelo registrado"];
  api [label="FastAPI\\n/v1/predict"];
  apps [label="Paddock\\n(Streamlit)", fillcolor="#1c2b40", color="#3987e5"];
  mysql [label="MySQL\\nespelho", fillcolor="#262624"];
  fastf1 -> raw -> bronze;
  bronze -> stats -> abt; bronze -> champions -> abt; bronze -> marts;
  abt -> mlflow -> api -> apps; marts -> apps; bronze -> apps;
  bronze -> release [style=dashed]; marts -> release [style=dashed];
  abt -> release [style=dashed]; release -> apps [style=dashed];
  bronze -> mysql; marts -> mysql [style=dashed];
}
"""

try:
    published = lake.release()
except lake.LakeUnavailable as exc:
    published = None
    components.page_header("Dados do lake")
    components.callout("offline", str(exc), title="Release publicado indisponível")
    st.stop()

catalog = quality.catalog(
    [lake.table_info(layer, name) for layer, name in lake.tables()]
)
raw = lake.raw_inventory()
mode = "Release publicado" if published else "Leitura direta (legacy)"
badges = [(mode, "blue" if published else "gray", ":material/inventory_2:")]
if published:
    badges.append((f"Release {published['release_id']}", "gray", None))
    badges.append(
        (
            f"Qualidade: {published['quality']}",
            "green" if published["quality"] == "passed" else "orange",
            ":material/fact_check:",
        )
    )
components.page_header(
    "Dados do lake",
    caption=f"Raiz: {settings.lake_root()}. Metadados lidos do log Delta: nenhuma tabela é "
    "lida por completo nesta página, exceto as colunas usadas pelas regras de qualidade.",
    badges=badges,
)
if catalog.empty:
    components.callout(
        "offline",
        f"Nenhuma tabela Delta encontrada em {settings.lake_root()}. Execute o pipeline "
        "(`docker compose up` e o DAG data-pipeline) ou confira LAKE_ROOT.",
        title="Lake vazio",
    )
    st.stop()

fresh = quality.freshness(catalog)
silver = catalog[catalog["layer"].eq("silver")]
try:
    last_event = data.last_event()
except lake.LakeUnavailable:
    last_event = None
components.stat_row(
    [
        note(
            "Última etapa nos marts",
            fmt.day(last_event),
            help="Data da etapa mais recente em mart_standings.",
        ),
        note(
            "Última ingestão",
            fmt.day(fresh["bronze_write"]),
            delta=f"Bronze versão {fresh['bronze_version']}"
            if fresh["bronze_version"] is not None
            else None,
        ),
        note(
            "Silver desatualizado",
            fmt.number(fresh["stale"]),
            delta="tabelas escritas antes do Bronze"
            if fresh["stale"]
            else "tudo em dia",
            help="Tabelas do Silver escritas antes da última ingestão do Bronze.",
        ),
        note(
            "Linhas no Silver",
            fmt.number(silver["rows"].sum()),
            delta=f"{len(catalog)} tabelas Delta",
        ),
        Stat(
            "Sessões Raw",
            fmt.number(raw["files"]),
            help=f"Mais recente: {raw['latest']}" if raw["latest"] else None,
        ),
    ]
)

components.section(
    "Regras de qualidade",
    caption="Contrato analítico (docs/analytics-data-contract.md) sobre os marts, a ABT e "
    "champions.",
)
try:
    checks = quality.checks(*data.quality_inputs())
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc))
else:
    passed = int(checks["status"].eq("ok").sum())
    st.progress(
        passed / len(checks), text=f"{passed} de {len(checks)} regras atendidas"
    )
    st.dataframe(
        checks.assign(status=checks["status"].map({"ok": "✓ ok", "falha": "✗ falha"})),
        hide_index=True,
        column_config={
            "check": "Regra",
            "table": "Tabela",
            "status": st.column_config.TextColumn("Resultado", width="small"),
            "failures": st.column_config.NumberColumn("Violações", width="small"),
            "detail": "Critério",
        },
    )

components.section(
    "Cobertura por temporada",
    caption="Corridas principais e sprints no Bronze. Parcial = menos de 75% da mediana de "
    "corridas; a temporada do ano corrente fica em andamento.",
)
try:
    coverage = quality.coverage(data.coverage_index(), current=settings.current_year())
except lake.LakeUnavailable as exc:
    components.callout("offline", str(exc))
else:
    components.plot(charts.coverage(coverage), key="cobertura")
    partial = coverage.loc[coverage["status"].eq("parcial"), "season"].tolist()
    if partial:
        components.callout(
            "partial",
            "Temporadas com cobertura parcial: "
            + ", ".join(str(value) for value in partial)
            + ". Classificação e líder dessas temporadas não representam o campeonato "
            "completo.",
        )

components.section(
    "Catálogo", caption="Uma linha por tabela Delta do Bronze e do Silver."
)
layer = st.segmented_control(
    "Camada",
    ["Todas", "Bronze", "Silver"],
    default="Todas",
    required=True,
    key="camada",
)
shown = catalog if layer == "Todas" else catalog[catalog["layer"].eq(layer.lower())]
st.dataframe(
    pd.DataFrame(
        {
            "Tabela": shown["layer"] + "/" + shown["table"],
            "Descrição": shown["description"],
            "Estado": shown["state"],
            "Versão": shown["version"],
            "Linhas": shown["rows"].map(fmt.number),
            "MB": shown["size_mb"].map(lambda value: fmt.number(value, 1)),
            "Última escrita": shown["last_write"].map(
                lambda value: (
                    value.strftime("%d/%m/%Y %H:%M") if pd.notna(value) else "—"
                )
            ),
        }
    ),
    hide_index=True,
    column_config={
        "Tabela": st.column_config.TextColumn(width="medium"),
        "Descrição": st.column_config.TextColumn(width="large"),
        "Estado": st.column_config.TextColumn(
            width="small",
            help="desatualizada = escrita antes da última ingestão do Bronze; legada = fora "
            "do DAG",
        ),
        "Versão": st.column_config.NumberColumn(width="small"),
        "Linhas": components.number_text(width="small"),
        "MB": components.number_text(width="small"),
        "Última escrita": st.column_config.TextColumn(help="UTC"),
    },
)

components.section("Linhagem")
st.graphviz_chart(LINEAGE)
st.caption(
    "Linhas tracejadas: caminhos opcionais. Com LAKE_READ_MODE=published, o Paddock lê "
    "todas as tabelas nas versões fixadas pelo manifesto do release em current.json."
)
