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
