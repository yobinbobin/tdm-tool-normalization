"""Проверяет, что тестовая выборка согласована со схемой хранения."""

import csv
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "demo" / "samples"
STATUSES = {"ok", "warning", "error"}
CLASSES = {"ENDMILL_SOLID", "INSERT_ISO", "DRILL_TWIST"}


def read_csv(name):
    path = SAMPLES / name
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=";"))


def key_of(row):
    return (row["source_sys"], row["row_number"])


def check_input(rows):
    seen = set()
    for row in rows:
        assert row["raw_name"].strip(), f"пустое наименование: {key_of(row)}"
        assert row["source_sys"] in {"ERP_1C", "PLM_XML", "CAM_SHOP", "VENDOR_CATALOG"}, row
        assert int(row["row_number"]) > 0, row
        assert key_of(row) not in seen, f"повтор строки: {key_of(row)}"
        seen.add(key_of(row))
        assert row["source_id"] == row["source_id"].strip(), row
        assert row["source_id"], f"нет исходного идентификатора: {key_of(row)}"
        params = json.loads(row["raw_params_json"])
        assert isinstance(params, dict), f"raw_params_json не объект: {key_of(row)}"


def check_expected(rows):
    for row in rows:
        where = key_of(row)
        status = row["status"]
        assert status in STATUSES, f"неизвестный статус {status}: {where}"

        class_code = row["class_code"]
        if status == "error":
            assert class_code == "", f"у ошибки не должно быть класса: {where}"
            assert row["normalized_name"] == "", f"у ошибки не должно быть имени: {where}"
            assert row["normalized_params_json"] == "", f"у ошибки не должно быть параметров: {where}"
        else:
            assert class_code in CLASSES, f"класс вне схемы {class_code}: {where}"
            assert row["normalized_name"].strip(), f"пустое каноническое имя: {where}"
            params = json.loads(row["normalized_params_json"])
            assert isinstance(params, dict), f"normalized_params_json не объект: {where}"
            assert params.get("DC") is not None, f"нет диаметра: {where}"
            for name, value in params.items():
                assert value is None or isinstance(value, (int, float, str)), f"{name}={value!r}"
                assert not isinstance(value, float) or not value.is_integer(), (
                    f"целое записано как {value!r}: {where}"
                )

        issues = json.loads(row["issues_json"])
        assert isinstance(issues, list), f"issues_json не массив: {where}"
        if status == "ok":
            assert issues == [], f"успешная строка с замечаниями: {where}"
        else:
            assert issues, f"нет замечаний при статусе {status}: {where}"
        for issue in issues:
            assert set(issue) == {"field", "code", "message"}, f"состав замечания: {where}"
            assert issue["message"].strip(), f"пустое пояснение: {where}"

        assert row["case_type"].strip(), f"не указан тип случая: {where}"


def main():
    source_rows = read_csv("endmills_input.csv")
    expected_rows = read_csv("endmills_expected.csv")
    check_input(source_rows)
    check_expected(expected_rows)

    source_keys = {key_of(row) for row in source_rows}
    expected_keys = {key_of(row) for row in expected_rows}
    assert source_keys == expected_keys, (
        f"наборы строк расходятся: только во входе {source_keys - expected_keys}, "
        f"только в ожиданиях {expected_keys - source_keys}"
    )

    counts = {}
    for row in expected_rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print(
        f"Выборка проверена: {len(source_rows)} строк, "
        f"ok {counts.get('ok', 0)}, warning {counts.get('warning', 0)}, "
        f"error {counts.get('error', 0)}."
    )


if __name__ == "__main__":
    main()