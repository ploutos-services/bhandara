#!/usr/bin/env python3
"""A stored file name of any script reaches the caller, and cannot break the header it travels in."""
import re
import unittest
from urllib.parse import unquote

import test_tenant_destination as base      # sets the environment and loads main with its fakes

import main


def disposition(name):
    r = main._blob_download_response(base._Conn(), audit_key="k", bucket="default-bucket", object_key="ab/x",
                                     compression=None, original_filename=name, content_type="text/plain",
                                     system_id="demo")
    return r.headers["content-disposition"]


class DownloadName(unittest.TestCase):
    def setUp(self):
        self.real, main.client_for_bucket = main.client_for_bucket, lambda b: base._S3(b)

    def tearDown(self):
        main.client_for_bucket = self.real

    def test_a_plain_name_is_as_it_always_was(self):
        self.assertEqual(disposition("report 2026.pdf"), 'attachment; filename="report 2026.pdf"')

    def test_no_name_is_download(self):
        self.assertEqual(disposition(None), 'attachment; filename="download"')

    def test_a_name_outside_latin_1_arrives_whole(self):
        for name in ("रसीद.pdf", "June – July.pdf", "café.pdf"):
            with self.subTest(name):
                sent = re.search(r"filename\*=UTF-8''(\S+)$", disposition(name))
                self.assertIsNotNone(sent)
                self.assertEqual(unquote(sent.group(1)), name)

    def test_a_quote_or_a_line_break_does_not_end_the_header(self):
        for name in ('a"; x="b.pdf', "a\r\nSet-Cookie: x=1.pdf", "a\\b.pdf"):
            with self.subTest(name):
                self.assertRegex(disposition(name), r"""^attachment; filename="[^"\\\r\n]*"; filename\*=UTF-8''[^\s"]+$""")


if __name__ == "__main__":
    unittest.main()
