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

    async def test_isolated_socks_labels_and_remote_dns(self):
        with patch.dict(os.environ,BM_TOR_ISOLATE="1",BM_EGRESS="tor"):
            self.assertIn(("inbox","ark",7443),list(routes.listeners_for_network()))
            labels = {}
            for service in ("inbox","ark","chain","inbox"):
                reader, writer = asyncio.StreamReader(), Mock(drain=AsyncMock())
                reader.feed_data(b"\x05\x02\x01\x00\x05\x00\x00\x01"+bytes(6))
                await routes.socks(reader,writer,service)
                hello, auth, connect = [c.args[0] for c in writer.write.call_args_list]
                self.assertEqual(hello,b"\x05\x01\x02")
                self.assertEqual(auth[:12],b"\x01\x09<torS0X>0\x20")
                self.assertEqual(len(auth),44)
                self.assertEqual(labels.setdefault(service,auth),auth)
                host = routes.hostname("ark" if service=="inbox" else service).encode()
                self.assertEqual(connect,b"\x05\x01\x00\x03"+bytes([len(host)])+host+b"\x01\xbb")
            self.assertEqual(len(set(labels.values())),3)
            isolated = routes.path("ark")
            os.environ["BM_TOR_ISOLATE"]="0"
            self.assertNotEqual(isolated,routes.path("ark"))
            with self.assertRaises(ValueError):
                routes.proxy_hostname("inbox")

    async def test_isolation_never_falls_back_to_untagged(self):
        with patch.dict(os.environ,BM_TOR_ISOLATE="1",BM_EGRESS="tor"):
            for reply in (b"\x05\x00", b"\x05\x02\x01\x01", b"\x05\x02"):
                reader, writer = asyncio.StreamReader(), Mock(drain=AsyncMock())
                reader.feed_data(reply)
                reader.feed_eof()
                with patch.object(asyncio,"open_connection",return_value=(reader,writer)) as dial:
                    with self.assertRaises(ConnectionError):
                        await routes.through_tor("inbox",[("fixture",9050)])
                    self.assertEqual(dial.call_count,1)
                    writer.close.assert_called_once()
                    self.assertLessEqual(writer.write.call_count,2)
            os.environ["BM_EGRESS"]="direct"
            with self.assertRaises(ValueError):
                routes.path("ark")
            os.environ["BM_TOR_ISOLATE"]="bad"
            with self.assertRaises(ValueError):
                routes.isolate()

    async def test_isolated_backup_repeats_only_proxy_negotiation(self):
        peers = []
        for reply in (b"\x05\x00", b"\x05\x02\x01\x01",
                      b"\x05\x02\x01\x00\x05\x00\x00\x01"+bytes(6)):
            reader = asyncio.StreamReader()
            reader.feed_data(reply)
            reader.feed_eof()
            peers.append((reader,Mock(drain=AsyncMock())))
        with patch.dict(os.environ,BM_TOR_ISOLATE="1",BM_EGRESS="tor"), \
             patch.object(asyncio,"open_connection",side_effect=peers):
            servers = [(name,9050) for name in ("untagged","rejected","accepted")]
            self.assertEqual(await routes.through_tor("inbox",servers),peers[-1])
        self.assertEqual([w.write.call_count for _,w in peers],[1,2,3])
        for _,w in peers[:2]:
            w.close.assert_called_once()
        for _,w in peers[1:]:
            self.assertEqual(w.write.call_args_list[1].args[0],routes.isolation_request("inbox"))

    async def test_bridge_closes_both_streams_even_after_reset_without_replay(self):
        client = Mock(wait_closed=AsyncMock(side_effect=ConnectionResetError))
        upstream = Mock(wait_closed=AsyncMock())
        connect = AsyncMock(return_value=(Mock(), upstream))
        with patch.object(routes, "pump", AsyncMock(side_effect=ConnectionResetError)):
            await routes.bridge(Mock(), client, connect)
        connect.assert_awaited_once()
        for stream in (client, upstream):
            stream.close.assert_called_once()
            stream.wait_closed.assert_awaited_once()
        client.transport.abort.assert_called_once()
        upstream.transport.abort.assert_not_called()

    async def test_bridge_closes_client_when_broker_is_down(self):
        client = Mock(wait_closed=AsyncMock())
        await routes.bridge(Mock(), client, AsyncMock(side_effect=ConnectionRefusedError))
        client.close.assert_called_once()
        client.wait_closed.assert_awaited_once()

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

    def test_wallet_check_reads_only_local_listening_sockets(self):
        from unittest.mock import mock_open
        table = ("header\n"
                 "0: 0100007F:0DCF 00000000:0000 0A\n"
                 "1: 0100007F:CAFE 0100007F:0DCF 01\n")
        with patch("builtins.open", mock_open(read_data=table)), \
                patch.object(routes.sys, "byteorder", "little"), patch.object(socket, "socket") as dial:
            self.assertEqual(routes.local_listeners(), {("127.0.0.1", 3535)})
            dial.assert_not_called()

    def test_station_b_must_see_listeners_in_its_own_namespace(self):
        from unittest.mock import mock_open
        def listener(host, port):
            addr = socket.inet_aton(routes.LOOP[host])[::-1].hex().upper()
            return f"0: {addr}:{port:04X} remote 0A\n"
        with patch.dict(os.environ, BM_NETWORK="signet", BM_EGRESS="tor", BM_TOR_ISOLATE="1"), \
                patch.object(routes, "checked_host"), patch.object(socket, "create_connection") as connect:
            regular = "header\n" + "".join(listener(host, 443) for host in routes.LOOP)
            for missing in ("header\n", regular):
                with patch("builtins.open", mock_open(read_data=missing)), \
                        self.assertRaisesRegex(RuntimeError, "listener unavailable"):
                    routes.check(broker=False)
            with patch("builtins.open", mock_open(read_data=regular + listener("ark", 7443))):
                routes.check(broker=False)
            connect.assert_not_called()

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
