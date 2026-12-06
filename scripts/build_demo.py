"""Собирает автономную HTML-страницу из шаблона и учебных примеров."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
OUTPUT = ROOT / "build" / "TDM_review.html"


def main():
    template = (DEMO / "review_template.html").read_text(encoding="utf-8")
    examples = json.loads((DEMO / "examples.json").read_text(encoding="utf-8"))
    embedded_json = json.dumps(examples, ensure_ascii=False, indent=2)
    # Значение из JSON не должно закрыть HTML-тег script.
    embedded_json = embedded_json.replace("<", "\\u003c")
    if template.count("__DATA__") != 1:
        raise ValueError("Шаблон должен содержать один маркер __DATA__.")
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(template.replace("__DATA__", embedded_json), encoding="utf-8")
    print(f"Макет собран: {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
