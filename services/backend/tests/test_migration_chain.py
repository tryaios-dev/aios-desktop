"""The migrations form one straight, numbered chain (0001 -> 0002 -> ... -> head).

Two pull requests that each add a migration pass on their own, but once both are merged main can
have two files with the same revision id (Alembic silently keeps one of them, so its tables are
never created) or two heads (migrate refuses to run). Both happened once with two 0028 migrations.
CI requires a pull request to be up to date with main before it merges, so this test runs on the
merged result and stops it.
"""

import ast
import re
from collections import Counter
from pathlib import Path

from alembic.script import ScriptDirectory

from db.migrate import MIGRATIONS_DIR

VERSIONS = MIGRATIONS_DIR / "versions"
FILE_NAME = re.compile(r"^(\d{4})_\w+\.py$")


def _assigned(tree: ast.Module, name: str) -> object:
    """The literal value a migration file assigns to ``name`` (``revision``, ``down_revision``)."""
    for node in tree.body:
        if isinstance(node, ast.AnnAssign | ast.Assign):
            targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
            if any(isinstance(t, ast.Name) and t.id == name for t in targets) and node.value:
                return ast.literal_eval(node.value)
    raise AssertionError(f"no {name} assignment")


def _files() -> list[Path]:
    return sorted(p for p in VERSIONS.glob("*.py") if p.name != "__init__.py")


def test_every_migration_file_is_numbered() -> None:
    wrong = [p.name for p in _files() if not FILE_NAME.match(p.name)]
    assert not wrong, f"migration files must be named NNNN_<slug>.py: {wrong}"


def test_revision_ids_are_unique_and_match_the_file_number() -> None:
    revisions = {p.name: _assigned(ast.parse(p.read_text("utf-8")), "revision") for p in _files()}
    duplicates = [rev for rev, n in Counter(revisions.values()).items() if n > 1]
    assert not duplicates, (
        f"revision ids used by more than one file: {duplicates}. Renumber the newer migration "
        "(revision, down_revision, file name) on top of main."
    )
    for name, rev in revisions.items():
        match = FILE_NAME.match(name)
        assert match and rev == match.group(1), f"{name}: revision {rev!r} != file number"


def test_each_migration_revises_the_one_before() -> None:
    previous: str | None = None
    for path in _files():
        tree = ast.parse(path.read_text("utf-8"))
        down = _assigned(tree, "down_revision")
        assert down == previous, f"{path.name}: down_revision {down!r}, expected {previous!r}"
        previous = str(_assigned(tree, "revision"))


def test_exactly_one_head() -> None:
    heads = ScriptDirectory(str(MIGRATIONS_DIR)).get_heads()
    newest = FILE_NAME.match(_files()[-1].name)
    assert newest is not None
    assert heads == [newest.group(1)], f"expected one head, the newest file; got {heads}"
