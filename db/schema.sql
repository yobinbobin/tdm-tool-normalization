PRAGMA foreign_keys = ON;

BEGIN;

CREATE TABLE import_batch (
    id          INTEGER PRIMARY KEY,
    source_sys  TEXT NOT NULL CHECK (source_sys IN ('ERP_1C', 'PLM_XML', 'CAM_SHOP', 'VENDOR_CATALOG')),
    file_name   TEXT NOT NULL CHECK (length(trim(file_name)) > 0),
    imported_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

CREATE TABLE source_record (
    id              INTEGER PRIMARY KEY,
    batch_id        INTEGER NOT NULL REFERENCES import_batch(id),
    row_number      INTEGER NOT NULL CHECK (row_number > 0),
    source_id       TEXT,
    shop_dept       TEXT,
    raw_name        TEXT NOT NULL,
    vendor_code     TEXT,
    raw_brand       TEXT,
    raw_params_json TEXT NOT NULL DEFAULT '{}'
        CHECK (json_valid(raw_params_json) AND json_type(raw_params_json) = 'object'),
    UNIQUE (batch_id, row_number),
    UNIQUE (batch_id, id)
) STRICT;

-- Повторный запуск получает свой ID. Результаты прежнего запуска сохраняются.
CREATE TABLE normalization_run (
    id            INTEGER PRIMARY KEY,
    batch_id      INTEGER NOT NULL REFERENCES import_batch(id),
    rules_version TEXT NOT NULL CHECK (length(trim(rules_version)) > 0),
    started_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (batch_id, id)
) STRICT;

CREATE TABLE normalization_result (
    batch_id                INTEGER NOT NULL,
    run_id                  INTEGER NOT NULL,
    source_record_id        INTEGER NOT NULL,
    status                  TEXT NOT NULL CHECK (status IN ('ok', 'warning', 'error')),
    normalized_name         TEXT,
    class_code              TEXT CHECK (class_code IN ('ENDMILL_SOLID', 'INSERT_ISO', 'DRILL_TWIST')),
    normalized_params_json  TEXT
        CHECK (normalized_params_json IS NULL OR (
            json_valid(normalized_params_json) AND json_type(normalized_params_json) = 'object'
        )),
    issues_json             TEXT NOT NULL DEFAULT '[]'
        CHECK (json_valid(issues_json) AND json_type(issues_json) = 'array'),
    PRIMARY KEY (run_id, source_record_id),
    FOREIGN KEY (batch_id, run_id) REFERENCES normalization_run(batch_id, id),
    FOREIGN KEY (batch_id, source_record_id) REFERENCES source_record(batch_id, id),
    CHECK (
        (status = 'error' AND normalized_name IS NULL AND class_code IS NULL AND normalized_params_json IS NULL)
        OR (status IN ('ok', 'warning') AND normalized_name IS NOT NULL AND length(trim(normalized_name)) > 0
            AND class_code IS NOT NULL AND normalized_params_json IS NOT NULL)
    ),
    CHECK (
        (status = 'ok' AND json_array_length(issues_json) = 0)
        OR (status IN ('warning', 'error') AND json_array_length(issues_json) > 0)
    )
) STRICT;

CREATE VIEW record_comparison AS
SELECT
    batch.id AS batch_id, batch.source_sys, batch.file_name,
    raw.id AS source_record_id, raw.row_number, raw.source_id, raw.shop_dept,
    raw.raw_name, raw.vendor_code, raw.raw_brand, raw.raw_params_json,
    run.id AS run_id, run.rules_version, result.status, result.normalized_name,
    result.class_code, result.normalized_params_json, result.issues_json
FROM normalization_result AS result
JOIN source_record AS raw ON raw.batch_id = result.batch_id AND raw.id = result.source_record_id
JOIN normalization_run AS run ON run.batch_id = result.batch_id AND run.id = result.run_id
JOIN import_batch AS batch ON batch.id = result.batch_id;

COMMIT;
