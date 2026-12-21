#!/usr/bin/env python3
"""A backend that carries `sse_c_key` gets the key on every put and get; a backend without one gets none.

    python3 -m unittest discover -s tests        (needs requirements.txt + requirements-test.txt)

Real routes through FastAPI's TestClient over recording fakes (as test_tenant_destination.py). What a real
server does with the key (refuses a get without it or with a wrong one; keeps no readable bytes on disk) was
measured on Garage v2.5.0; this file proves the service always hands it over, and
that a malformed key stops the service before it can write a blob nobody can read.
"""
import base64
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

KEY = bytes(range(32))
os.environ.update({
    "STORAGE_DB_DSN": "dbname=none", "MINIO_ACCESS_KEY": "k", "MINIO_SECRET_KEY": "s",
    "MINIO_BUCKET": "default-bucket", "STORAGE_TENANT_LOOKUP_URL": "http://127.0.0.1:1/tenants",
    "STORAGE_BACKENDS_JSON": json.dumps({"sealed": {"endpoint_url": "http://127.0.0.1:1", "access_key": "a",
                                                    "secret_key": "b", "bucket": "sealed-bucket",
                                                    "sse_c_key": base64.b64encode(KEY).decode()}}),
})

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RECORD = []


class _Cur:
    def __init__(self, bucket):
        self._row, self._bucket = None, bucket

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        s = " ".join(sql.split())
        if s.startswith("INSERT INTO content"):
            self._row = {"uuid": "c0ffee00-0000-0000-0000-000000000001"}
        elif "FROM content c" in s or s.startswith("SELECT * FROM files"):
            self._row = {"uuid": "h1", "sha1": "a" * 40, "bucket": self._bucket, "content_uuid": "c1",
                         "object_key": "ab/x", "compression": None, "original_filename": "f",
                         "content_type": "text/plain", "system_id": "demo"}
        else:
            self._row = None

    def fetchone(self):
        return self._row


class _Conn:
    bucket = "sealed-bucket"

    def cursor(self):
        return _Cur(self.bucket)

    def commit(self):
        pass

    def close(self):
        pass


class _S3:
    def __init__(self, name):
        self.name = name

    def put_object(self, **kw):
        RECORD.append(("put", self.name, kw))

    def get_object(self, **kw):
        RECORD.append(("get", self.name, kw))

        class _B:
            def read(self):
                return b"bytes"
        return {"Body": _B()}


CONN = _Conn()
ID = {"X-Client-Identity": "CN=demo@dev"}
client = TestClient(main.app)


class SseC(unittest.TestCase):
    def setUp(self):
        # Installed per test: the test modules share one imported `main`, and another module installs its own
        # fakes at import. The key is parsed by the service's own _sse_c, as at start.
        RECORD.clear()
        self._saved = (main.db, main._BACKENDS, main._CLIENT_BY_BUCKET, main._SSE_BY_BUCKET)
        main.db = lambda: CONN
        main._BACKENDS = {"default": (_S3("default"), "default-bucket"), "sealed": (_S3("sealed"), "sealed-bucket")}
        main._CLIENT_BY_BUCKET = {"default-bucket": main._BACKENDS["default"][0],
                                  "sealed-bucket": main._BACKENDS["sealed"][0]}
        main._SSE_BY_BUCKET = {"sealed-bucket": main._sse_c(base64.b64encode(KEY).decode(), "sealed")}

    def tearDown(self):
        main.db, main._BACKENDS, main._CLIENT_BY_BUCKET, main._SSE_BY_BUCKET = self._saved

    def _upload(self, destination):
        return client.post("/v1/files", headers=ID, files={"file": ("f.txt", b"hello")},
                           data={"meta": json.dumps({"k": "v"}), "destination": destination})

    def test_put_on_a_sealed_backend_sends_the_key(self):
        self.assertLess(self._upload("sealed").status_code, 300)
        puts = [r for r in RECORD if r[0] == "put"]
        self.assertEqual(len(puts), 1)
        self.assertEqual(puts[0][2].get("SSECustomerAlgorithm"), "AES256")
        self.assertEqual(puts[0][2].get("SSECustomerKey"), KEY)

    def test_put_on_a_plain_backend_sends_no_key(self):
        self.assertLess(self._upload("default").status_code, 300)
        puts = [r for r in RECORD if r[0] == "put"]
        self.assertEqual(len(puts), 1)
        self.assertNotIn("SSECustomerKey", puts[0][2])

    def test_get_on_a_sealed_bucket_sends_the_key(self):
        CONN.bucket = "sealed-bucket"
        main._blob_download_response(CONN, audit_key="h1", bucket="sealed-bucket", object_key="ab/x",
                                     compression=None, original_filename="f", content_type="text/plain",
                                     system_id="demo")
        gets = [r for r in RECORD if r[0] == "get"]
        self.assertEqual(gets[0][2].get("SSECustomerKey"), KEY)

    def test_get_on_a_plain_bucket_sends_no_key(self):
        main._blob_download_response(CONN, audit_key="h1", bucket="default-bucket", object_key="ab/x",
                                     compression=None, original_filename="f", content_type="text/plain",
                                     system_id="demo")
        gets = [r for r in RECORD if r[0] == "get"]
        self.assertNotIn("SSECustomerKey", gets[0][2])

    def test_the_default_backend_can_be_sealed(self):
        main._SSE_BY_BUCKET["default-bucket"] = main._sse_c(base64.b64encode(KEY).decode(), "default")
        self.assertLess(self._upload("default").status_code, 300)
        puts = [r for r in RECORD if r[0] == "put"]
        self.assertEqual(puts[0][2].get("SSECustomerKey"), KEY)

    def test_a_malformed_key_refuses_to_start(self):
        for bad in ("not base64!", base64.b64encode(b"short").decode()):
            with self.assertRaises(RuntimeError):
                main._sse_c(bad, "sealed")


if __name__ == "__main__":
    unittest.main()
