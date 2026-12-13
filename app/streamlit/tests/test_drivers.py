from paddock import drivers


def _2024(frame):
    return frame[frame["season"].eq(2024)]


def test_profile(standings, driver_round):
    profile = drivers.profile(_2024(standings), _2024(driver_round), "b")
    assert (profile["rank"], profile["points"], profile["gap"]) == (2, 51.0, 24.0)
    assert (profile["wins"], profile["podiums"], profile["poles"], profile["dnfs"]) == (
        1,
        2,
        2,
        1,
    )
    assert profile["starts"] == 3
    assert profile["avg_finish"] == 1.5
    assert round(profile["avg_grid"], 3) == 1.333
    assert profile["cumulative"] == [18.0, 51.0, 51.0]


def test_teammates_and_head_to_head(driver_round):
    results = _2024(driver_round)
    assert drivers.teammates(results, "a") == ["b"]
    assert drivers.teammates(results, "c") == ["d"]
    duel = drivers.head_to_head(results, "a", "b", same_team=True)
    assert duel["races"] == 3
    assert duel["race"] == (2, 1)
    assert duel["grid"] == (1, 2)
    assert duel["points"] == (68.0, 43.0)
    rows = drivers.duel_rows(duel)
    assert rows["metric"].tolist()[0] == "À frente na corrida"


def test_head_to_head_across_teams_skips_missing_grid(driver_round):
    duel = drivers.head_to_head(_2024(driver_round), "a", "d")
    assert duel["races"] == 1  # só a R2
    assert duel["race"] == (1, 0)
    assert duel["grid"] == (0, 0)  # d não largou: sem grid para comparar
    assert drivers.head_to_head(_2024(driver_round), "a", "zz") == {"races": 0}


def test_race_by_race_and_cumulative(standings, driver_round):
    races = drivers.race_by_race(_2024(driver_round), "b")
    assert races["position"].tolist() == ["2", "1", "DNF"]
    frame = drivers.cumulative(_2024(standings), ["b", "a"])
    assert frame["driver_id"].unique().tolist() == ["b", "a"]


def test_recent_form_uses_rounds_windows(abt):
    form = drivers.recent_form(abt.iloc[0])
    assert form["window"].tolist()[0] == "Últimas 5 rodadas"
    assert form.loc[0, "Vitórias"] == 5.0


def test_career(standings, driver_round):
    table = drivers.career(
        standings[standings["driver_id"].eq("a")],
        driver_round[driver_round["driver_id"].eq("a")],
    )
    assert table["season"].tolist() == [2023, 2024]
    assert table["rank"].tolist() == [2, 1]
    assert table["wins"].tolist() == [0, 2]
    assert table["podiums"].tolist() == [1, 3]
    assert table["starts"].tolist() == [1, 3]
