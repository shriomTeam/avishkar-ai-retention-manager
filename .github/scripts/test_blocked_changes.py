"""Tests for blocked-changes.jq, the check that stops a Terraform plan that deletes or replaces something."""

import json
import subprocess
import unittest
from pathlib import Path

FILTER = Path(__file__).with_name("blocked-changes.jq")
VERSION = "google_secret_manager_secret_version"


def change(kind, *actions, address=None):
    return {"address": address or f"module.stack.{kind}.x", "type": kind, "change": {"actions": list(actions)}}


def blocked(*changes, plan=None):
    plan = {"resource_changes": list(changes)} if plan is None else plan
    done = subprocess.run(["jq", "-r", "-f", str(FILTER)], input=json.dumps(plan), capture_output=True, text=True,
                          check=True)
    return done.stdout.split()


class BlockedChanges(unittest.TestCase):
    def test_a_replaced_secret_version_passes_in_either_order(self):
        self.assertEqual(blocked(change(VERSION, "delete", "create")), [])
        self.assertEqual(blocked(change(VERSION, "create", "delete")), [])

    def test_a_deleted_secret_version_is_blocked(self):
        self.assertEqual(blocked(change(VERSION, "delete", address="a.gone")), ["a.gone"])

    def test_other_types_are_blocked_when_deleted_or_replaced(self):
        for kind in ("google_secret_manager_secret", "google_sql_database_instance", "random_id", "random_password",
                     "google_secret_manager_secret_iam_member", "google_cloud_run_v2_service"):
            for actions in (["delete"], ["delete", "create"], ["create", "delete"]):
                with self.subTest(kind=kind, actions=actions):
                    self.assertEqual(blocked(change(kind, *actions, address="a.b")), ["a.b"])

    def test_harmless_changes_pass(self):
        for actions in (["no-op"], ["create"], ["update"], ["read"], ["forget"]):
            with self.subTest(actions=actions):
                self.assertEqual(blocked(change("google_sql_database_instance", *actions)), [])

    def test_one_allowed_replacement_does_not_hide_the_rest(self):
        self.assertEqual(
            blocked(change(VERSION, "delete", "create", address="ok.version"),
                    change("google_sql_database_instance", "delete", "create", address="bad.database"),
                    change(VERSION, "delete", address="bad.version")),
            ["bad.database", "bad.version"])

    def test_a_plan_without_changes_passes(self):
        self.assertEqual(blocked(plan={}), [])
        self.assertEqual(blocked(), [])


if __name__ == "__main__":
    unittest.main()
