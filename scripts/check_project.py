"""Единая проверка рабочего окружения и сборка макета."""
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.version_info < (3, 11):
        raise SystemExit("Требуется Python 3.11 или новее.")
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise SystemExit("Требуется SQLite 3.37+ для STRICT-таблиц.")
    with sqlite3.connect(":memory:") as db:
        if db.execute("SELECT json_valid('{}')").fetchone()[0] != 1:
            raise SystemExit("SQLite должен поддерживать JSON.")
    for script in ("tests/verify_model.py", "tests/verify_samples.py", "scripts/build_demo.py"):
        subprocess.run([sys.executable, str(ROOT / script)], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_intake.py", "-v"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_live_api.py", "-v"], cwd=ROOT, check=True)
    html = ROOT / "build" / "TDM_review.html"
    if not html.is_file():
        raise SystemExit("HTML-макет не создан.")
    if "__DATA__" in html.read_text(encoding="utf-8"):
        raise SystemExit("Данные не встроены в HTML-макет.")
    print("Окружение, схема и сборка макета: OK.")


if __name__ == "__main__":
    main()
