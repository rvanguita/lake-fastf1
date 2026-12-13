"""Qualidade e cobertura do lake: regras do contrato analítico, cobertura e frescor.

Os domínios seguem `docs/analytics-data-contract.md` (inclusive DNQ e NC).
"""

from __future__ import annotations

import pandas as pd

RESULT_STATUS = ("FINISHED", "DNF", "DNS", "DNQ", "DSQ", "NC")
STATUS_LABELS = {
    "FINISHED": "Concluiu",
    "DNF": "Abandono",
    "DNS": "Não largou",
    "DNQ": "Não se classificou",
    "DSQ": "Desclassificado",
    "NC": "Não classificado",
}
CATALOG = {
    "results": "Bronze · um piloto por sessão (Race/Sprint) · resultados FastF1",
    "mart_standings": "Mart · piloto × rodada · pontos acumulados e posição",
    "mart_driver_round": "Mart · piloto × corrida principal · grid, chegada, status",
    "champions": "Líder em pontos de cada temporada concluída",
    "driver_statistic_5": "Estatísticas nas últimas 5 rodadas, por data",
    "driver_statistic_10": "Estatísticas nas últimas 10 rodadas, por data",
    "driver_statistic_20": "Estatísticas nas últimas 20 rodadas, por data",
    "driver_statistic_40": "Estatísticas nas últimas 40 rodadas, por data",
    "driver_statistic_50": "Estatísticas nas últimas 50 rodadas, por data",
    "driver_statistic_life": "Janela longa legada (fora do DAG)",
    "driver_all_statistic": "Todas as janelas lado a lado, por data e piloto",
    "tb_abt": "ABT do modelo · features + rótulo flChampion",
}
LEGACY_TABLES = {"driver_statistic_life"}
PARTIAL_SHARE = 0.75  # menos que 75% da mediana de corridas por temporada = parcial


def _check(name: str, table: str, failures: int, detail: str) -> dict:
    return {
        "check": name,
        "table": table,
        "status": "ok" if failures == 0 else "falha",
        "failures": int(failures),
        "detail": detail,
    }


def checks(
    standings: pd.DataFrame,
    driver_round: pd.DataFrame,
    abt_keys: pd.DataFrame,
    champions: pd.DataFrame,
) -> pd.DataFrame:
    """Regras do contrato analítico sobre os marts, a ABT e `champions`."""
    key = ["season", "round_number", "driver_id"]
    not_started = driver_round["result_status"].isin(["DNS", "DNQ"])
    rules = [
        _check(
            "Chave única",
            "mart_standings",
            standings.duplicated(key).sum(),
            "(season, round_number, driver_id)",
        ),
        _check(
            "Chave sem nulos",
            "mart_standings",
            standings[key].isna().any(axis=1).sum(),
            "campos da chave preenchidos",
        ),
        _check(
            "Pontos não negativos",
            "mart_standings",
            (standings["round_points"] < 0).sum(),
            "round_points ≥ 0",
        ),
        _check(
            "Chave única",
            "mart_driver_round",
            driver_round.duplicated(key).sum(),
            "(season, round_number, driver_id)",
        ),
        _check(
            "Status no domínio",
            "mart_driver_round",
            (~driver_round["result_status"].isin(RESULT_STATUS)).sum(),
            ", ".join(RESULT_STATUS),
        ),
        _check(
            "DNS/DNQ não largam",
            "mart_driver_round",
            (not_started & driver_round["started"].astype(bool)).sum(),
            "started = falso para DNS e DNQ",
        ),
        _check(
            "Chave única",
            "tb_abt",
            abt_keys.duplicated(["dt_ref", "DriverId"]).sum(),
            "(dt_ref, DriverId)",
        ),
        _check(
            "Um líder por temporada",
            "champions",
            champions.duplicated("Year").sum(),
            "uma linha por Year",
        ),
    ]
    return pd.DataFrame(rules)


def coverage(index: pd.DataFrame, *, current: int) -> pd.DataFrame:
    """Corridas e sprints por temporada; poucas corridas indicam ingestão parcial."""
    columns = ["season", "races", "sprints", "status"]
    if index.empty:
        return pd.DataFrame(columns=columns)
    rounds = index.drop_duplicates(["Year", "Mode", "RoundNumber"])
    counts = (
        rounds.pivot_table(
            index="Year", columns="Mode", values="RoundNumber", aggfunc="count"
        )
        .reindex(columns=["Race", "Sprint"], fill_value=0)
        .fillna(0)
        .astype(int)
    )
    table = counts.rename(columns={"Race": "races", "Sprint": "sprints"})
    table = table.rename_axis("season").reset_index()
    table.columns.name = None
    median = table.loc[table["races"].gt(0), "races"].median()
    table["status"] = "completa"
    table.loc[table["races"] < PARTIAL_SHARE * median, "status"] = "parcial"
    table.loc[table["season"].eq(current), "status"] = "em andamento"
    return table[columns]


def season_coverage(table: pd.DataFrame, season: int) -> dict | None:
    row = table[table["season"].eq(season)]
    if row.empty:
        return None
    record = row.iloc[0].to_dict()
    record["median"] = float(table.loc[table["races"].gt(0), "races"].median())
    return record


def catalog(infos: list[dict]) -> pd.DataFrame:
    """Catálogo com descrição e estado: atualizada, desatualizada (Silver escrito antes da
    última ingestão do Bronze) ou legada (fora do DAG)."""
    frame = pd.DataFrame([info for info in infos if info.get("available")])
    if frame.empty:
        return frame
    frame["description"] = frame["table"].map(CATALOG).fillna("")
    frame["state"] = "atualizada"
    bronze_write = frame.loc[frame["layer"].eq("bronze"), "last_write"].max()
    if pd.notna(bronze_write):
        stale = frame["layer"].eq("silver") & (frame["last_write"] < bronze_write)
        frame.loc[stale, "state"] = "desatualizada"
    frame.loc[frame["table"].isin(LEGACY_TABLES), "state"] = "legada"
    return frame.sort_values(["layer", "table"]).reset_index(drop=True)


def freshness(table: pd.DataFrame) -> dict:
    """Última ingestão do Bronze e quantas tabelas do Silver estão desatualizadas."""
    if table.empty:
        return {"bronze_write": None, "bronze_version": None, "stale": 0}
    bronze = table[table["layer"].eq("bronze")]
    return {
        "bronze_write": bronze["last_write"].max() if len(bronze) else None,
        "bronze_version": int(bronze["version"].max()) if len(bronze) else None,
        "stale": int(table["state"].eq("desatualizada").sum()),
    }
