import ssl
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from resellerbot_studio import config
from resellerbot_studio.security import generate_encryption_key

REPO_ROOT = Path(__file__).resolve().parents[3]


class WorkspaceConfigurationTests(TestCase):
    def test_loads_environment_from_repository_root(self) -> None:
        with patch.object(config, "load_dotenv") as load_dotenv:
            config.load_environment()

        load_dotenv.assert_called_once_with(REPO_ROOT / ".env", encoding="utf-8-sig")

    def test_requires_database_url(self) -> None:
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(config, "load_environment"),
            self.assertRaisesRegex(SystemExit, "DATABASE_URL"),
        ):
            config.load_database_url()

    def test_normalizes_neondb_and_postgres_urls(self) -> None:
        neon_url = (
            "postgres://neondb_owner:secret@ep-cool-mode-pooler.ap-southeast-1.aws.neon.tech"
            "/neondb?sslmode=require&channel_binding=require"
        )
        url, connect_args = config.normalize_database_url(neon_url)
        self.assertEqual(url.drivername, "postgresql+asyncpg")
        self.assertEqual(dict(url.query), {})
        self.assertEqual(connect_args["statement_cache_size"], 0)
        self.assertIsInstance(connect_args["ssl"], ssl.SSLContext)

        local_pg = "postgresql://postgres:postgres@127.0.0.1:5432/resellerbot_test?sslmode=disable"
        local_url, local_args = config.normalize_database_url(local_pg)
        self.assertEqual(local_url.drivername, "postgresql+asyncpg")
        self.assertEqual(dict(local_url.query), {})
        self.assertEqual(local_args["statement_cache_size"], 0)
        self.assertIs(local_args["ssl"], False)

    def test_load_database_url_preserves_postgres_tls_options_until_engine_creation(self) -> None:
        raw_url = (
            "postgresql://dbuser:dbpass@db.example.test/telebot"
            "?sslmode=verify-full&channel_binding=require"
        )
        with (
            patch.dict("os.environ", {"DATABASE_URL": raw_url}, clear=True),
            patch.object(config, "load_environment"),
        ):
            loaded_url = config.load_database_url()

        self.assertEqual(loaded_url.get_backend_name(), "postgresql")
        self.assertEqual(loaded_url.query["sslmode"], "verify-full")
        normalized_url, connect_args = config.normalize_database_url_obj(loaded_url)
        self.assertEqual(normalized_url.drivername, "postgresql+asyncpg")
        self.assertIsInstance(connect_args["ssl"], ssl.SSLContext)

    def test_resolves_relative_sqlite_paths_when_explicitly_set(self) -> None:
        with (
            patch.dict(
                "os.environ", {"DATABASE_URL": "sqlite+aiosqlite:///./data/shop.db"}, clear=True
            ),
            patch.object(config, "load_environment"),
        ):
            self.assertEqual(
                config.load_database_url().database, (REPO_ROOT / "data/shop.db").as_posix()
            )

    def test_loads_and_validates_encryption_key(self) -> None:
        valid_key = generate_encryption_key()
        with (
            patch.dict("os.environ", {"APP_ENCRYPTION_KEY": valid_key}, clear=True),
            patch.object(config, "load_environment"),
        ):
            self.assertEqual(config.load_encryption_key(), valid_key)

        for bad_env in ({}, {"APP_ENCRYPTION_KEY": "not-a-valid-fernet-key"}):
            with (
                self.subTest(bad_env=bad_env),
                patch.dict("os.environ", bad_env, clear=True),
                patch.object(config, "load_environment"),
                self.assertRaisesRegex(SystemExit, "APP_ENCRYPTION_KEY"),
            ):
                config.load_encryption_key()
