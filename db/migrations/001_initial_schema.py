async def up(connection):
    """Create all initial tables and indexes."""

    await connection.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(255),
            userid BIGINT NOT NULL UNIQUE,
            firstname VARCHAR(255),
            timestamp TIMESTAMP DEFAULT NOW()
        );
    """)

    await connection.execute("""
        CREATE TABLE IF NOT EXISTS user_wallets (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            chain VARCHAR(50) NOT NULL,
            address VARCHAR(255) NOT NULL,
            private_key TEXT NOT NULL,
            wallet_id TEXT NOT NULL,
            shard TEXT NOT NULL,
            wallet_name VARCHAR(10),
            created_at TIMESTAMP DEFAULT NOW(),
            is_active BOOLEAN DEFAULT TRUE,
            UNIQUE (user_id, chain, address)
        );
    """)

    await connection.execute("""
        CREATE TABLE IF NOT EXISTS user_settings (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            chain TEXT NOT NULL,
            action_type TEXT NOT NULL,  -- 'buy', 'sell', etc.
            min_liquidity DECIMAL DEFAULT 0,
            max_market_cap DECIMAL DEFAULT 0,
            max_buy_tax DECIMAL DEFAULT 100,  -- percentage
            max_sell_tax DECIMAL DEFAULT 100, -- percentage
            gas_price_1 DECIMAL DEFAULT 3,
            gas_price_2 DECIMAL DEFAULT 5,
            gas_price_3 DECIMAL DEFAULT 10,
            slippage DECIMAL DEFAULT 100,     -- percentage
            buy_amount_1 DECIMAL DEFAULT 0.01,
            buy_amount_2 DECIMAL DEFAULT 0.025,
            buy_amount_3 DECIMAL DEFAULT 0.05,
            buy_amount_4 DECIMAL DEFAULT 0.1,
            buy_amount_5 DECIMAL DEFAULT 0.25,
            buy_amount_6 DECIMAL DEFAULT 0.5,
            buy_amount_7 DECIMAL DEFAULT 1,
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW(),
            UNIQUE (user_id, chain, action_type)
        );
    """)

    await connection.execute("""
        CREATE TABLE IF NOT EXISTS user_transactions (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            chain TEXT NOT NULL,
            type TEXT NOT NULL,              -- e.g. 'buy', 'sell', 'transfer'
            token TEXT NOT NULL,            -- token address or symbol
            native_amount DECIMAL DEFAULT 0, -- quantity in chain's native token
            dollar_amount DECIMAL DEFAULT 0, -- quantity in USD
            token_amount DECIMAL DEFAULT 0,  -- quantity of tokens bought/sold
            transaction_hash TEXT,
            timestamp TIMESTAMP DEFAULT NOW(),
            UNIQUE (chain, transaction_hash)
        );
    """)

    await connection.execute("""
        CREATE TABLE IF NOT EXISTS user_scans (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            message_id BIGINT NOT NULL,
            chain TEXT NOT NULL,
            type TEXT NOT NULL,      -- e.g. 'buy', 'sell', 'transfer'
            ca TEXT NOT NULL,       -- token address or symbol
            price DECIMAL NOT NULL, -- price of the token
            pair TEXT DEFAULT NULL, -- pair address
            symbol TEXT NOT NULL,
            name TEXT NOT NULL,
            mcap DECIMAL DEFAULT 0,
            liq DECIMAL DEFAULT 0,
            status TEXT NOT NULL,
            gas_price DECIMAL DEFAULT 0,
            slippage DECIMAL NOT NULL,
            decimals INT NOT NULL,
            extra_data JSON DEFAULT NULL,
            required_approvals JSON DEFAULT NULL, -- array of {spender, token} objects
            timestamp TIMESTAMP DEFAULT NOW()
        );
    """)

    await connection.execute("""
        CREATE TABLE IF NOT EXISTS user_approvals (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            wallet_id TEXT NOT NULL,
            wallet_address TEXT NOT NULL,
            chain TEXT NOT NULL,
            token_address TEXT NOT NULL,
            spender_address TEXT NOT NULL,
            transaction_hash TEXT,
            status VARCHAR(20) DEFAULT 'pending',  -- 'pending', 'approved', 'revoked'
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW(),
            UNIQUE (wallet_address, chain, token_address, spender_address)
        );
    """)


    # Indexes
    indexes = [
        # Wallets
        "CREATE INDEX IF NOT EXISTS idx_user_wallets_user_id ON user_wallets(user_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_wallets_chain ON user_wallets(chain);",
        "CREATE INDEX IF NOT EXISTS idx_user_wallets_wallet_id ON user_wallets(wallet_id);",

        # Settings
        "CREATE INDEX IF NOT EXISTS idx_user_settings_user_id ON user_settings(user_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_settings_chain ON user_settings(chain);",

        # Transactions
        "CREATE INDEX IF NOT EXISTS idx_user_transactions_user_id ON user_transactions(user_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_transactions_chain ON user_transactions(chain);",

        #scans
        "CREATE INDEX IF NOT EXISTS idx_user_scans_user_id ON user_scans(user_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_scans_chain ON user_scans(chain);",
        "CREATE INDEX IF NOT EXISTS idx_user_scans_message_id ON user_scans(message_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_scans_token ON user_scans(ca);",

        # Approvals
        "CREATE INDEX IF NOT EXISTS idx_user_approvals_user_id ON user_approvals(user_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_approvals_wallet_id ON user_approvals(wallet_id);",
        "CREATE INDEX IF NOT EXISTS idx_user_approvals_chain ON user_approvals(chain);",
        "CREATE INDEX IF NOT EXISTS idx_user_approvals_token_address ON user_approvals(token_address);",
        "CREATE INDEX IF NOT EXISTS idx_user_approvals_status ON user_approvals(status);",

    ]

    for index_query in indexes:
        await connection.execute(index_query)
