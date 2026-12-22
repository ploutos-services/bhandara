#!/usr/bin/env python3
"""One trace ID: in the answer, on the log lines, and on the call to the tenant lookup."""
import io
import logging
import re
import unittest

import test_tenant_destination as base      # sets the environment and loads main with its fakes

import main
import trace
from fastapi.testclient import TestClient

SENT = "0af7651916cd43dd8448eb211c80319c"
TP = f"00-{SENT}-b7ad6b7169203331-01"
client = TestClient(main.app)


class Trace(unittest.TestCase):
    def test_an_id_is_made_and_differs(self):
        a, b = (client.get("/health").headers["x-request-id"] for _ in range(2))
        self.assertRegex(a, r"^[0-9a-f]{32}$")
        self.assertNotEqual(a, b)

    def test_a_valid_one_is_kept_and_a_malformed_one_is_not(self):
        self.assertEqual(client.get("/health", headers={"traceparent": TP}).headers["x-request-id"], SENT)
        self.assertNotIn("xyz", client.get("/health", headers={"traceparent": "00-xyz-1-01"}).headers["x-request-id"])

    def test_a_refusal_carries_it(self):
        r = client.get("/v1/files", headers={"traceparent": TP})
        self.assertEqual((r.status_code, r.headers["x-request-id"]), (401, SENT))

    def test_the_line_and_the_lookup_carry_it(self):
        seen, real = [], main.urllib.request.urlopen
        out = io.StringIO()
        handler = logging.StreamHandler(out)
        handler.setFormatter(trace._Prefixed(logging.Formatter("%(message)s")))
        main.log.addHandler(handler)

        @main.app.get("/_drill")
        def drill():
            main.log.warning("a line\nand its second")
            return {"d": main._destination_for_tenant(base.T_SECOND)}

        main.urllib.request.urlopen = lambda req, **k: (seen.append(req.get_header("Traceparent")), real(req, **k))[1]
        try:
            self.assertEqual(client.get("/_drill", headers={"traceparent": TP}).json(), {"d": "second"})
        finally:
            main.urllib.request.urlopen = real
            main.log.removeHandler(handler)
        self.assertIn(SENT, seen[0])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        for ln in lines:
            self.assertTrue(re.match(rf"trace={SENT} span=[0-9a-f]{{16}} region=\S+ host=\S+ pid=\d+ thread=\S+ ", ln), ln)


if __name__ == "__main__":
    unittest.main()
