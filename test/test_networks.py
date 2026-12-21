import os
import unittest
from unittest.mock import Mock, patch

from bark import Bark, BarkError, valid_address
from engine import Engine
from protocol import frame, parse, pack_message, unpack_message
from station import bind_pair, demo_command, command


class Networks(unittest.TestCase):
    @patch.dict(os.environ, LINK_MODE="hybrid", SIDE="a")
    @patch("bark.time.monotonic",return_value=10)
    def test_startup_does_not_wait_five_minutes_for_local_wallet(self, clock):
        wallet = Bark()
        wallet.call = Mock(side_effect=BarkError("Barkd wallet/ark-info HTTP 404",404))
        from station import update_balance
        station = Mock(wallet=wallet)
        for now in (10,15,65,125):
            clock.return_value=now
            self.assertFalse(update_balance(station))
            self.assertEqual(wallet.report_due,now+5)
        station.record.assert_called_once_with("Waiting for local wallet startup")
        clock.return_value=130
        with self.assertRaises(BarkError):
            update_balance(station)
        self.assertEqual(wallet.report_due,430)
        clock.return_value=430
        wallet.call.side_effect=[{"network":"signet"},{"spendable_sat":0}]
        self.assertTrue(update_balance(station))
        station.record.assert_called_with("Local wallet ready")
        self.assertIsNone(wallet.started_waiting)
        clock.return_value=730
        wallet.call.side_effect=BarkError("Barkd wallet/ark-info HTTP 404",404)
        with self.assertRaises(BarkError):
            update_balance(station)
        self.assertEqual(wallet.report_due,1030)

    @patch.dict(os.environ, LINK_MODE="hybrid", SIDE="a")
    @patch("bark.time.monotonic")
    def test_passive_balance_interval_and_live_spending_checks(self, clock):
        wallet = Bark()
        clock.return_value = 110
        wallet.call = Mock(side_effect=lambda path: {"network":"signet"} if path=="wallet/ark-info"
                           else {"spendable_sat":0,"pending_in_round_sat":500})
        self.assertTrue(wallet.update_report())
        self.assertEqual((wallet.last_balance,wallet.pending_round),(0,500))
        clock.return_value = 409
        self.assertFalse(wallet.update_report())
        self.assertEqual(wallet.call.call_count,2)
        clock.return_value = 410
        self.assertTrue(wallet.update_report())
        self.assertEqual(wallet.balance(),0)
        self.assertEqual(wallet.call.call_count,6)
        del wallet.call
        with patch("bark.http.client.HTTPConnection",side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                wallet.call("wallet/sync/mailbox",{})
            with self.assertRaises(TimeoutError):
                wallet.update_report()
            self.assertIsNone(wallet.last_balance)
            self.assertFalse(wallet.update_report())
            self.assertEqual(wallet.report_due,710)

    def test_external_signet_history_preserves_individual_movements(self):
        wallet = Bark()
        address = "tark1"+"q"*165
        def payment(ident, destination):
            return dict(id=ident,status="successful",received_on=[],sent_to=[
                dict(destination={"type":"ark","value":destination},amount_sat=11)])
        wallet.call = Mock(return_value=[payment(1,address),payment(2,address),
                                         payment(3,"tark1"+"p"*126)])
        self.assertEqual(wallet.external_history(address,False),
                         {1:("successful",11),2:("successful",11)})
        self.assertFalse(wallet.external_history(address,True))
        wallet.call.return_value=[payment(1,address),payment(1,address)]
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            wallet.external_history(address,False)
        with patch.dict(os.environ,BM_NETWORK="mainnet"),self.assertRaises(ValueError):
            wallet.external_history(address,True)
        self.assertFalse(valid_address(address))  # The peer frame limit is unchanged.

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
