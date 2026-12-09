from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_single_migration_head() -> None:
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0004_intelligence"]
