import asyncpg

from db.repos import (
    UserRepoMixin,
    WalletRepoMixin,
    SettingsRepoMixin,
    TransactionRepoMixin,
    ScanRepoMixin,
    ApprovalRepoMixin,
    VolumeRepoMixin,
)
from db.migrations import MigrationRunner


class DatabaseHandler(
    UserRepoMixin,
    WalletRepoMixin,
    SettingsRepoMixin,
    TransactionRepoMixin,
    ScanRepoMixin,
    ApprovalRepoMixin,
    VolumeRepoMixin,
):
    def __init__(self, db_config):
        self.db_config = db_config
        self.pool = None

    async def initialize(self):
        self.pool = await asyncpg.create_pool(**self.db_config)
        await MigrationRunner.run(self.pool)

    async def close(self):
        await self.pool.close()

    async def execute_query(self, query, values=None, fetch=False):
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                if fetch:
                    return await connection.fetch(query, *values) if values else await connection.fetch(query)
                else:
                    await connection.execute(query, *values) if values else await connection.execute(query)
