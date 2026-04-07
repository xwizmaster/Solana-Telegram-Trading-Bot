class ScanRepoMixin:
    # ---------------------------
    # SCANS
    # ---------------------------
# region: Scan Table Methods

    async def insert_scan(self, user_id, message_id, chain, scan_type, ca, price, pair, symbol, name, mcap, liq, status, gas_price, slippage, decimals, extra_data=None, required_approvals=None):
        query = '''
        INSERT INTO user_scans (user_id, message_id, chain, type, ca, price, pair, symbol, name, mcap, liq, status, gas_price, slippage, decimals, extra_data, required_approvals)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)
        RETURNING id
        '''
        values = (
            user_id,
            message_id,
            chain,
            scan_type,
            ca,
            price,
            pair,
            symbol,
            name,
            mcap,
            liq,
            status,
            gas_price,
            slippage,
            decimals,
            extra_data,
            required_approvals
        )
        return await self.execute_query(query, values)

    async def update_scan(self, scan_id: int, user_id, message_id, chain, scan_type, ca, price, pair, symbol, name, mcap, liq, status, gas_price, slippage, decimals, extra_data, required_approvals=None):
        query = '''
        UPDATE user_scans
        SET user_id = $1,
            message_id = $2,
            chain = $3,
            type = $4,
            ca = $5,
            price = $6,
            pair = $7,
            symbol = $8,
            name = $9,
            mcap = $10,
            liq = $11,
            status = $12,
            gas_price = $13,
            slippage = $14,
            decimals = $15,
            extra_data = $16,
            required_approvals = $17,
            timestamp = NOW()
        WHERE id = $18
        RETURNING id
        '''
        values = (
            user_id,
            message_id,
            chain,
            scan_type,
            ca,
            price,
            pair,
            symbol,
            name,
            mcap,
            liq,
            status,
            gas_price,
            slippage,
            decimals,
            extra_data,
            required_approvals,
            scan_id
        )
        return await self.execute_query(query, values)

    async def delete_scan(self, scan_id: int):
        query = "DELETE FROM user_scans WHERE id = $1"
        return await self.execute_query(query, (scan_id,), fetch=False)

    async def get_scans(self, user_id: int, message_id: int = None):
        query = '''
        SELECT * FROM user_scans
        WHERE user_id = $1 AND message_id = $2
        '''
        return await self.execute_query(query, (user_id, message_id), fetch=True)

# endregion: Scan Table Methods
