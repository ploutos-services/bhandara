#!/usr/bin/env python3
"""With STORAGE_PROXY_KEY_FILE set, an identity is believed only beside the proxy's key; unset, nothing changes.

    python3 -m unittest discover -s tests        (needs requirements.txt + requirements-test.txt)

The real routes through FastAPI's TestClient. A route whose caller is believed goes on to the database, which this file
does not have, so "believed" is any answer but the 401 of the key.
"""
import os
import secrets
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
for k, v in {"STORAGE_DB_DSN": "dbname=none", "MINIO_ACCESS_KEY": "k", "MINIO_SECRET_KEY": "s"}.items():
    os.environ.setdefault(k, v)

import main  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from starlette.requests import Request  # noqa: E402

KEY = secrets.token_hex(32)


def request(**headers):
    raw = [(k.replace("_", "-").lower().encode(), v.encode("latin-1")) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": raw})


def answer(**headers):
    try:
        c = main.caller_context(request(**headers))
        return f"{c.app}@{c.env}"
    except HTTPException as e:
        return e.status_code


class ProxyKey(unittest.TestCase):
    def setUp(self):
        self.before = main.PROXY_KEY

    def tearDown(self):
        main.PROXY_KEY = self.before

    def test_unset_the_identity_is_enough(self):
        main.PROXY_KEY = ""
        self.assertEqual(answer(X_Client_Identity="invoices@production"), "invoices@production")

    def test_set_an_identity_alone_is_refused(self):
        main.PROXY_KEY = KEY
        self.assertEqual(answer(X_Client_Identity="invoices@production"), 401)
        self.assertEqual(answer(X_Client_Identity="infra-ops@production"), 401)

    def test_set_a_wrong_empty_or_odd_key_is_refused(self):
        main.PROXY_KEY = KEY
        for wrong in ("", KEY[:-1], KEY + "0", KEY.upper(), "\xe9" * 64):
            self.assertEqual(answer(X_Client_Identity="invoices@production", X_Proxy_Key=wrong), 401, wrong)

    def test_set_the_key_lets_the_identity_in_and_is_no_identity_itself(self):
        main.PROXY_KEY = KEY
        self.assertEqual(answer(X_Client_Identity="invoices@production", X_Proxy_Key=KEY), "invoices@production")
        self.assertEqual(answer(X_Proxy_Key=KEY), 401)


class KeyFile(unittest.TestCase):
    def read(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".key") as fh:
            fh.write(text)
            fh.flush()
            return main._read_proxy_key(fh.name)

    def test_the_key_alone_or_in_the_proxys_own_line(self):
        self.assertEqual(self.read(KEY + "\n"), KEY)
        self.assertEqual(self.read(f'proxy_set_header X-Proxy-Key "{KEY}";\n'), KEY)

    def test_a_named_file_with_no_key_stops_the_service(self):
        for text in ("", "\n", KEY[:-1], KEY + "0", f"{KEY}\n{KEY[::-1]}\n"):
            with self.assertRaises(RuntimeError):
                self.read(text)
        with self.assertRaises(OSError):
            main._read_proxy_key("/nonexistent/key")


if __name__ == "__main__":
    unittest.main()
