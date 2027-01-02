import json
import os
import subprocess
import tempfile
import unittest

import version


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.dir = tempfile.TemporaryDirectory()
        os.chdir(self.dir.name)
        self.git("init", "-q", "-b", "main")
        self.commit("start")

    def tearDown(self):
        os.chdir(self.old)
        self.dir.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                        "-c", "tag.gpgsign=false", *args], check=True, capture_output=True)

    def commit(self, subject, body=""):
        self.git("commit", "-q", "--allow-empty", "-m", subject, *(["-m", body] if body else []))

    def merge(self, title):
        self.commit("Merge pull request #1 from x/y", title)

    def test_first_version_counts_candidates(self):
        self.assertEqual(version.next_version()["rc"], "v1.0.0-rc.1")
        self.git("tag", "v1.0.0-rc.1")
        self.assertEqual(version.next_version()["rc"], "v1.0.0-rc.1")  # same commit again
        self.merge("fix: a")
        self.assertEqual(version.next_version()["rc"], "v1.0.0-rc.2")

    def test_titles_decide_the_bump(self):
        self.git("tag", "v1.0.0")
        self.assertEqual(version.next_version(), {"version": "1.0.0", "rc": ""})
        self.merge("fix: footer")
        self.assertEqual(version.next_version()["rc"], "v1.0.1-rc.1")
        self.git("tag", "v1.0.1-rc.1")
        self.merge("feat(api): report")
        self.assertEqual(version.next_version()["rc"], "v1.1.0-rc.1")
        self.git("tag", "v1.1.0-rc.1")
        self.merge("Bump pytest from 1 to 2")
        self.assertEqual(version.next_version()["rc"], "v1.1.0-rc.2")
        self.merge("feat!: new sign-in")
        self.assertEqual(version.next_version()["rc"], "v2.0.0-rc.1")

    def test_only_a_newer_candidate_goes_to_prod(self):
        with self.assertRaises(SystemExit):
            version.release("")
        self.git("tag", "v1.0.0-rc.1")
        got = version.release("")
        self.assertEqual((got["tag"], got["rc"], got["previous"]), ("v1.0.0", "v1.0.0-rc.1", ""))
        self.assertEqual(got["reapply"], "false")
        self.git("tag", "v1.0.0")
        for bad in ("v9.9.9-rc.1", "v9.9.9", "main; rm -rf /"):
            with self.assertRaises(SystemExit):
                version.release(bad)

    def test_the_released_version_can_be_applied_again(self):
        self.git("tag", "v1.0.0-rc.1")
        self.merge("fix: a")
        self.git("tag", "v1.0.0-rc.2")
        self.git("tag", "v1.0.0")
        released = version.release("")
        for wanted in ("", "v1.0.0", "v1.0.0-rc.2"):
            got = version.release(wanted)
            self.assertEqual((got["tag"], got["sha"], got["reapply"]), ("v1.0.0", released["sha"], "true"))
        with self.assertRaises(SystemExit):  # an older commit of the same version: that is a rollback
            version.release("v1.0.0-rc.1")
        self.merge("fix: b")  # something new wins over applying again
        self.git("tag", "v1.0.1-rc.1")
        self.assertEqual(version.release("")["reapply"], "false")
        self.assertEqual(version.release("v1.0.0")["reapply"], "true")

    def test_release_json_lists_the_changes(self):
        self.git("tag", "v1.0.0")
        self.merge("feat: report")
        self.git("tag", "v1.1.0-rc.1")
        version.record("v1.1.0-rc.1")
        with open("release.json") as f:
            got = json.load(f)
        self.assertEqual((got["version"], got["changes"]), ("v1.1.0", ["feat: report"]))

    def test_only_removals_in_upgrade_are_risky(self):
        base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        os.makedirs("apps/api/alembic/versions")
        for name, up in (("add", "op.add_column('a', c)"), ("gone", "op.drop_column('a', 'b')")):
            with open(f"apps/api/alembic/versions/{name}.py", "w") as f:
                f.write(f"def upgrade():\n    {up}\n\ndef downgrade():\n    op.drop_table('a')\n")
        self.git("add", "-A")
        self.commit("feat: tables")
        self.assertEqual(version.risky(base, "HEAD"), ["apps/api/alembic/versions/gone.py"])


if __name__ == "__main__":
    unittest.main()
