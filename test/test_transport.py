import queue
import unittest
from unittest.mock import Mock, patch

from bark import Bark, Movement
from fund import fund
from protocol import SYMBOLS, chat_frame, frame, pack_message, parse, unpack_message
from radio import Radio, directed, fingerprint

DEST = "tark1" + "q" * 126
REF = "e" * 32
END = 1800000000


class WireTest(unittest.TestCase):
    def test_compact_address_and_utf8_round_trip(self):
        for op in "RCA":
            for length in range(60, 146):
                value = "tark1" + (SYMBOLS*5)[:length]
                # Keep the original BM1 200-byte ceiling even when packed.
                if len(value) + 54 > 200:
                    with self.assertRaises(ValueError):
                        frame(op, "0"*32, 500, 9999999999, value)
                    continue
                text = frame(op, "0"*32, 500, 9999999999, value)
                self.assertEqual(unpack_message(pack_message(text)), text)
        self.assertEqual(len(pack_message(frame("A", REF, 75, END, DEST))), 107)
        text = chat_frame(REF, END, "雪"*36)
        self.assertEqual(len(pack_message(text)), 135)
        self.assertEqual(unpack_message(pack_message(text)), text)

    def test_malformed_compact_messages(self):
        address = pack_message(frame("R", REF, 75, END, DEST))
        chat = pack_message(chat_frame(REF, END, "x"*108))
        for bad in (b"", address[:-1], address+b"x", b"G"+address[1:],
                    address[:28]+b"\x80"+address[29:], address[:27]+b"\0"+address[28:],
                    address[:25]+b"\0\0"+address[27:], chat[:26]+b"\1"+chat[27:],
                    chat[:17]+bytes(8)+chat[25:], chat+b"x", chat[:-1]+b"\xff"):
            with self.assertRaises(ValueError):
                unpack_message(bad)
    def test_header_only_payments_preserve_exact_terms(self):
        for op in "DGS":
            for amount, expiry in ((1,1000000000),(75,END),(500,9999999999)):
                text = frame(op,REF,amount,expiry)
                packed = pack_message(text)
                self.assertEqual(len(packed),27)
                self.assertEqual(unpack_message(packed),text)
                for bad in (packed[:-1],packed+b"x",packed[:-2]+bytes(2),
                            packed[:-2]+(501).to_bytes(2,"big"), b"A"+packed[1:]):
                    with self.assertRaises(ValueError):
                        unpack_message(bad)

    def test_budget(self):
        for op in "GDSRAC":
            destination = DEST if op in "RAC" else ""
            text = frame(op, REF, 75, END, destination)
            self.assertEqual(len(text), 184 if destination else 52)
            self.assertEqual(parse(text), (op, REF, 75, END, destination))

    def test_reject_unsupported_or_ambiguous_frames(self):
        valid = frame("G", REF, 75, END)
        for bad in (valid + "|", valid + "|" + DEST, valid.replace("G", "R"),
                    valid.replace("BM1", "BM2"), valid.replace("G", "X"),
                    valid.replace("75", "+75"), valid.replace("75", "075"),
                    valid.replace("75", "501"), valid.replace("75", "0"),
                    valid.replace("75", "-10"), valid + "\n", valid.replace(REF, "🐕"),
                    valid.replace(REF, REF.upper()), "BM1|P|" + REF, "", None,
                    "A" * 201, valid.replace("G", "A") + "|https://invalid.example",
                    valid.replace("G", "R") + "|" + DEST.replace("tark1", "ark1")):
            with self.subTest(packet=bad), self.assertRaises(ValueError):
                parse(bad)

    def test_only_local_selected_pki(self):
        packet = {"from": 1, "to": 2, "pkiEncrypted": True, "publicKey": bytes(range(32))}
        pin = fingerprint(packet["publicKey"])
        self.assertTrue(directed(packet, 2, 1, pin))
        for change in ({"from": 3}, {"to": 0xffffffff}, {"pkiEncrypted": False},
                       {"viaMqtt": True}, {"via_mqtt": True}, {"publicKey": b"x"*32}):
            self.assertFalse(directed({**packet, **change}, 2, 1, pin))

    def test_radio_filters_and_sends(self):
        from radio import frame_bytes, hop_limit
        self.assertEqual((hop_limit("0"), hop_limit("1")), (0, 1))
        for value in ("-1", "8", "01", 0):
            with self.assertRaises(ValueError):
                hop_limit(value)
        for value in ("199", "201", "209", "215", "220", "221", "222", "208 ", "", 208, True):
            with self.assertRaises(ValueError):
                frame_bytes(value)
        self.assertEqual(tuple(frame_bytes(str(n)) for n in (200, 208, 216, 217, 218, 219)),
                         (200, 208, 216, 217, 218, 219))
        radio = Radio.__new__(Radio)
        radio.own, radio.peer, radio.port = 1, 2, 256
        radio.radio, radio.events = Mock(), queue.Queue(1)
        radio.radio.isConnected.is_set.return_value = True
        radio.radio.nodesByNum = {2: {"user": {"publicKey": b"a" * 32}}}
        radio.pin = fingerprint(b"a" * 32)
        text = frame("G", REF, 75, END)
        binary = b"PQ2" + bytes(20)
        packet = {"from": 2, "to": 1, "pkiEncrypted": True,
                  "decoded": {"portnum": "PRIVATE_APP", "payload": binary}}
        radio.receive({**packet, "decoded": {"portnum":"PRIVATE_APP", "payload":text.encode()}}, radio.radio)
        for bad in (text, text.encode(), b"PQ2", binary*10):
            with self.assertRaises(ValueError):
                radio.send(bad)
        for change in ({"pkiEncrypted": False}, {"decoded": {"portnum": "TEXT_MESSAGE_APP"}},
                       {"from": 1}, {"viaMqtt": True}):
            radio.receive({**packet, **change}, radio.radio)
        self.assertTrue(radio.events.empty())
        radio.receive(packet, radio.radio)
        radio.receive(packet, radio.radio)
        self.assertEqual(radio.events.get_nowait()[0], binary)
        radio.send(binary)
        radio.radio.sendData.assert_called_once_with(binary, destinationId=2,
            portNum=256, wantAck=False, hopLimit=1, pkiEncrypted=True)
        compact = b"\x80" + bytes(7) + b"x"*20
        radio.receive({**packet, "decoded": dict(packet["decoded"], payload=compact)},
                      radio.radio)
        self.assertEqual(radio.events.get_nowait()[0], compact)
        radio.send(compact)
        self.assertTrue(radio.radio.sendData.call_args.kwargs["pkiEncrypted"])
        from unittest.mock import patch
        with patch("radio.HOP_LIMIT", 0):
            radio.send(compact)
            self.assertEqual(radio.radio.sendData.call_args.kwargs["hopLimit"], 0)
        with patch("radio.FRAME_BYTES",208):
            for size in (208,209):
                frame_data = b"PQ2"+bytes(size-3)
                radio.receive({**packet,"decoded":dict(packet["decoded"],payload=frame_data)},radio.radio)
                if size == 208:
                    radio.send(frame_data)
                    self.assertEqual(radio.events.get_nowait()[0],frame_data)
                    self.assertTrue(radio.radio.sendData.call_args.kwargs["pkiEncrypted"])
                else:
                    self.assertTrue(radio.events.empty())
                    self.assertEqual(radio.oversized_frames,1)
                    radio.receive({**packet,"viaMqtt":True,
                                   "decoded":dict(packet["decoded"],payload=frame_data)},radio.radio)
                    self.assertEqual(radio.oversized_frames,1)
                    with self.assertRaises(ValueError):
                        radio.send(frame_data)
        radio.pin = "1"*64
        radio.receive(packet, radio.radio)
        self.assertTrue(radio.events.empty())
        with self.assertRaises(RuntimeError):
            radio.send(text)


