from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot import richmedia  # noqa: E402


class FakeHTTP:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def request(self, route, **kwargs):
        self.calls.append((route, kwargs))
        return self.response


class FakeAPI:
    def __init__(self, response):
        self._http = FakeHTTP(response)
        self.sent = []

    async def post_group_message(self, **kwargs):
        self.sent.append(kwargs)
        return {"id": "bot-msg-1"}


class UploadTest(unittest.IsolatedAsyncioTestCase):
    async def test_upload_returns_file_info(self):
        api = FakeAPI({"file_info": "INFO", "file_uuid": "u"})
        info = await richmedia.upload_image(api, "g1", b"\x89PNG" + b"x" * 100)
        self.assertEqual(info, "INFO")
        route, kwargs = api._http.calls[0]
        self.assertEqual(route.method, "POST")
        self.assertIn("/v2/groups/{group_openid}/files", route.path)
        self.assertEqual(kwargs["json"]["file_type"], 1)
        self.assertFalse(kwargs["json"]["srv_send_msg"])
        self.assertTrue(kwargs["json"]["file_data"])

    async def test_upload_rejects_oversize(self):
        api = FakeAPI({"file_info": "INFO"})
        info = await richmedia.upload_image(api, "g1", b"x" * (richmedia.MAX_BYTES + 1))
        self.assertIsNone(info)
        self.assertEqual(api._http.calls, [])

    async def test_upload_without_file_info(self):
        api = FakeAPI({"code": 1})
        self.assertIsNone(await richmedia.upload_image(api, "g1", b"x" * 10))

    async def test_send_image_payload(self):
        api = FakeAPI({})
        sent = await richmedia.send_image(api, "g1", "INFO", "msg-1", 2)
        self.assertEqual(sent["id"], "bot-msg-1")
        payload = api.sent[0]
        self.assertEqual(payload["msg_type"], 7)
        self.assertEqual(payload["media"], {"file_info": "INFO"})
        self.assertEqual(payload["msg_id"], "msg-1")
        self.assertEqual(payload["msg_seq"], 2)


if __name__ == "__main__":
    unittest.main()
