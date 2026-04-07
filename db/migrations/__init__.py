import os
import importlib
import logging

logger = logging.getLogger(__name__)


class MigrationRunner:
    """
    Auto-discovers NNN_*.py migration files in this folder,
    tracks applied versions in a schema_migrations table,
    and runs pending ones in order.
    """

    MIGRATIONS_DIR = os.path.dirname(__file__)

    @staticmethod
    async def _ensure_tracking_table(connection):
        await connection.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMP DEFAULT NOW()
            );
        """)

    @staticmethod
    def _discover_migrations():
        """Return sorted list of (version_str, module_name) tuples."""
        migrations = []
        migrations_dir = MigrationRunner.MIGRATIONS_DIR
        for filename in sorted(os.listdir(migrations_dir)):
            if filename.endswith('.py') and filename[0].isdigit():
                version = filename.replace('.py', '')
                module_name = f"db.migrations.{version}"
                migrations.append((version, module_name))
        return migrations

    @staticmethod
    async def run(pool):
        """Run all pending migrations in order."""
        async with pool.acquire() as connection:
            await MigrationRunner._ensure_tracking_table(connection)

            applied = set()
            rows = await connection.fetch("SELECT version FROM schema_migrations")
            for row in rows:
                applied.add(row['version'])

            for version, module_name in MigrationRunner._discover_migrations():
                if version in applied:
                    continue

                logger.info(f"Applying migration: {version}")
                module = importlib.import_module(module_name)

                async with connection.transaction():
                    await module.up(connection)
                    await connection.execute(
                        "INSERT INTO schema_migrations (version) VALUES ($1)",
                        version
                    )

                logger.info(f"Migration applied: {version}")
