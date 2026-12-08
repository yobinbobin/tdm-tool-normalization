"""Безопасный предварительный импорт: архив оригиналов, не дедупликация инструментов."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import zipfile
from contextlib import contextmanager, closing
from pathlib import Path

from openpyxl import load_workbook

MAX_BYTES = 20 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024
SAMPLE_ROWS = 25
SAMPLE_COLS = 30
SOURCES = {"ERP_1C", "NX_CAM", "CAM_SHOP", "PLM_XML", "VENDOR_CATALOG"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS intake_blob (
    sha256 TEXT PRIMARY KEY,
    data BLOB NOT NULL,
    byte_count INTEGER NOT NULL CHECK(byte_count > 0)
);
CREATE TABLE IF NOT EXISTS intake_import (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    scope TEXT NOT NULL,
    sha256 TEXT NOT NULL REFERENCES intake_blob(sha256),
    file_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    preview_json TEXT NOT NULL CHECK(json_valid(preview_json)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(source, scope, sha256)
);
CREATE TABLE IF NOT EXISTS intake_attempt (
    id INTEGER PRIMARY KEY,
    import_id INTEGER NOT NULL REFERENCES intake_import(id),
    file_name TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('accepted','duplicate')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
"""


def validate_meta(source: str, scope: str, filename: str) -> tuple[str, str, str]:
    scope = scope.strip()
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if source not in SOURCES:
        raise ValueError("Выберите известный тип источника.")
    if not scope or len(scope) > 160:
        raise ValueError("Укажите область источника (до 160 символов).")
    if not filename or len(filename) > 240 or any(ord(c) < 32 for c in filename):
        raise ValueError("Недопустимое имя файла.")
    return source, scope, filename


def text_decode(data: bytes):
    if b"\x00" in data:
        raise ValueError("Текстовый файл содержит нулевые байты.")
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    raise ValueError("Не удалось определить поддерживаемую кодировку.")


def cell_text(value):
    if value is None:
        return ""
    return str(value)[:500]


def inspect_file(filename: str, data: bytes) -> dict:
    if not data:
        raise ValueError("Файл пуст.")
    if len(data) > MAX_BYTES:
        raise ValueError("Файл превышает лимит 20 МиБ.")
    ext = Path(filename).suffix.lower()
    warnings = ["Предпросмотр ограничен первыми строками; это не полная проверка инженерных данных."]
    rows = []
    extra = {}
    if ext == ".csv":
        content, encoding = text_decode(data)
        try:
            dialect = csv.Sniffer().sniff(content[:8192], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        try:
            for i, row in enumerate(csv.reader(io.StringIO(content), dialect, strict=True)):
                if i == SAMPLE_ROWS:
                    break
                rows.append([cell_text(v) for v in row[:SAMPLE_COLS]])
        except csv.Error as exc:
            raise ValueError("Не удалось прочитать первые строки CSV.") from exc
        extra = {"encoding": encoding, "delimiter": dialect.delimiter}
        warnings.append("Столбцы и заголовки не сопоставлены с атрибутами инструмента.")
        if encoding != "utf-8-sig":
            warnings.append("Кодировка CP1251 выбрана предварительно; проверьте текст.")
    elif ext == ".dat":
        content, encoding = text_decode(data)
        rows = [[cell_text(line)] for line in content.splitlines()[:SAMPLE_ROWS]]
        extra = {"encoding": encoding}
        warnings.append("DAT показан как исходный текст. Разбор классов FORMAT/DATA подключается отдельно.")
    elif ext == ".xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if len(infos) > 10000 or sum(i.file_size for i in infos) > MAX_UNPACKED:
                    raise ValueError("Слишком большой распакованный XLSX.")
                if "[Content_Types].xml" not in archive.namelist():
                    raise ValueError("Файл не является книгой XLSX.")
            with closing(load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)) as book:
                names = book.sheetnames
                if not names:
                    raise ValueError("В книге нет листов.")
                sheet = book[names[0]]
                for row in sheet.iter_rows(min_row=1, max_row=SAMPLE_ROWS, max_col=SAMPLE_COLS, values_only=True):
                    rows.append([cell_text(v) for v in row])
                while rows and not any(rows[-1]):
                    rows.pop()
                width = max((i + 1 for row in rows for i, v in enumerate(row) if v), default=1)
                rows = [r[:width] for r in rows]
                extra = {"sheets": names, "preview_sheet": names[0]}
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Не удалось прочитать книгу XLSX.") from exc
        warnings.append("Показан первый лист. Формулы не выполняются; форматирование ячеек не интерпретируется. Оригинальная книга сохранится целиком.")
    else:
        raise ValueError("На данном этапе поддерживаются CSV, XLSX и DAT. PLM XML ожидает образец.")
    if not rows or not any(any(v.strip() for v in row) for row in rows):
        warnings.append("В области предварительного просмотра нет непустых значений.")
    return {"kind": ext[1:], "sha256": hashlib.sha256(data).hexdigest(),
            "byte_count": len(data), "rows": rows, "details": extra, "warnings": warnings}


