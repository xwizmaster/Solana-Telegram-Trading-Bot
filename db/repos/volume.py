class VolumeRepoMixin:

# region: Volume Statistics Methods
    async def get_volume_stats_by_chain(self, time_period=None):
        """
        Get volume statistics grouped by chain for different time periods.
        
        Args:
            time_period: 'day', 'week', 'month', or None for all time
            
        Returns:
            List of records with chain, total_usd_volume, total_native_volume, transaction_count
        """
        base_query = """
            SELECT 
                chain,
                COALESCE(SUM(dollar_amount), 0) as total_usd_volume,
                COALESCE(SUM(native_amount), 0) as total_native_volume,
                COUNT(*) as transaction_count
            FROM user_transactions 
            WHERE type IN ('buy', 'sell')
        """
        
        params = []
        
        if time_period == 'day':
            base_query += " AND timestamp >= NOW() - INTERVAL '1 day'"
        elif time_period == 'week':
            base_query += " AND timestamp >= NOW() - INTERVAL '1 week'"
        elif time_period == 'month':
            base_query += " AND timestamp >= NOW() - INTERVAL '1 month'"
        # For all time, no additional WHERE clause needed
        
        base_query += """
            GROUP BY chain 
            ORDER BY total_usd_volume DESC
        """
        
        return await self.execute_query(base_query, params, fetch=True)
    
    async def get_total_volume_stats(self, time_period=None):
        """
        Get total volume statistics across all chains for different time periods.
        
        Args:
            time_period: 'day', 'week', 'month', or None for all time
            
        Returns:
            Single record with total_usd_volume, total_native_volume, transaction_count, unique_users
        """
        base_query = """
            SELECT 
                COALESCE(SUM(dollar_amount), 0) as total_usd_volume,
                COALESCE(SUM(native_amount), 0) as total_native_volume,
                COUNT(*) as transaction_count,
                COUNT(DISTINCT user_id) as unique_users
            FROM user_transactions 
            WHERE type IN ('buy', 'sell')
        """
        
        params = []
        
        if time_period == 'day':
            base_query += " AND timestamp >= NOW() - INTERVAL '1 day'"
        elif time_period == 'week':
            base_query += " AND timestamp >= NOW() - INTERVAL '1 week'"
        elif time_period == 'month':
            base_query += " AND timestamp >= NOW() - INTERVAL '1 month'"
        
        result = await self.execute_query(base_query, params, fetch=True)
        return result[0] if result else None

# endregion: Volume Statistics Methods
