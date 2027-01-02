"""Version numbers from git tags and pull request titles. Nobody types them.

  version.py next              the version of this commit: a release candidate (v1.2.0-rc.3)
  version.py release [RC]      check that an rc may go to prod (empty = the newest), and print what it is. With
                               nothing new, or with the released version, it says to apply that version again
  version.py record RC         write release.json and notes.md for the release of RC
  version.py risky BASE HEAD   list new database changes that remove or rename something
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

FINAL = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
RC = re.compile(r"^v(\d+)\.(\d+)\.(\d+)-rc\.(\d+)$")
RISKY = re.compile(r"drop_(column|table)|rename_table|new_column_name|\b(DROP (TABLE|COLUMN)|RENAME)\b", re.I)
BREAKING = re.compile(r"^\w+(\([\w./-]+\))?!:")
FEATURE = re.compile(r"^feat(\([\w./-]+\))?:")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def tags(pattern: re.Pattern, *git_args: str) -> dict[tuple[int, ...], str]:
    found = {}
    for name in git("tag", "--list", "v*", *git_args).splitlines():
        if m := pattern.match(name):
            found[tuple(int(x) for x in m.groups())] = name
    return found


def titles(since: str | None, until: str = "HEAD") -> list[str]:
    """Pull request titles merged after `since`. A GitHub merge commit keeps the title in its body."""
    if since is None:
        return []
    log = git("log", "--first-parent", "--format=%s%x01%b%x00", f"{since}..{until}")
    out = []
    for entry in filter(str.strip, log.split("\x00")):
        subject, _, body = entry.strip().partition("\x01")
        merged = subject.startswith("Merge pull request") and body.strip()
        out.append(body.strip().splitlines()[0] if merged else subject)
    return out


def bump(last: tuple[int, ...], merged: list[str]) -> tuple[int, int, int]:
    major, minor, patch = last
    if any(BREAKING.match(t) for t in merged):
        return major + 1, 0, 0
    if any(FEATURE.match(t) for t in merged):
        return major, minor + 1, 0
    return major, minor, patch + 1


def next_version() -> dict[str, str]:
    finals = tags(FINAL)
    last = max(finals) if finals else None
    merged = titles(finals[last] if last else None)
    if last and not merged:  # this commit is already released
        return {"version": ".".join(map(str, last)), "rc": ""}
    version = bump(last, merged) if last else (1, 0, 0)
    number = ".".join(map(str, version))
    here = [name for v, name in tags(RC, "--points-at", "HEAD").items() if v[:3] == version]
    if here:  # a second run of the same commit
        return {"version": number, "rc": here[0]}
    count = max((v[3] for v in tags(RC) if v[:3] == version), default=0)
    return {"version": number, "rc": f"v{number}-rc.{count + 1}"}


def release(wanted: str) -> dict[str, str]:
    rcs, finals = tags(RC), tags(FINAL)
    if not rcs:
        raise SystemExit("There is no release candidate yet. Merge to main and approve the dev release first.")
    wanted = wanted or rcs[max(rcs)]
    last = finals[max(finals)] if finals else ""
    version = max(finals) if wanted == last else next((v[:3] for v, name in rcs.items() if name == wanted), None)
    if version is None:
        raise SystemExit(f"{wanted!r} is not a release candidate tag or the released version.")
    sha = git("rev-list", "-n", "1", wanted)
    # The released commit again: new secrets and variables reach prod without a new version.
    again = bool(last) and version == max(finals) and sha == git("rev-list", "-n", "1", last)
    if last and version <= max(finals) and not again:
        raise SystemExit(f"{wanted} is not newer than {last}. To go back, use the Rollback workflow.")
    number = ".".join(map(str, version))
    return {"version": number, "tag": f"v{number}", "rc": wanted, "sha": sha, "previous": last,
            "reapply": "true" if again else "false"}


def risky(base: str, head: str) -> list[str]:
    """New migrations whose upgrade() removes or renames something: the old version cannot run on them."""
    added = git("diff", "--name-only", "--diff-filter=A", base, head, "--", "apps/api/alembic/versions")
    found = []
    for path in added.splitlines():
        upgrade = git("show", f"{head}:{path}").partition("def upgrade")[2].partition("def downgrade")[0]
        if RISKY.search(upgrade):
            found.append(path)
    return found


def record(rc: str) -> None:
    info = release(rc)
    since = info["previous"] or None
    changes = titles(since, info["sha"]) if since else []
    if since is None:  # the first release: everything up to it
        log = git("log", "--first-parent", "--format=%s", info["sha"])
        changes = log.splitlines()
    server, repo, run = (os.environ.get(k, "") for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    with open("release.json", "w") as f:
        json.dump({"version": info["tag"], "release_candidate": info["rc"], "commit": info["sha"],
                   "released_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "approved_run": f"{server}/{repo}/actions/runs/{run}", "changes": changes[:200]}, f, indent=2)
    with open("notes.md", "w") as f:
        f.write("".join(f"- {c}\n" for c in changes[:200]))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "next":
        result = next_version()
    elif command == "release":
        result = release(sys.argv[2].strip() if len(sys.argv) > 2 else "")
    elif command == "record" and len(sys.argv) > 2:
        record(sys.argv[2])
        result = {}
    elif command == "risky" and len(sys.argv) > 3:
        for path in risky(sys.argv[2], sys.argv[3]):
            print(f"::warning file={path}::Removes or renames database objects. A rollback past this can fail.")
        result = {}
    else:
        raise SystemExit(__doc__)
    print("\n".join(f"{k}={v}" for k, v in result.items()))
