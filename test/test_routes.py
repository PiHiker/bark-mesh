"""Local routing tests. Never connect to an external host."""
import asyncio
import os
import socket
import unittest
from unittest.mock import patch, AsyncMock, Mock
import routes


class RouteTest(unittest.IsolatedAsyncioTestCase):
    async def test_broker_runtime_replaces_a_stale_unix_socket(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as location, patch.object(routes,"SOCKETS",Path(location)):
            path = routes.path("ark")
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as stale:
                stale.bind(str(path))
                stale.listen()
            self.assertTrue(path.is_socket())
            server = await asyncio.start_unix_server(lambda r,w: w.close(), path=path)
            server.close()
            await server.wait_closed()

    async def test_tor_remote_dns_and_refusal(self):
        async def exercise(answer):
            reader = asyncio.StreamReader()
            reader.feed_data(answer)
            reader.feed_eof()
            writer = Mock(drain=AsyncMock())
            await routes.socks(reader, writer, "ark")
            return b"".join(c.args[0] for c in writer.write.call_args_list)

        ok = await exercise(b"\x05\x00\x05\x00\x00\x01" + bytes(6))
        name = routes.hostname("ark").encode()
        self.assertEqual(ok, b"\x05\x01\x00\x05\x01\x00\x03"+bytes([len(name)])+name+b"\x01\xbb")
        for bad in (b"\x05\xff", b"\x05\x00\x05\x01\x00\x01", b"\x05\x00"):
            with self.assertRaises((OSError, asyncio.IncompleteReadError)):
                await exercise(bad)

    async def test_no_direct_fallback(self):
        servers = [("test-a", 9050), ("test-b", 9050)]
        with patch.object(asyncio, "open_connection", side_effect=OSError) as connect:
            with self.assertRaises(ConnectionError):
                await routes.through_tor("ark", servers)
            self.assertEqual([c.args for c in connect.call_args_list], servers)
            for c in connect.call_args_list:
                self.assertEqual(c.kwargs["flags"], socket.AI_NUMERICHOST)
            with self.assertRaises(ValueError):
                await routes.through_tor("unlisted", servers)
            self.assertEqual(connect.call_count, 2)

    async def test_backup_and_success(self):
        reader, writer = asyncio.StreamReader(), Mock(drain=AsyncMock())
        reader.feed_data(b"\x05\x00\x05\x00\x00\x04"+bytes(18))
        with patch.object(asyncio, "open_connection", side_effect=[OSError(), (reader, writer)]):
            self.assertEqual(await routes.through_tor("chain", [("a", 1), ("b", 2)]), (reader, writer))

    def test_private_numeric_only(self):
        for value in ("", "proxy.invalid:9050", "127.0.0.1:9050", "1.1.1.1:9050", "bad"):
            with self.assertRaises(ValueError):
                routes.proxies(value)
        ip = str(routes.ipaddress.ip_address(0x0a000000 + 1))
        self.assertEqual(routes.proxies(ip+":9050"), [(ip, 9050)])

    def test_config_is_fail_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual((routes.network(), routes.egress()), ("signet","tor"))
            tor = routes.path("ark")
            os.environ["BM_EGRESS"] = "direct"
            self.assertNotEqual(tor, routes.path("ark"))
            os.environ["BM_EGRESS"] = "auto"
            with self.assertRaises(ValueError):
                routes.egress()
            os.environ["BM_NETWORK"] = "mainnet"
            with self.assertRaises(ValueError):
                routes.hostname("faucet")
            os.environ["BM_NETWORK"] = "bogus"
            with self.assertRaises(ValueError):
                routes.network()

    def test_reject_unisolated_and_incorrect_mapping(self):
        with patch.object(socket, "if_nameindex", return_value=[(1,"lo"),(2,"eth0")]), \
             patch.object(socket, "getaddrinfo") as lookup:
            with self.assertRaises(RuntimeError):
                routes.checked_host("ark")
            lookup.assert_not_called()
        with patch.object(socket, "if_nameindex", return_value=[(1,"lo")]), \
             patch.object(socket, "getaddrinfo", return_value=[(0,0,0,0,("127.0.0.1",443))]):
            with self.assertRaises(RuntimeError):
                routes.checked_host("ark")
