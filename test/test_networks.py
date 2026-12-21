import os
import unittest
from unittest.mock import Mock, patch

from bark import Bark, valid_address
from engine import Engine
from protocol import frame, parse, pack_message, unpack_message
from station import bind_pair, demo_command, command


class Networks(unittest.TestCase):
    def test_network_bound_packet_and_address(self):
        addr = "ark1" + "q"*126
        signet = frame("R", "a"*32, 5, 1800000000, "t"+addr)
        with patch.dict(os.environ, {"BM_NETWORK":"mainnet"}):
            self.assertTrue(valid_address(addr))
            self.assertFalse(valid_address("t"+addr))
            live = frame("R","a"*32,5,1800000000,addr)
            self.assertEqual(unpack_message(pack_message(live)), live)
            with self.assertRaises(ValueError):
                parse(signet)
            with self.assertRaises(ValueError):
                parse(signet.replace("BM1","BM2"))
        with self.assertRaises(ValueError):
            parse(live)

    def test_mainnet_requires_confirmation_and_correct_server(self):
        with patch.dict(os.environ, {"BM_NETWORK":"mainnet"}):
            e = Engine(":memory:", Mock(), Mock())
            self.addCleanup(e.db.close)
            e.wallet.balance.return_value = 500
            cmd = {"action":"gift", "value":21, "nonce":"a"*32}
            for extra in ({}, {"network":"mainnet"}, {"confirm":"MAINNET","network":"signet"}):
                with self.assertRaises(ValueError):
                    demo_command(e, {**cmd, **extra})
            with self.assertRaises(ValueError):
                command(e, ["refresh", "--delegate-all"])
            e.radio.send.assert_not_called()
            demo_command(e, {**cmd, "network":"mainnet", "confirm":"MAINNET"})
            self.assertTrue(e.radio.send.call_args.args[0].startswith("BM2|G|"))
            wallet = Bark()
            wallet.call = Mock(return_value={"network":"signet"})
            with self.assertRaises(RuntimeError):
                wallet.send("ark1"+"q"*126, 21)
            wallet.call.assert_called_once_with("wallet/ark-info")
            self.assertEqual(wallet.pending_send({}), "review")

    def test_journal_binding(self):
        with patch.dict(os.environ, {"PEER":"2","OWN":"1","PIN":"dummy"}):
            e = Engine(":memory:", Mock(), Mock())
            self.addCleanup(e.db.close)
            bind_pair(e)
            with patch.dict(os.environ, {"BM_NETWORK":"mainnet"}):
                with self.assertRaises(RuntimeError):
                    bind_pair(e)
