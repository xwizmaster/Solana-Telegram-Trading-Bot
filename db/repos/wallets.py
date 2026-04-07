from utils.crypto import encrypt_private_key, decrypt_private_key, is_encrypted


class WalletRepoMixin:
    # ---------------------------
    # WALLETS
    # ---------------------------
    #region: Wallet Table Methods

    @staticmethod
    def _decrypt_wallet_rows(rows):
        """Decrypt the private_key field in a list of wallet Record rows."""
        decrypted = []
        for row in rows:
            row_dict = dict(row)
            pk = row_dict.get("private_key", "")
            if pk and is_encrypted(pk):
                row_dict["private_key"] = decrypt_private_key(pk)
            decrypted.append(row_dict)
        return decrypted

    async def insert_wallet(
        self,
        user_id,
        chain,
        address,
        private_key,
        wallet_id,
        shard,
        wallet_name=None,
        is_active=True
    ):
        """
        Insert a new wallet for a user.
        ON CONFLICT (user_id, chain, address) will skip on conflict.
        Private key is encrypted before storage.
        """
        encrypted_key = encrypt_private_key(private_key) if not is_encrypted(private_key) else private_key
        query = """
            INSERT INTO user_wallets
                (user_id, chain, address, private_key, wallet_id, shard, wallet_name, is_active)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (user_id, chain, address) DO NOTHING
        """
        values = (user_id, chain, address, encrypted_key, wallet_id, shard, wallet_name, is_active)
        await self.execute_query(query, values, fetch=False)

    async def update_wallet(self, wallet_id, **kwargs):
        """
        Update specific fields for an existing wallet by id.
        Example usage:
            await update_wallet(1, address="0xNewAddress", private_key="newKey")
        """
        set_parts = []
        values = []
        idx = 1
        for column, val in kwargs.items():
            set_parts.append(f"{column} = ${idx}")
            values.append(val)
            idx += 1

        set_clause = ", ".join(set_parts)
        if not set_clause:
            return  # Nothing to update

        query = f"UPDATE user_wallets SET {set_clause} WHERE id = ${idx}"
        values.append(wallet_id)

        await self.execute_query(query, values, fetch=False)

    async def get_wallets_by_user(self, user_id, chain=None):
        """
        Retrieve all wallets for a given user.
        If chain is provided, filter by chain as well.
        Private keys are decrypted before returning.
        """
        if chain:
            query = """
                SELECT * FROM user_wallets
                WHERE user_id = $1
                  AND chain = $2
                ORDER BY created_at ASC
            """
            rows = await self.execute_query(query, (user_id, chain), fetch=True)
        else:
            query = """
                SELECT * FROM user_wallets
                WHERE user_id = $1
                ORDER BY created_at ASC
            """
            rows = await self.execute_query(query, (user_id,), fetch=True)
        return self._decrypt_wallet_rows(rows) if rows else []

    async def delete_wallet(self, wallet_id):
        """Delete a wallet by id."""
        query = "DELETE FROM user_wallets WHERE id = $1"
        await self.execute_query(query, (wallet_id,), fetch=False)

    async def get_wallet_by_id(self, wallet_id):
        """Retrieve a wallet by its ID. Private key is decrypted."""
        query = "SELECT * FROM user_wallets WHERE id = $1"
        rows = await self.execute_query(query, (wallet_id,), fetch=True)
        return self._decrypt_wallet_rows(rows) if rows else []

    async def update_wallet_name(self, wallet_id, new_name):
        """Update the name of a wallet by its ID."""
        query = "UPDATE user_wallets SET wallet_name = $1 WHERE id = $2"
        await self.execute_query(query, (new_name, wallet_id), fetch=False)

    #endregion
