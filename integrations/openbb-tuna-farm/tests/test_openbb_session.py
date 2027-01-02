"""Exercise the pinned provider client independently of the Tuna Farm router."""

import gzip
import json
import os
import secrets
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aiohttp import ClientResponseError, TCPConnector, web
from aiohttp.test_utils import TestServer


class LocalBuildTests(unittest.TestCase):
    def test_reject_unverified_source_or_wheel_before_installing(self):
        with patch.object(
            sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]
        ):
            import build_openbb_core as builder

        with self.assertRaisesRegex(ValueError, "source archive"):
            builder.build(b"invalid")
        with (
            TemporaryDirectory() as folder,
            patch.object(builder, "WHEELS", Path(folder)),
        ):
            (Path(folder) / builder.WHEEL).write_bytes(b"invalid")
            with patch.object(builder, "urlopen") as fetch:
                with self.assertRaisesRegex(ValueError, "Unexpected OpenBB wheel"):
                    builder.verified_wheel()
                fetch.assert_not_called()


class ClientSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HOME": folder,
                    "USERPROFILE": folder,
                    "OPENBB_CONFIG": "",
                    "OPENBB_ENV_FILE": "",
                    "PYTHON_DOTENV_DISABLED": "1",
                },
            )
        )
        from openbb_core.provider.utils.client import ClientSession

        self.session = ClientSession
        self.marker = secrets.token_hex(12)

    async def asyncSetUp(self):
        async def serve(request):
            if request.path == "/error":
                raise web.HTTPBadRequest()
            result = [
                {
                    "method": request.method,
                    "received": (
                        request.headers.get("X-API-Key") == self.marker
                        and request.query.get("token") == self.marker
                    ),
                }
            ]
            return web.Response(
                body=gzip.compress(json.dumps(result).encode()),
                content_type="application/json",
                headers={"Content-Encoding": "gzip"},
            )

        app = web.Application()
        app.router.add_route("*", "/{path}", serve)
        self.server = await self.enterAsyncContext(TestServer(app, host="127.0.0.1"))

    async def test_loopback_requests_redaction_and_context_cleanup(self):
        url = self.server.make_url("/data").with_query(token=self.marker)
        headers = {"X-API-Key": self.marker}
        client = self.session()
        async with client as session:
            self.assertIs(session, client)
            self.assertFalse(session.closed)
            response = await session.post(url, headers=headers)
            self.assertEqual(
                await response.json(), [{"method": "POST", "received": True}]
            )
            self.assertTrue(response.closed)
            self.assertNotIn(self.marker, repr(response.request_info))
            self.assertEqual(response.request_info.headers["X-API-Key"], "********")
            self.assertEqual(response.request_info.url.query["token"], "********")
            self.assertEqual(
                await session.get_one(url, headers=headers),
                {"method": "GET", "received": True},
            )
        self.assertTrue(client.closed)
        await client.close()

    async def test_openbb_helper_reuses_and_releases_the_session(self):
        from openbb_core.provider.utils.helpers import amake_request

        url = str(self.server.make_url("/data").with_query(token=self.marker))
        headers = {"X-API-Key": self.marker}
        client = self.session()
        self.addAsyncCleanup(client.close)
        result = await amake_request(url, headers=headers, session=client)
        self.assertEqual(result, [{"method": "GET", "received": True}])
        self.assertFalse(client.closed)
        await amake_request(url, headers=headers, session=client, with_session=False)
        self.assertTrue(client.closed)

    async def test_request_failure_closes_session_but_not_borrowed_connector(self):
        connector = TCPConnector()
        self.addAsyncCleanup(connector.close)
        client = self.session(connector=connector, connector_owner=False)
        url = self.server.make_url("/error").with_query(token=self.marker)
        with self.assertRaises(ClientResponseError) as raised:
            async with client:
                await client.get(url, raise_for_status=True)
        self.assertNotIn(self.marker, str(raised.exception))
        self.assertTrue(client.closed)
        self.assertFalse(connector.closed)
