class ApprovalRepoMixin:

# region: Approvals Table Methods

    async def insert_approval(
        self,
        user_id,
        wallet_id,
        wallet_address,
        chain,
        token_address,
        spender_address,
        transaction_hash=None,
        status="pending"
    ):
        """
        Insert a new token approval record.
        If the combination of wallet_address, chain, token_address, and spender_address already exists,
        update the existing record with the new values.
        """
        query = """
            INSERT INTO user_approvals (
                user_id,
                wallet_id,
                wallet_address,
                chain,
                token_address,
                spender_address,
                transaction_hash,
                status,
                updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW())
            ON CONFLICT (wallet_address, chain, token_address, spender_address)
            DO UPDATE SET
                transaction_hash = EXCLUDED.transaction_hash,
                status = EXCLUDED.status,
                updated_at = NOW()
            RETURNING id
        """
        values = (
            user_id,
            wallet_id,
            wallet_address,
            chain,
            token_address,
            spender_address,
            transaction_hash,
            status
        )
        result = await self.execute_query(query, values, fetch=True)
        return result[0]['id'] if result else None

    async def update_approval_status(self, approval_id, status, transaction_hash=None):
        """
        Update the status of an existing approval.
        Optionally update the transaction hash if provided.
        """
        if transaction_hash:
            query = """
                UPDATE user_approvals
                SET status = $1, transaction_hash = $2, updated_at = NOW()
                WHERE id = $3
                RETURNING id
            """
            values = (status, transaction_hash, approval_id)
        else:
            query = """
                UPDATE user_approvals
                SET status = $1, updated_at = NOW()
                WHERE id = $2
                RETURNING id
            """
            values = (status, approval_id)

        result = await self.execute_query(query, values, fetch=True)
        return result[0]['id'] if result else None

    async def get_approvals_by_wallet(self, wallet_id=None, wallet_address=None, chain=None, status=None):
        """
        Retrieve approvals for a specific wallet, filtered by wallet_id or wallet_address.
        Optionally filter by chain and status.
        """
        base_query = "SELECT * FROM user_approvals WHERE "
        conditions = []
        params = []

        if wallet_id:
            conditions.append("wallet_id = $" + str(len(params) + 1))
            params.append(wallet_id)

        if wallet_address:
            conditions.append("wallet_address = $" + str(len(params) + 1))
            params.append(wallet_address)

        if chain:
            conditions.append("chain = $" + str(len(params) + 1))
            params.append(chain)

        if status:
            conditions.append("status = $" + str(len(params) + 1))
            params.append(status)

        if not conditions:
            raise ValueError("At least one filter parameter must be provided")

        query = base_query + " AND ".join(conditions) + " ORDER BY created_at DESC"
        return await self.execute_query(query, params, fetch=True)

    async def get_approvals_by_user(self, user_id, chain=None, status=None):
        """
        Retrieve all approvals for a user.
        Optionally filter by chain and status.
        """
        base_query = "SELECT * FROM user_approvals WHERE user_id = $1"
        params = [user_id]

        if chain:
            base_query += " AND chain = $" + str(len(params) + 1)
            params.append(chain)

        if status:
            base_query += " AND status = $" + str(len(params) + 1)
            params.append(status)

        base_query += " ORDER BY created_at DESC"
        return await self.execute_query(base_query, params, fetch=True)

    async def get_approval_by_id(self, approval_id):
        """
        Retrieve a single approval by its ID.
        """
        query = "SELECT * FROM user_approvals WHERE id = $1"
        result = await self.execute_query(query, (approval_id,), fetch=True)
        return result[0] if result else None

    async def delete_approval(self, approval_id):
        """
        Delete an approval by its ID.
        """
        query = "DELETE FROM user_approvals WHERE id = $1 RETURNING id"
        result = await self.execute_query(query, (approval_id,), fetch=True)
        return result[0]['id'] if result else None

    async def get_token_approvals(self, chain, token_address, wallet_address=None):
        """
        Retrieve all approvals for a specific token on a specific chain.
        Optionally filter by wallet_address.
        """
        if wallet_address:
            query = """
                SELECT * FROM user_approvals
                WHERE chain = $1 AND token_address = $2 AND wallet_address = $3
                ORDER BY created_at DESC
            """
            return await self.execute_query(query, (chain, token_address, wallet_address), fetch=True)
        else:
            query = """
                SELECT * FROM user_approvals
                WHERE chain = $1 AND token_address = $2
                ORDER BY created_at DESC
            """
            return await self.execute_query(query, (chain, token_address), fetch=True)

# endregion: Approvals Table Methods
