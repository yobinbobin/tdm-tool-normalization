"""Проверка локального импорта и API на синтетических данных."""
import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from tdm import intake
from tdm.workspace import create_app


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "test.sqlite3"
        intake.initialize(self.db)
        self.content = "ID;Название\n00017;Фреза\n00018;Сверло\n".encode("utf-8")
        self.partial = "ID;Название\n00017;Фреза\n".encode("utf-8")

    def test_preview_does_not_save(self):
        r = intake.preview(self.db, "ERP_1C", "plant-1", "test.csv", self.content)
        self.assertEqual(r["rows"][1][0], "00017")
        self.assertIsNone(r["duplicate_id"])
        self.assertEqual(intake.state(self.db)["counts"]["imports"], 0)

    def test_exact_repeat_rename_and_scope(self):
        a = intake.accept(self.db, "ERP_1C", "plant-1", "a.csv", self.content)
        p = intake.preview(self.db, "ERP_1C", "plant-1", "renamed.csv", self.content)
        self.assertEqual(p["duplicate_id"], a["id"])
        b = intake.accept(self.db, "ERP_1C", "plant-1", "renamed.csv", self.content)
        self.assertEqual(b["id"], a["id"])
        self.assertEqual(b["outcome"], "duplicate")
        c = intake.accept(self.db, "ERP_1C", "plant-2", "a.csv", self.content)
        self.assertNotEqual(c["id"], a["id"])
        d = intake.accept(self.db, "CAM_SHOP", "plant-1", "a.csv", self.content)
        self.assertNotEqual(d["id"], a["id"])
        self.assertEqual(intake.state(self.db)["counts"], {"imports": 3, "originals": 1, "duplicates": 1})
        self.assertEqual(intake.get_original(self.db, a["id"])[1], self.content)

    def test_partial_and_changed_files_are_not_merged(self):
        a = intake.accept(self.db, "ERP_1C", "plant", "a.csv", self.content)
        b = intake.accept(self.db, "ERP_1C", "plant", "a.csv", self.partial)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(intake.get_original(self.db, a["id"])[1], self.content)
        self.assertEqual(intake.get_original(self.db, b["id"])[1], self.partial)
        self.assertEqual(intake.state(self.db)["counts"]["imports"], 2)

    def test_concurrent_repeat(self):
        def run(_):
            return intake.accept(self.db, "ERP_1C", "plant", "a.csv", self.content)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(4)))
        self.assertEqual(len({r["id"] for r in results}), 1)
        self.assertEqual(sum(r["outcome"] == "accepted" for r in results), 1)
        self.assertEqual(intake.state(self.db)["counts"]["duplicates"], 3)

    def test_formats(self):
        wb = Workbook()
        wb.active.append(["ID", "value"])
        wb.active.append(["00017", "=1+2"])
        wb.create_sheet("Second")
        raw = io.BytesIO()
        wb.save(raw)
        wb.close()
        xlsx = intake.inspect_file("test.xlsx", raw.getvalue())
        self.assertEqual(xlsx["rows"][1], ["00017", "=1+2"])
        self.assertEqual(len(xlsx["details"]["sheets"]), 2)
        dat = intake.inspect_file("test.dat", b"#CLASS TEST\nFORMAT A B\nDATA X Y")
        self.assertEqual(dat["rows"][2], ["DATA X Y"])

    def test_invalid_inputs(self):
        for name, data in [("bad.xlsx", b"invalid"), ("bad.exe", b"xxx"),
                           ("empty.csv", b""), ("binary.dat", b"\x00")]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                intake.accept(self.db, "ERP_1C", "plant", name, data)
        with self.assertRaises(ValueError):
            intake.accept(self.db, "ERP_1C", " ", "a.csv", self.content)
        self.assertEqual(intake.state(self.db)["counts"]["imports"], 0)

    def test_http_workflow(self):
        with TestClient(create_app(self.db), base_url="http://127.0.0.1") as client:
            args = {"data": {"source": "ERP_1C", "scope": "plant"},
                    "files": {"file": ("sample.csv", self.content, "text/csv")}}
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/assets/workspace.js").status_code, 200)
            self.assertEqual(client.get("/assets/workspace.css").status_code, 200)
            self.assertEqual(client.post("/api/preview", **args).status_code, 403)
            headers = {"X-TDM-Local": "1"}
            p = client.post("/api/preview", headers=headers, **args)
            self.assertEqual(p.status_code, 200, p.text)
            self.assertEqual(client.get("/api/state").json()["counts"]["imports"], 0)
            r = client.post("/api/imports", headers=headers, **args)
            self.assertEqual(r.status_code, 200, r.text)
            id_ = r.json()["id"]
            self.assertEqual(client.get(f"/api/imports/{id_}/original").content, self.content)
            self.assertEqual(client.get(f"/api/imports/{id_}").status_code, 200)
            self.assertEqual(client.get("/api/imports/999").status_code, 404)
            self.assertEqual(client.post("/api/imports", headers=headers, **args).json()["outcome"], "duplicate")


if __name__ == "__main__":
    unittest.main()
