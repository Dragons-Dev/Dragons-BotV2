from datetime import UTC, datetime
import importlib
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from utils.orm_database import NON_EXTENSION_FILES, ORMDataBase
from utils.utils import VersionInfo


def _discover_extension_modules() -> list[str]:
    project_root = Path(__file__).resolve().parents[1]
    extensions_root = project_root / "extensions"
    modules: list[str] = []
    for root, _dirs, files in os.walk(extensions_root):
        for file in sorted(files):
            if file.endswith(".py") and not file.startswith("_") and file not in NON_EXTENSION_FILES:
                rel_path = os.path.relpath(os.path.join(root, file), project_root)
                modules.append(rel_path.replace(os.sep, ".").removesuffix(".py"))
    return sorted(modules)


class TestExtensionSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_all_extensions_import_and_setup_cleanly(self) -> None:
        ext_modules = _discover_extension_modules()
        self.assertGreater(len(ext_modules), 0, "Expected at least one extension module")

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        session_maker = async_sessionmaker(engine, expire_on_commit=False)
        db = ORMDataBase.__new__(ORMDataBase)
        db.engine = engine
        db.AsyncSessionLocal = session_maker
        db.logger = None

        try:
            for ext_name in ext_modules:
                with self.subTest(extension=ext_name):
                    module = importlib.import_module(ext_name)
                    setup_fn = getattr(module, "setup", None)
                    self.assertTrue(callable(setup_fn), f"{ext_name} is missing a callable setup(client)")
                    assert callable(setup_fn)

                    mock_bot = MagicMock()
                    mock_bot.boot_time = datetime.now(UTC)
                    mock_bot.version = VersionInfo(3, 3, 0, "")
                    mock_bot.db = db
                    mock_bot.sts = MagicMock()
                    mock_bot.add_cog = MagicMock()
                    mock_bot.add_check = MagicMock()

                    setup_fn(mock_bot)
        finally:
            await engine.dispose()
