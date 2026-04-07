class TransactionRepoMixin:
    # ---------------------------
    # TRANSACTIONS
    # ---------------------------
    #region: Transaction Table Methods
    async def insert_transaction(
        self,
        user_id,
        chain,
        tx_type,
        token,
        native_amount=0,
        dollar_amount=0,
        token_amount=0,
        transaction_hash=None
    ):
        """
        Insert a new transaction record.
        ON CONFLICT(chain, transaction_hash) DO NOTHING
        will skip insertion if that pair already exists.
        """
        query = """
            INSERT INTO user_transactions (
                user_id,
                chain,
                type,
                token,
                native_amount,
                dollar_amount,
                token_amount,
                transaction_hash
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (chain, transaction_hash) DO NOTHING
        """
        values = (user_id, chain, tx_type, token, native_amount, dollar_amount, token_amount, transaction_hash)
        await self.execute_query(query, values, fetch=False)

    async def get_transactions_by_user(self, user_id, chain=None, limit=None):
        """
        Retrieve transactions filtered by user_id and optionally chain.
        Optionally limit the number of results.
        """
        base_query = """
            SELECT * FROM user_transactions
            WHERE user_id = $1
        """
        params = [user_id]

        if chain:
            base_query += " AND chain = $2"
            params.append(chain)

        base_query += " ORDER BY timestamp DESC"

        if limit is not None:
            base_query += f" LIMIT {int(limit)}"

        return await self.execute_query(base_query, params, fetch=True)

    async def get_transaction_by_id(self, tx_id):
        """
        Retrieve a single transaction by its primary key.
        """
        query = """
            SELECT * FROM user_transactions WHERE id = $1
        """
        return await self.execute_query(query, (tx_id,), fetch=True)

    async def delete_transaction(self, tx_id):
        """
        Delete a transaction by ID.
        """
        query = "DELETE FROM user_transactions WHERE id = $1"
        await self.execute_query(query, (tx_id,), fetch=False)

    async def get_user_transactions(self, user_id, token_address=None, tx_type=None, chain=None, limit=None):
        """
        Retrieve transactions with advanced filtering by token address and transaction type.
        This is specifically designed for PnL calculations.
        """
        base_query = """
            SELECT * FROM user_transactions
            WHERE user_id = $1
        """
        params = [user_id]

        if token_address:
            base_query += " AND token = $" + str(len(params) + 1)
            params.append(token_address)

        if tx_type:
            base_query += " AND type = $" + str(len(params) + 1)
            params.append(tx_type)

        if chain:
            base_query += " AND chain = $" + str(len(params) + 1)
            params.append(chain)

        base_query += " ORDER BY timestamp DESC"

        if limit is not None:
            base_query += f" LIMIT {int(limit)}"

        return await self.execute_query(base_query, params, fetch=True)
    #endregion
