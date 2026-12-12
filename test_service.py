import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import service


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "themes.db"
        service.initialize(self.db)
        self.api = service.api(self.db)
        self.m = json.loads(Path("examples/theme.json").read_text(encoding="utf-8"))

    def request(self, path="/v1/catalog", tag="", method="GET"):
        def start(status, headers):
            self.status = int(status[:3])
            self.headers = dict(headers)
        return b"".join(self.api(dict(PATH_INFO=path, REQUEST_METHOD=method, HTTP_IF_NONE_MATCH=tag), start))

    def test_release_update_and_withdraw(self):
        self.assertEqual(json.loads(self.request())["items"], [])
        self.assertEqual(service.publish(self.db, self.m), 1)
        self.assertEqual(json.loads(self.request())["items"][0]["manifest"], self.m)
        etag = self.headers["ETag"]
        self.assertEqual(self.request(tag=etag), b"")
        self.assertEqual(self.status, 304)
        self.assertEqual(service.publish(self.db, dict(self.m, version=2)), 2)
        self.assertEqual(json.loads(self.request(tag=etag))["revision"], 2)
        service.visibility(self.db, self.m["id"], False)
        self.assertFalse(json.loads(self.request())["items"][0]["listed"])
        service.visibility(self.db, self.m["id"], True)
        self.assertTrue(json.loads(self.request())["items"][0]["listed"])

    def test_design_requires_a_listed_current_release(self):
        key = self.m["id"]
        route = f"/v1/designs/{key}/1"
        service.publish(self.db, self.m)
        self.request(route)
        self.assertEqual(self.status, 404)
        body = service.encode({"schema": 1, "layers": [], "resources": {}})
        with service.closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO design_releases VALUES(?,1,?)", (key, body))
        self.assertEqual(self.request(route), body)
        tag = self.headers["ETag"]
        self.assertEqual(self.request(route, tag), b"")
        self.assertEqual(self.status, 304)
        self.assertEqual(self.request(route, method="HEAD"), b"")
        self.assertEqual(self.headers["Content-Length"], str(len(body)))
        service.visibility(self.db, key, False)
        self.request(route, tag)
        self.assertEqual(self.status, 404)
        service.visibility(self.db, key, True)
        self.assertEqual(self.request(route), body)
        service.publish(self.db, dict(self.m, version=2))
        self.request(route)
        self.assertEqual(self.status, 404)

    def test_all_examples(self):
        for path in Path("examples").glob("*.json"):
            service.publish(self.db, json.loads(path.read_text(encoding="utf-8")))

    def test_invalid_writes_never_replace_catalog(self):
        service.publish(self.db, self.m)
        original = self.request()
        for changes in [{}, {"id": "local.builtin"}, {"version": True}, {"id": "../escape"},
                        {"version": 2, "renderer": "js"}, {"script": "anything"}, {"title": "\n"}]:
            with self.assertRaises(ValueError):
                service.publish(self.db, dict(self.m, **changes))
            self.assertEqual(self.request(), original)
        with self.assertRaises(ValueError):
            service.publish(self.db, dict(self.m, version=2), {"extra": b"x"})
        self.assertEqual(self.request(), original)

    def test_transaction_rolls_back(self):
        from unittest.mock import patch
        with patch.object(service, "snapshot", side_effect=ValueError):
            with self.assertRaises(ValueError):
                service.publish(self.db, self.m)
        self.assertEqual(service.publish(self.db, self.m), 1)
        with service.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM releases").fetchone()[0], 1)

    def test_read_only(self):
        self.request(method="POST")
        self.assertEqual(self.status, 405)
        self.request("/v1/assets/../db")
        self.assertEqual(self.status, 404)
        self.assertEqual(self.request(method="HEAD"), b"")
        self.assertEqual(self.status, 200)

    def test_renderers_and_options(self):
        service.publish(self.db, self.m)
        with self.assertRaises(ValueError):
            service.publish(self.db, dict(self.m, version=2, renderer="ultimate.ribbon"))
        for options in [dict(blurStrength=True), dict(panel="#00000000"), dict(blurBrightness=101),
                        dict(cornerRadiusDp=12), dict(script="test")]:
            with self.assertRaises(ValueError):
                service.publish(self.db, dict(self.m, version=2, options=options))

    def test_outer_rollback(self):
        with service.closing(sqlite3.connect(self.db)) as db:
            db.execute("BEGIN IMMEDIATE")
            service.publish(db, self.m)
            db.rollback()
        self.assertEqual(json.loads(self.request())["revision"], 0)
