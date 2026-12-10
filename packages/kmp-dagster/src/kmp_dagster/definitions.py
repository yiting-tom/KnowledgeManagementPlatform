"""Dagster 的 code location：dagster dev -m kmp_dagster.definitions

KMP_PLUGINS：要裝的內建 plugin（plugins/ 下的目錄名稱，以逗號分隔）；沒有設定時裝全部（需要 gateway 的設定）。
KMP_DAGSTER_PROJECTS：觸發用 sensor 只看這些 data project（以逗號分隔）；沒有設定時看全部。
"""
from . import definitions, env_list

defs = definitions(env_list("KMP_PLUGINS"), env_list("KMP_DAGSTER_PROJECTS"))
