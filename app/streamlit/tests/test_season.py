import pandas as pd

from paddock import season


def _season(frame, year=2024, column="season"):
    return frame[frame[column].eq(year)]


def test_standings_table_has_delta_gap_stats_and_form(standings, driver_round):
    table = season.standings_table(_season(standings), _season(driver_round)).set_index(
        "driver_id"
    )
    assert table["points"].to_dict() == {"a": 75.0, "b": 51.0, "c": 33.0, "d": 0.0}
    assert table["rank"].tolist() == [1, 2, 3, 4]
    # Após a R2 b liderava (51 × 50): a sobe uma posição na R3 e b cai uma.
    assert table["delta"].to_dict() == {"a": 1, "b": -1, "c": 0, "d": 0}
    assert table["gap"].to_dict() == {"a": 0.0, "b": 24.0, "c": 42.0, "d": 75.0}
    assert table.loc["a", ["wins", "podiums", "poles", "dnfs"]].tolist() == [2, 3, 1, 0]
    assert table.loc["b", ["wins", "podiums", "poles", "dnfs"]].tolist() == [1, 2, 2, 1]
    assert table.loc["b", "form"] == [18.0, 33.0, 0.0]
    assert table.loc["d", "form"] == [0.0, 0.0]


def test_single_round_season_has_no_delta(standings, driver_round):
    table = season.standings_table(
        _season(standings, 2023), _season(driver_round, 2023)
    )
    assert table["delta"].isna().all()


def test_summary_and_insights(standings, driver_round):
    info = season.summary(_season(standings), _season(driver_round))
    assert (info["leader"], info["gap"], info["second"]) == (
        "Ana Alpha",
        24.0,
        "Bruno Beta",
    )
    assert (info["winners"], info["races"], info["rounds"]) == (2, 3, 3)
    assert info["last_event"] == "GP Três" and not info["tied"]
    lines = season.insights(_season(standings), _season(driver_round))
    assert lines[0] == "**Ana Alpha** lidera com 75 pts, 24 à frente de Bruno Beta."
    assert (
        lines[1] == "2 vencedores diferentes em 3 corridas; Ana Alpha soma 2 vitórias."
    )
    assert "Ana Alpha, com 75 pts nas últimas 3 rodadas" in lines[2]


def test_title_fight_modes(standings):
    frame = _season(standings)
    gap = season.title_fight(frame, "gap", top=2)
    assert gap["driver_id"].unique().tolist() == ["a", "b"]
    values = gap.pivot(index="round_number", columns="driver_id", values="value")
    assert values["a"].tolist() == [0.0, 1.0, 0.0]  # o líder de cada rodada fica em 0
    assert values["b"].tolist() == [7.0, 0.0, 24.0]
    rank = season.title_fight(frame, "rank", top=None)
    assert set(rank["driver_id"]) == {"a", "b", "c", "d"}
    assert rank.loc[rank["driver_id"].eq("b"), "value"].tolist() == [2, 1, 2]


def test_constructors_sum_race_and_sprint(bronze):
    table = season.constructors(_season(bronze, column="Year")).set_index("team")
    assert table["points"].to_dict() == {"Blue": 126.0, "Green": 33.0}


def test_constructors_group_renamed_teams_by_id(bronze):
    sessions = _season(bronze, column="Year").copy()
    first = sessions["RoundNumber"].eq(1) & sessions["TeamId"].eq("blue")
    sessions.loc[first, ["TeamName", "TeamColor"]] = ["Blue Racing", ""]
    table = season.constructors(sessions).set_index("team")
    assert table["points"].to_dict() == {
        "Blue": 126.0,
        "Green": 33.0,
    }  # nome mais recente
    assert table.loc["Blue", "color"] != "#8a8a84"  # cor da sessão mais recente com cor


def test_calendar_labels_winners_and_sprints(driver_round, bronze):
    calendar = season.calendar(_season(driver_round), _season(bronze, column="Year"))
    assert calendar["label"].tolist() == [
        "R01 · GP Um",
        "R02 · GP Dois",
        "R03 · GP Três",
    ]
    assert calendar["winner"].tolist() == ["Ana Alpha", "Bruno Beta", "Ana Alpha"]
    assert calendar["pole"].tolist() == ["Bruno Beta", "Bruno Beta", "Ana Alpha"]
    assert calendar["sprint"].tolist() == [False, True, False]


def test_race_detail_reasons_intervals_and_kpis(driver_round, bronze):
    results, sessions = _season(driver_round), _season(bronze, column="Year")
    detail = season.race_detail(results, sessions, 3)
    assert detail["position"].tolist() == ["1", "2", "DNF"]
    assert detail["gained"].tolist()[:2] == [0.0, 2.0]
    assert detail["interval"].tolist() == ["1:31:40", "+1 volta", ""]
    assert detail["reason"].tolist() == ["", "", "Colisão"]
    kpis = season.race_kpis(detail)
    assert kpis["winner"] == "Ana Alpha" and kpis["pole_finish"] == "1"
    assert kpis["margin"] is None  # o 2º chegou com volta de atraso
    assert (kpis["dnfs"], kpis["starts"]) == (1, 3)
    assert kpis["best_gain"] == ("Carla Gamma", 2)
    first = season.race_kpis(season.race_detail(results, sessions, 1))
    assert first["margin"] == 2.5 and first["pole"] == "Bruno Beta"
    assert first["pole_finish"] == "2"


def test_reason_translates_and_ignores_finishers():
    assert season.reason("Engine") == "Motor"
    assert season.reason("+2 Laps") == ""
    assert season.reason("Finished") == ""
    assert season.reason(None) == ""
    assert season.reason(float("nan")) == ""
    assert season.reason("Something new") == "Something new"


def test_results_matrix(standings, driver_round):
    matrix = season.results_matrix(_season(driver_round), _season(standings))
    assert matrix.drivers == ["ALP", "BET", "GAM", "DEL"]
    assert matrix.rounds == ["R01", "R02", "R03"]
    assert matrix.positions[0] == [1.0, 2.0, 1.0]
    assert matrix.labels[1] == ["2", "1", "DNF"]
    assert matrix.labels[3] == ["", "DNS", ""]
    assert matrix.events == ["GP Um", "GP Dois", "GP Três"]


def test_retirements_keep_only_specific_reasons(bronze):
    table = season.retirements(_season(bronze, column="Year"))
    assert set(table["reason"]) == {"Motor", "Colisão"}  # "Did not start" é genérico
    generic = _season(bronze, column="Year").assign(Status="Retired")
    assert season.retirements(generic).empty


def test_dnfs_by_team(driver_round):
    table = season.dnfs_by_team(_season(driver_round))
    assert table[["team", "dnfs", "starts"]].values.tolist() == [
        ["Blue", 1, 6],
        ["Green", 1, 3],
    ]


def test_situation_does_not_repeat():
    assert season.situation("Abandono", "Abandono") == "Abandono"
    assert season.situation("Abandono", "Motor") == "Abandono · Motor"
    assert season.situation("Concluiu", "") == "Concluiu"


def test_empty_inputs_do_not_break():
    empty = pd.DataFrame(columns=["round_number"])
    assert season.standings_table(empty, empty).empty
    assert season.summary(empty, empty) == {}