class AdapterTest(unittest.TestCase):
    def test_signet_only(self):
        wallet = Bark()
        wallet.call = Mock(return_value={"network": "bitcoin"})
        for method in [wallet.balance, wallet.address, wallet.sync, lambda: wallet.send(DEST, 25)]:
            with self.assertRaisesRegex(RuntimeError, "Signet required"):
                method()
        self.assertTrue(all(c.args == ("wallet/ark-info",) for c in wallet.call.call_args_list))

    def test_only_ark_send(self):
        wallet = Bark()
        wallet.call = Mock(side_effect=[{"network": "signet"},
            {"options": [{"kind": "ark", "errors": []}]}, {"movement_id": 3}])
        self.assertEqual(wallet.send(DEST, 25), 3)
        wallet.call.assert_called_with("wallet/send",
            {"destination": DEST, "amount_sat": 25, "method": "ark"})
        for amount in (True, "25", 0, 501, -1, 0.01):
            with self.assertRaises(ValueError):
                wallet.send(DEST, amount)

    def test_only_matching_bark_receipt_counts(self):
        wallet = Bark()
        record = {"id": 6, "status": "successful", "sent_to": [], "received_on": [
            {"amount_sat": 21, "destination": {"type": "ark", "value": DEST}}]}
        wallet.call = Mock(return_value=[record])
        self.assertIsNone(wallet.movement(DEST, 20, True))
        self.assertIsNone(wallet.movement(DEST, 21, False))
        self.assertIsNone(wallet.movement(DEST+"s", 21, True))
        self.assertEqual(wallet.movement(DEST, 21, True), Movement(6, "successful"))
        record["status"] = "pending"
        self.assertIsNone(wallet.movement(DEST, 21, True))

    @patch("fund.http.client.HTTPSConnection")
    def test_refuse_repeat_funding(self, http):
        wallet = Mock()
        for balance, history in ((100, []), (0, [{"id": 1}])):
            wallet.balance.return_value, wallet.call.return_value = balance, history
            with self.assertRaises(RuntimeError):
                fund(wallet)
        http.assert_not_called()