@contextmanager
def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    with connect(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)


def duplicate_id(path, source, scope, sha256):
    with connect(path) as db:
        row = db.execute("SELECT id FROM intake_import WHERE source=? AND scope=? AND sha256=?",
                         (source, scope, sha256)).fetchone()
        return row["id"] if row else None


def preview(path, source, scope, filename, data):
    source, scope, filename = validate_meta(source, scope, filename)
    result = inspect_file(filename, data)
    result.update(source=source, scope=scope, file_name=filename,
                  duplicate_id=duplicate_id(path, source, scope, result["sha256"]))
    return result


def accept(path, source, scope, filename, data):
    # Повторно проверяем полученные байты; не доверяем результату из браузера.
    info = preview(path, source, scope, filename, data)
    source, scope, filename = info["source"], info["scope"], info["file_name"]
    sha = info["sha256"]
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO intake_blob VALUES (?,?,?)", (sha, data, len(data)))
        old = db.execute("SELECT id FROM intake_import WHERE source=? AND scope=? AND sha256=?",
                         (source, scope, sha)).fetchone()
        if old:
            import_id, outcome = old["id"], "duplicate"
        else:
            import_id = db.execute(
                "INSERT INTO intake_import(source,scope,sha256,file_name,kind,preview_json) VALUES (?,?,?,?,?,?)",
                (source, scope, sha, filename, info["kind"], json.dumps(info, ensure_ascii=False))
            ).lastrowid
            outcome = "accepted"
        db.execute("INSERT INTO intake_attempt(import_id,file_name,outcome) VALUES (?,?,?)",
                   (import_id, filename, outcome))
    return {"id": import_id, "outcome": outcome, "sha256": sha}


def state(path):
    with connect(path) as db:
        imports = [dict(r) for r in db.execute(
            """SELECT i.id,i.source,i.scope,i.sha256,i.file_name,i.kind,i.created_at,b.byte_count
            FROM intake_import i JOIN intake_blob b USING(sha256) ORDER BY i.id DESC LIMIT 100""")]
        attempts = [dict(r) for r in db.execute(
            """SELECT a.id,a.import_id,a.file_name,a.outcome,a.created_at,i.source,i.scope
            FROM intake_attempt a JOIN intake_import i ON i.id=a.import_id ORDER BY a.id DESC LIMIT 100""")]
        counts = dict(db.execute("""SELECT
            (SELECT count(*) FROM intake_import) AS imports,
            (SELECT count(*) FROM intake_blob) AS originals,
            (SELECT count(*) FROM intake_attempt WHERE outcome='duplicate') AS duplicates
            """).fetchone())
    return {"imports": imports, "attempts": attempts, "counts": counts}


def get_import(path, import_id):
    with connect(path) as db:
        row = db.execute("SELECT * FROM intake_import WHERE id=?", (import_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["preview"] = json.loads(result.pop("preview_json"))
        return result


def get_original(path, import_id):
    with connect(path) as db:
        row = db.execute("""SELECT i.file_name,b.data FROM intake_import i
                         JOIN intake_blob b USING(sha256) WHERE i.id=?""", (import_id,)).fetchone()
        return (row["file_name"], row["data"]) if row else None
