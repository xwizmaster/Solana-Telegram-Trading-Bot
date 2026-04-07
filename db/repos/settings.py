class SettingsRepoMixin:
    # ---------------------------
    # SETTINGS
    # ---------------------------
    #region: Settings Table Methods
    async def get_user_settings(self, user_id, chain=None, action_type=None):
        """
        Returns a list of records. Typically you'd expect either zero or one record
        for (user_id, chain, action_type) due to the UNIQUE constraint.
        """
        if chain and action_type:
            query = """
                SELECT * FROM user_settings
                WHERE user_id = $1 AND chain = $2 AND action_type = $3
            """
            return await self.execute_query(query, (user_id, chain, action_type), fetch=True)
        elif chain:
            query = """
                SELECT * FROM user_settings
                WHERE user_id = $1 AND chain = $2
            """
            return await self.execute_query(query, (user_id, chain), fetch=True)
        else:
            query = """
                SELECT * FROM user_settings
                WHERE user_id = $1
            """
            return await self.execute_query(query, (user_id,), fetch=True)

    async def upsert_user_settings(
        self,
        user_id,
        chain,
        action_type,
        min_liquidity=0,
        max_market_cap=0,
        max_buy_tax=100,
        max_sell_tax=100,
        gas_price_1=3,
        gas_price_2=5,
        gas_price_3=7,
        slippage=100,
        buy_amount_1=0.01,
        buy_amount_2=0.025,
        buy_amount_3=0.05,
        buy_amount_4=0.1,
        buy_amount_5=0.25,
        buy_amount_6=0.5,
        buy_amount_7=1
    ):
        """Insert or update user settings."""
        query = """
            INSERT INTO user_settings (
                user_id, chain, action_type,
                min_liquidity, max_market_cap, max_buy_tax, max_sell_tax,
                gas_price_1, gas_price_2, gas_price_3, slippage,
                buy_amount_1, buy_amount_2, buy_amount_3, buy_amount_4, buy_amount_5, buy_amount_6, buy_amount_7
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18)
            ON CONFLICT (user_id, chain, action_type)
            DO UPDATE SET
                min_liquidity = EXCLUDED.min_liquidity,
                max_market_cap = EXCLUDED.max_market_cap,
                max_buy_tax = EXCLUDED.max_buy_tax,
                max_sell_tax = EXCLUDED.max_sell_tax,
                gas_price_1 = EXCLUDED.gas_price_1,
                gas_price_2 = EXCLUDED.gas_price_2,
                gas_price_3 = EXCLUDED.gas_price_3,
                slippage = EXCLUDED.slippage,
                buy_amount_1 = EXCLUDED.buy_amount_1,
                buy_amount_2 = EXCLUDED.buy_amount_2,
                buy_amount_3 = EXCLUDED.buy_amount_3,
                buy_amount_4 = EXCLUDED.buy_amount_4,
                buy_amount_5 = EXCLUDED.buy_amount_5,
                buy_amount_6 = EXCLUDED.buy_amount_6,
                buy_amount_7 = EXCLUDED.buy_amount_7,
                updated_at = NOW()
        """
        values = (
            user_id, chain, action_type,
            min_liquidity, max_market_cap, max_buy_tax, max_sell_tax,
            gas_price_1, gas_price_2, gas_price_3, slippage,
            buy_amount_1, buy_amount_2, buy_amount_3, buy_amount_4, buy_amount_5, buy_amount_6, buy_amount_7
        )
        await self.execute_query(query, values, fetch=False)

    async def delete_user_settings(self, user_id, chain=None, action_type=None):
        """Delete user settings."""
        if chain and action_type:
            query = """
                DELETE FROM user_settings
                WHERE user_id = $1 AND chain = $2 AND action_type = $3
            """
            await self.execute_query(query, (user_id, chain, action_type), fetch=False)
        elif chain:
            query = """
                DELETE FROM user_settings
                WHERE user_id = $1 AND chain = $2
            """
            await self.execute_query(query, (user_id, chain), fetch=False)
        else:
            query = """
                DELETE FROM user_settings
                WHERE user_id = $1
            """
            await self.execute_query(query, (user_id,), fetch=False)
    #endregion
