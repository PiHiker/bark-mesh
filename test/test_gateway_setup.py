"""Synthetic Compose profiles only. No containers or wallet operations."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import gateway_setup


def config(chain="signet", relay="0"):
    env = dict(BM_NETWORK=chain, BM_EGRESS="tor", TOR_SOCKS="private-setting")
    services = {n: {"environment": env.copy()} for n in ("broker", "dashboard", "route-b")}
    services["route-b"]["network_mode"] = "none"
    for side, route in (("a", "none"), ("b", "service:route-b")):
        services["station-"+side] = dict(network_mode=route,
            environment=dict(env, SIDE=side, LINK_MODE="hybrid"))
    services["station-b"]["environment"]["BM_RELAY_ONLY"] = relay
    services["bark-a"] = dict(network_mode="service:station-a")
    services["bark-b"] = dict(network_mode="service:route-b")
    return services


class GatewaySetup(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.run = self.enterContext(patch("gateway_setup.subprocess.run"))
        self.read = self.enterContext(patch("gateway_setup.doctor.run"))

    def load(self, services, active=b""):
        self.read.side_effect = [json.dumps({"services": services}), active]

    def test_plan_is_private_and_read_only(self):
        self.load(config())
        gateway_setup.main("signet", ["plan"])
        self.assertEqual(self.read.call_count, 1)
        self.run.assert_not_called()
        self.assertIn("bark-b", self.out.getvalue())
        self.assertNotIn("private-setting", self.out.getvalue())

    def test_only_start_requested_services(self):
        for relay, wallets in [("1", ["bark-a"]), ("0", ["bark-b", "bark-a"])]:
            for chain, flags in [("signet", []), ("mainnet", ["--confirm-mainnet"])]:
                self.load(config(chain, relay))
                gateway_setup.main(chain, ["up", *flags])
                self.run.assert_called_once_with(["docker","compose","up","-d","--no-build",
                    "station-b","station-a",*wallets], check=True)
                self.run.reset_mock()

    def test_refuse_running_pair_or_wrong_confirmation(self):
        for chain, args, active in (("mainnet", ["up"], b""),
                ("signet", ["up", "--confirm-mainnet"], b""), ("signet", ["up"], b"running")):
            self.load(config(chain), active)
            with self.assertRaises(SystemExit):
                gateway_setup.main(chain, args)
        self.run.assert_not_called()

    def test_reject_mismatched_routes_and_invalid_role(self):
        for key, value in (("BM_RELAY_ONLY","yes"), ("BM_NETWORK","mainnet"),
                           ("BM_EGRESS","direct"), ("LINK_MODE","direct")):
            services = config()
            services["station-b"]["environment"][key] = value
            self.load(services)
            with self.assertRaises((SystemExit, ValueError)):
                gateway_setup.main("signet", ["up"])
        self.run.assert_not_called()

    def test_init_checks_role_network_and_running_daemon(self):
        for chain, relay, args in (
            ("signet", "1", ["init", "b"]),
            ("signet", "0", ["init", "b"]),
            ("mainnet", "0", ["init", "a"]),
            ("mainnet", "0", ["init", "b"]),
            ("signet", "0", ["init", "both"]),
        ):
            self.load(config(chain, relay))
            with self.assertRaises(SystemExit):
                gateway_setup.main(chain, args)
        self.run.assert_not_called()

    def test_init_only_one_wallet_after_verification(self):
        for side, relay in [("a","1"), ("b","0")]:
            self.load(config("mainnet", relay), b"running")
            gateway_setup.main("mainnet", ["init",side,"--confirm-mainnet"])
            verify, init = self.run.call_args_list
            self.assertEqual(verify.args[0], ["sh","gateway/check.sh"])
            self.assertTrue(verify.kwargs["check"])
            self.assertEqual(init.args[0], ["docker","compose","exec","-T","station-"+side,
                                          "python3","-B","-","mainnet",side])
            self.run.reset_mock()


class Initialize(unittest.TestCase):
    def setUp(self):
        import runpy
        import os
        self.init = runpy.run_path("gateway/init_wallet.py")["initialize"]
        self.enterContext(patch.dict(os.environ, BM_NETWORK="signet", SIDE="b",
            LINK_MODE="hybrid", BM_EGRESS="tor", BM_RELAY_ONLY="0"))
        self.enterContext(patch("routes.require_loopback"))
        self.enterContext(patch("bark.checked_host", return_value="example.invalid"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.rpc = self.enterContext(patch("bark.Bark.call"))

    def test_wrong_live_network_role_and_station_block_creation(self):
        import os
        for chain,side,env in (("mainnet","b",{}), ("signet","a",{}),
                              ("signet","b",dict(BM_RELAY_ONLY="1")),
                              ("signet","b",dict(BM_EGRESS="direct"))):
            with patch.dict(os.environ,env), self.assertRaises(SystemExit):
                self.init(chain, side)
        self.rpc.assert_not_called()

    def test_existing_wallet_is_never_replaced(self):
        self.rpc.return_value = {"fingerprint":"existing"}
        with self.assertRaises(SystemExit):
            self.init("signet", "b")
        self.rpc.assert_called_once_with("wallet")

    def test_create_once_then_verify_network(self):
        self.rpc.side_effect = [{}, {}, {"network":"signet"}]
        self.init("signet", "b")
        self.assertEqual([c.args[0] for c in self.rpc.call_args_list],
                         ["wallet", "wallet/create", "wallet/ark-info"])

    def test_uncertain_creation_is_not_retried(self):
        self.rpc.side_effect = [{}, TimeoutError("private-setting")]
        with self.assertRaises(SystemExit) as result:
            self.init("signet", "b")
        self.assertNotIn("private-setting", str(result.exception))
        self.assertEqual(self.rpc.call_count,2)
