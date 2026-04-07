"""Encrypt existing plaintext private keys in user_wallets."""

from utils.crypto import encrypt_private_key, is_encrypted


async def up(connection):
    rows = await connection.fetch("SELECT id, private_key FROM user_wallets")
    for row in rows:
        pk = row["private_key"]
        if pk and not is_encrypted(pk):
            encrypted = encrypt_private_key(pk)
            await connection.execute(
                "UPDATE user_wallets SET private_key = $1 WHERE id = $2",
                encrypted,
                row["id"],
            )
