# %%
import os
from datetime import UTC, datetime
from functools import reduce
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from src.spark_session import spark_save_table, spark_session

CURRENT_YEAR = datetime.now(UTC).year

JOIN_COLUMNS = ["dt_ref", "DriverId"]
PATH_QUERIES = os.getenv("PATH_QUERIES", "src/queries")
PATH_SILVER = os.getenv("PATH_SILVER", "data/silver")
PATH_BRONZE = os.getenv("PATH_BRONZE", "data/bronze")


class SilverData:
    def __init__(
        self, *, spark=None, bronze=None, silver=None, year=None, affected_years=None
    ) -> None:
        self._owns_spark = spark is None
        self.spark = spark if spark is not None else spark_session()
        self.bronze = str(bronze or PATH_BRONZE)
        self.silver = str(silver or PATH_SILVER)
        self.year = year or CURRENT_YEAR
        self.affected_years = affected_years
        self.spark_view_table(f"{self.bronze}/results", "results")

    def stop(self):
        if self._owns_spark:
            self.spark.stop()

    def save(self, name, frame):
        path = f"{self.silver}/{name}"
        years = self.affected_years
        if years and (Path(path) / "_delta_log").exists():
            if "dt_ref" in frame.columns:
                predicate = f"year(dt_ref) >= {min(years)}"
            else:
                column = "Year" if "Year" in frame.columns else "season"
                predicate = f"{column} IN ({','.join(map(str, sorted(years)))})"
            # Only isolated candidates are passed with affected_years.
            DeltaTable.forPath(self.spark, path).delete(predicate)
            frame.filter(predicate).write.format("delta").mode("append").save(path)
        else:
            spark_save_table(path, frame)

    def cache_results(self) -> None:
        """Mantém a Bronze em memória durante transformações sequenciais."""
        self.spark.catalog.cacheTable("results")

    def spark_view_table(self, path, table_name):
        table_view = self.spark.read.format("delta").load(path)
        table_view.createOrReplaceTempView(table_name)

    def read_save_query(self, query_name: str) -> None:
        query = self.read_sql_file(query_name)
        df = self.spark.sql(query.format(year_stop=self.year))

        self.save(query_name, df)

    def driver_n_race(self, query_name: str, round: int) -> None:
        query = self.read_sql_file(query_name)
        df = self.spark.sql(
            query.format(
                year_start=min(self.affected_years) if self.affected_years else 0,
                year_stop=self.year,
                last_rounds=round,
            )
        )

        self.save(f"{query_name}_{round}", df)

    def driver_statistics(self, rounds: tuple[int, ...] = (5, 10, 20, 40, 50)) -> None:
        """Calcula todas as janelas reutilizando a sessão e a Bronze em cache."""
        self.cache_results()
        for round in rounds:
            self.driver_n_race(query_name="driver_statistic", round=round)

    def consolidate_drivers_statistic(
        self,
        rounds: tuple[int, ...] = (5, 10, 20, 40, 50),
        table_name: str = "driver_all_statistic",
    ) -> None:
        df_all = []

        for round in rounds:
            self.spark_view_table(
                f"{self.silver}/driver_statistic_{round}", f"driver_statistic_{round}"
            )

            df = self.spark.table(f"driver_statistic_{round}")
            df_all.append(
                self.add_suffix(
                    dataframe=df,
                    suffix=round,
                    join_columns=JOIN_COLUMNS,
                )
            )

        driver_features = reduce(
            lambda left, right: left.join(
                right,
                on=JOIN_COLUMNS,
                how="inner",
            ),
            df_all,
        )
        self.save(table_name, driver_features)

    def add_suffix(
        self,
        dataframe: DataFrame,
        suffix: str,
        join_columns: list[str],
    ) -> DataFrame:

        metric_columns = [
            F.col(column).alias(f"{column}_{suffix}")
            for column in dataframe.columns
            if column not in join_columns
        ]

        return dataframe.select(
            *[F.col(column) for column in join_columns],
            *metric_columns,
        )

    def tb_abt(self):
        champions = "champions"
        drivers = "driver_all_statistic"
        self.spark_view_table(f"{self.silver}/{champions}", f"{champions}")
        self.spark_view_table(f"{self.silver}/{drivers}", f"{drivers}")
        self.read_save_query("tb_abt")

    def analytical_marts(self) -> None:
        """Materializa os contratos analíticos consumidos por produtos de BI."""
        self.read_save_query("mart_driver_round")
        self.spark_view_table(f"{self.silver}/mart_driver_round", "mart_driver_round")
        self.read_save_query("mart_standings")
        self.validate_analytical_marts()

    def validate_analytical_marts(self) -> None:
        """Falha o pipeline quando chaves ou domínios dos marts são inválidos."""
        contracts = {
            "mart_driver_round": (["season", "round_number", "driver_id"], "points"),
            "mart_standings": (
                ["season", "round_number", "driver_id"],
                "cumulative_points",
            ),
        }
        for table_name, (keys, non_negative) in contracts.items():
            frame = self.spark.read.format("delta").load(f"{self.silver}/{table_name}")
            null_condition = reduce(
                lambda left, right: left | right,
                [F.col(column).isNull() for column in keys],
            )
            has_null_key = frame.filter(null_condition).limit(1).count() > 0
            has_duplicate_key = (
                frame.groupBy(*keys).count().filter(F.col("count") > 1).limit(1).count()
                > 0
            )
            has_negative_metric = (
                frame.filter(F.col(non_negative) < 0).limit(1).count() > 0
            )
            if has_null_key or has_duplicate_key or has_negative_metric:
                raise ValueError(
                    f"Data contract failed for {table_name}: "
                    f"null_key={has_null_key}, duplicate_key={has_duplicate_key}, "
                    f"negative_{non_negative}={has_negative_metric}"
                )

    def read_sql_file(self, query_name):
        with open(f"{PATH_QUERIES}/{query_name}.sql", "r") as file:
            query = file.read()
        return query


def main():
    silver_data = SilverData()

    silver_data.read_save_query("champions")

    # silver_data = SilverData()
    silver_data.driver_statistics()

    # silver_data = SilverData()
    (silver_data.consolidate_drivers_statistic())

    # silver_data = SilverData()
    silver_data.tb_abt()
    silver_data.analytical_marts()


# %%
if __name__ == "__main__":
    main()
# %%
