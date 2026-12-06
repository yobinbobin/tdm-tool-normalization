"""Загружает учебную выборку в SQLite и проверяет схему хранения."""

import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def expect_integrity_error(db, sql, parameters=()):
    try:
        db.execute(sql, parameters)
    except sqlite3.IntegrityError:
        return
    raise AssertionError(f"Ограничение не сработало: {sql}")


def main():
    demo = json.loads((ROOT / "demo" / "examples.json").read_text(encoding="utf-8"))
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
    batch_id = db.execute(
        "INSERT INTO import_batch(source_sys, file_name) VALUES (?, ?)",
        (demo["source_sys"], demo["file_name"]),
    ).lastrowid
    run_id = db.execute(
        "INSERT INTO normalization_run(batch_id, rules_version) VALUES (?, ?)",
        (batch_id, demo["rules_version"]),
    ).lastrowid

    for record in demo["records"]:
        source_record_id = db.execute(
            """INSERT INTO source_record(batch_id, row_number, source_id, raw_name, raw_params_json)
               VALUES (?, ?, ?, ?, ?)""",
            (batch_id, record["row_number"], record["source_id"], record["raw_name"],
             json.dumps(record["raw_params"], ensure_ascii=False)),
        ).lastrowid
        params = record["normalized_params"]
        db.execute(
            """INSERT INTO normalization_result(
                   batch_id, run_id, source_record_id, status, normalized_name,
                   class_code, normalized_params_json, issues_json
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (batch_id, run_id, source_record_id, record["status"], record["normalized_name"],
             record["class_code"], None if params is None else json.dumps(params),
             json.dumps(record["issues"], ensure_ascii=False)),
        )

    query = "SELECT * FROM record_comparison WHERE run_id = ? ORDER BY row_number"
    rows = db.execute(query, (run_id,)).fetchall()
    assert len(rows) == 4
    first, unchanged, warning, failed = rows
    assert first["source_id"] == "00017" and first["raw_name"].startswith("  ")
    assert json.loads(first["raw_params_json"])["DC"] == "10,0 мм"
    assert json.loads(first["normalized_params_json"])["DC"] == 10
    assert unchanged["raw_name"] == unchanged["normalized_name"]
    assert warning["status"] == "warning"
    assert json.loads(warning["normalized_params_json"])["RE"] is None
    assert failed["status"] == "error" and failed["normalized_params_json"] is None
    assert json.loads(failed["issues_json"])[0]["field"] == "DC"
    assert json.loads(failed["raw_params_json"])["DC"] == "десять?"

    retry_id = db.execute(
        "INSERT INTO normalization_run(batch_id, rules_version) VALUES (?, ?)",
        (batch_id, "demo-2"),
    ).lastrowid
    db.execute(
        """INSERT INTO normalization_result
           SELECT batch_id, ?, source_record_id, status, normalized_name,
                  class_code, normalized_params_json, issues_json
           FROM normalization_result WHERE run_id = ?""",
        (retry_id, run_id),
    )
    assert len(db.execute(query, (run_id,)).fetchall()) == 4
    assert len(db.execute(query, (retry_id,)).fetchall()) == 4
    assert db.execute("SELECT count(*) FROM source_record").fetchone()[0] == 4

    foreign_batch = db.execute(
        "INSERT INTO import_batch(source_sys, file_name) VALUES ('ERP_1C', 'other.csv')"
    ).lastrowid
    expect_integrity_error(
        db, "INSERT INTO normalization_result(batch_id, run_id, source_record_id, status, issues_json) VALUES (?, ?, ?, 'error', '[{}]')",
        (foreign_batch, run_id, first["source_record_id"]),
    )
    expect_integrity_error(
        db, "INSERT INTO source_record(batch_id, row_number, raw_name) VALUES (?, ?, '')",
        (batch_id, first["row_number"]),
    )
    expect_integrity_error(
        db, "UPDATE normalization_result SET issues_json = '[]' WHERE run_id = ? AND source_record_id = ?",
        (run_id, failed["source_record_id"]),
    )
    expect_integrity_error(
        db, "UPDATE normalization_result SET normalized_params_json = '[]' WHERE run_id = ? AND source_record_id = ?",
        (run_id, first["source_record_id"]),
    )
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    db.close()
    print("Схема проверена: четыре строки, повторный запуск и ограничения SQLite.")


if __name__ == "__main__":
    main()
