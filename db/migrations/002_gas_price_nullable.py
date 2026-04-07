async def up(connection):
    """Make gas_price nullable for SVM chains (Solana doesn't use gas)."""
    try:
        await connection.execute("""
            ALTER TABLE user_scans 
            ALTER COLUMN gas_price DROP NOT NULL,
            ALTER COLUMN gas_price SET DEFAULT 0
        """)
    except Exception:
        pass  # Column already modified or table doesn't exist yet
