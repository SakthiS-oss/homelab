"""Tests for drift.py and lab.py. No network or AWS account needed.

Run from the lab-04-automation folder:  python -m unittest discover tests -v
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB))

import drift
import lab
import yaml

DESIGN = yaml.safe_load((LAB / "intended.yaml").read_text())


def check(folder):
    state = drift.collect(LAB / "captures" / folder)
    return (drift.check_wireguard(DESIGN["wireguard"], state)
            + drift.check_bgp(DESIGN, state)
            + drift.check_bfd(DESIGN["neighbors"], state)
            + drift.check_routes(DESIGN["routes"], state))


def change(name, action="Modify", replacement="False"):
    return {"ResourceChange": {"LogicalResourceId": name, "Action": action,
                               "Replacement": replacement}}


class DriftTests(unittest.TestCase):
    def test_healthy_network_has_no_drift(self):
        self.assertEqual(check("baseline"), [])

    def test_failover_is_reported(self):
        found = check("failover")
        self.assertEqual(len(found), 4)
        self.assertIn("Route 10.1.0.0/16 best path: expected 10.99.0.1, got 10.99.0.5", found)

    def test_everything_down_is_reported(self):
        self.assertEqual(len(check("all-down")), 7)

    def test_recent_restart_is_reported(self):
        state = drift.collect(LAB / "captures" / "baseline")
        for peer in state["bgp-summary.json"]["ipv4Unicast"]["peers"].values():
            peer["peerUptimeMsec"] = 2000
        self.assertEqual(len(drift.check_bgp(DESIGN, state, now=1)), 2)


class ChangeSetTests(unittest.TestCase):
    def test_security_group_edit_is_safe(self):
        self.assertEqual(lab.find_unsafe_changes([change("HubSecurityGroup")]), [])

    def test_anything_else_is_unsafe(self):
        for bad in (change("Hub", replacement="True"),
                    change("App", replacement="Conditional"),
                    change("Hub"),
                    change("HubSecurityGroup", replacement="True"),
                    change("HubSecurityGroup", action="Remove")):
            self.assertEqual(len(lab.find_unsafe_changes([change("HubSecurityGroup"), bad])), 1)

    def test_unpinned_ami_is_refused_before_any_change_set(self):
        instances = {"Hub": {"ImageId": "ami-hub"}, "App": {"ImageId": "ami-app"}}
        parameters = {"MyIpCidr": "192.0.2.1/32", "HubAmiId": "", "AppAmiId": "ami-app"}
        with mock.patch.object(lab, "get_parameters", return_value=parameters), \
             mock.patch.object(lab, "aws") as aws:
            with self.assertRaises(lab.LabError):
                lab.allow_my_ip("192.0.2.2", instances)
            aws.assert_not_called()


if __name__ == "__main__":
    unittest.main()
