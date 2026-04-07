import os
from dotenv import load_dotenv

load_dotenv()

from db.handler import DatabaseHandler

# region: Global DB initialization

db_config_env = {
    'user': os.getenv('DB_USER'),
    'password': os.getenv('DB_PASSWORD'),
    'database': os.getenv('DB_NAME'),
    'host': os.getenv('DB_HOST'),
    'port': os.getenv('DB_PORT'),
}

db_handler = DatabaseHandler(db_config_env)

async def initialize_db():
    """
    Call this once in your main entry file (e.g., before starting dp.start_polling)
    to initialize the DB connection and create tables.
    """
    await db_handler.initialize()
