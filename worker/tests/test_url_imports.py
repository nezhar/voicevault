import asyncio
import ipaddress
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx
from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.services import public_network
from app.services.download_service import MAX_REDIRECTS, DownloadService
from app.services.public_network import public_addresses_only

logger.remove()

PUBLIC = ipaddress.ip_address("93.184.216.34")
PRIVATE = ipaddress.ip_address("10.0.0.5")


class ImportTestCase(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (
            patch("app.services.download_service.S3Service"),
            patch("app.services.download_service.AudioConversionService"),
            patch.object(settings, "download_dir", temp.name),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.service = DownloadService()
        self.hosts = {"media.example.com": [PUBLIC], "intranet.example.com": [PRIVATE]}
        self.redirects = {}
        self.requests = []

        async def resolve(host, port):
            return self.hosts[host]

        def answer(request):
            self.requests.append(request)
            location = self.redirects.get(request.url.path)
            if location:
                return httpx.Response(302, headers={"Location": location})
            return httpx.Response(200, content=b"audio")

        self.service.resolver = resolve
        self.service.transport = httpx.MockTransport(answer)

    def download(self, url):
        return self.service._download_direct_file(url, "entry")

    async def refused(self, url):
        success, _, error = await self.download(url)
        self.assertFalse(success)
        self.assertTrue(self.service.is_permanent_error(error), error)
        return error


class DirectFileTests(ImportTestCase):
    async def test_the_request_goes_to_the_checked_address(self):
        success, (path, filename), _ = await self.download(
            "https://media.example.com/a.mp3?x=1",
        )

        self.assertTrue(success)
        self.assertEqual(Path(path).read_bytes(), b"audio")
        self.assertEqual(filename, "a.mp3")
        self.assertEqual([r.method for r in self.requests], ["HEAD", "GET"])
        for request in self.requests:
            self.assertEqual(str(request.url), "https://93.184.216.34/a.mp3?x=1")
            self.assertEqual(request.headers["host"], "media.example.com")
            self.assertEqual(request.extensions["sni_hostname"], "media.example.com")

    async def test_private_hosts_are_not_contacted(self):
        self.hosts["both.example.com"] = [PUBLIC, PRIVATE]
        for url in (
            "http://intranet.example.com/a.mp3",
            "http://both.example.com/a.mp3",
            "http://127.0.0.1:9000/a.mp3",
            "http://[::1]/a.mp3",
            "http://[::ffff:10.0.0.5]/a.mp3",
            "http://169.254.169.254/a.mp3",
        ):
            with self.subTest(url=url):
                self.assertIn("not a public address", await self.refused(url))
        self.assertEqual(self.requests, [])

    async def test_every_redirect_is_checked(self):
        for location in (
            "http://intranet.example.com/b.mp3",
            "//10.0.0.5/b.mp3",
            "file:///etc/passwd",
        ):
            with self.subTest(location=location):
                self.requests.clear()
                self.redirects = {"/a.mp3": location}
                await self.refused("https://media.example.com/a.mp3")
                self.assertEqual({r.url.host for r in self.requests}, {str(PUBLIC)})

    async def test_public_redirects_are_followed(self):
        self.hosts["cdn.example.net"] = [ipaddress.ip_address("8.8.8.8")]
        self.redirects = {"/a.mp3": "/b.mp3", "/b.mp3": "https://cdn.example.net/c"}

        success, (_, filename), _ = await self.download(
            "https://media.example.com/a.mp3",
        )

        self.assertTrue(success)
        self.assertEqual(filename, "a.mp3")
        self.assertEqual(self.requests[-1].headers["host"], "cdn.example.net")

    async def test_redirect_loops_end(self):
        self.redirects = {"/a.mp3": "/a.mp3"}

        await self.refused("https://media.example.com/a.mp3")

        self.assertEqual(len(self.requests), MAX_REDIRECTS + 1)

    async def test_private_hosts_can_be_allowed(self):
        with patch.object(settings, "download_allow_private_networks", True):
            success, _, _ = await self.download("http://10.0.0.5/a.mp3")
        self.assertTrue(success)

    async def test_an_unresolved_host_may_be_retried(self):
        async def fail(host, port):
            raise socket.gaierror(socket.EAI_AGAIN, "try again")

        self.service.resolver = fail
        success, _, error = await self.download("https://media.example.com/a.mp3")
        self.assertFalse(success)
        self.assertFalse(self.service.is_permanent_error(error))


class SupportedSiteTests(ImportTestCase):
    def test_only_the_listed_domains_and_their_subdomains(self):
        for url in (
            "https://youtube.com/watch?v=1",
            "https://www.YouTube.com/watch?v=1",
            "https://m.youtube.com:443/watch?v=1",
            "https://youtu.be/1",
        ):
            with self.subTest(url=url):
                self.assertTrue(self.service._is_supported_url(url))
        for url in (
            "https://youtube.com.example.net/watch",
            "https://notyoutube.com/watch",
            "http://youtube.com@127.0.0.1/watch",
            "http://127.0.0.1/youtube.com",
            "not a url",
        ):
            with self.subTest(url=url):
                self.assertFalse(self.service._is_supported_url(url))

    def test_yt_dlp_cannot_reach_private_addresses(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            server.settimeout(0.2)
            url = f"http://127.0.0.1:{server.getsockname()[1]}/watch"
            options = {"quiet": True, "retries": 0, "extractor_retries": 0}
            with patch("app.services.download_service.getproxies", return_value={}):
                success, _, error = self.service._download_sync(url, options, "entry")
            self.assertRaises(TimeoutError, server.accept)
        self.assertFalse(success)
        self.assertTrue(self.service.is_permanent_error(error), error)


class GuardTests(TestCase):
    def test_other_threads_keep_reaching_private_addresses(self):
        async def lookup():
            return await asyncio.to_thread(socket.getaddrinfo, "127.0.0.1", 80)

        with public_addresses_only():
            self.assertRaises(socket.gaierror, socket.getaddrinfo, "127.0.0.1", 80)
            self.assertTrue(asyncio.run(lookup()))
        self.assertTrue(socket.getaddrinfo("127.0.0.1", 80))

    def test_public_addresses_pass(self):
        answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]
        with (
            patch.object(public_network, "_getaddrinfo", return_value=answer),
            public_addresses_only(),
        ):
            self.assertEqual(socket.getaddrinfo("example.com", 80), answer)
