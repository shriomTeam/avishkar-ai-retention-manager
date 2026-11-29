"""Modular monolith rule: a module may use another module only through its package interface.

Allowed:  from app.modules.patients import Patient          (public interface)
Forbidden: from app.modules.patients.service import x        (reaching inside another module)
"""

import re
from pathlib import Path

MODULES = Path(__file__).resolve().parents[1] / "app" / "modules"
DEEP = re.compile(r"^\s*(?:from|import)\s+app\.modules\.(\w+)\.\w+", re.M)


def test_modules_only_import_each_other_through_public_interface():
    bad = []
    for f in MODULES.rglob("*.py"):
        own = f.relative_to(MODULES).parts[0]
        for m in DEEP.finditer(f.read_text()):
            if m.group(1) != own:
                bad.append(f"{f.relative_to(MODULES)} -> app.modules.{m.group(1)}...")
    assert not bad, "Deep cross-module imports:\n" + "\n".join(bad)


def test_reports_does_not_import_other_modules():
    for f in (MODULES / "reports").glob("*.py"):
        if f.name in ("router.py", "__init__.py"):
            continue
        assert "from app.modules" not in f.read_text(), f"{f.name} must stay a pure SQL read model"
