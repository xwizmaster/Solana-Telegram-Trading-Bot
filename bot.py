"""
Telegram Trading Bot - Main Entry Point

Initializes the bot and includes modular handlers.
Feature logic lives in:
- core/trading/ - Buy/sell execution for EVM and SVM chains
- core/handlers/ - Callback handlers for each feature
"""

import sys
import os

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import asyncio
import logging
import traceback

from aiogram import Bot, Dispatcher, types as aio_types
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from dotenv import load_dotenv
load_dotenv()

from db import db_handler
from core.globals import set_engine, set_bot
from core.handlers import setup_routers
from api_interfaces.chainworks import ChainworksEngine

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


async def main(primary_token: str) -> None:
    """Initialize shared resources and start the bot."""

    # ---- Shared resources ----
    api_url = os.getenv('CHAINWORKS_API_URL', '')
    auth_token = os.getenv('CHAINWORKS_API_AUTH_TOKEN', '')
    if not api_url or not auth_token:
        logging.error("CHAINWORKS_API_URL or CHAINWORKS_API_AUTH_TOKEN not set!")
        sys.exit(1)

    engine = ChainworksEngine(api_url=api_url, auth_token=auth_token)
    set_engine(engine)

    # ---- Dispatcher ----
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)
    main_router = setup_routers()
    dp.include_router(main_router)

    # ---- DB ----
    await db_handler.initialize()

    # ---- Bot ----
    bot = Bot(
        token=primary_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    set_bot(bot)

    try:
        me = await bot.get_me()
        logging.info(f"Bot started: @{me.username}")
    except Exception as e:
        logging.warning(f"Could not fetch bot info: {e}")

    try:
        await bot.set_my_commands([
            aio_types.BotCommand(command="/start", description="Start the bot"),
        ])
    except Exception as e:
        logging.warning(f"Could not set commands: {e}")

    # ---- Chainworks API ----
    try:
        await engine.connect()
        logging.info("Chainworks API connected successfully")

    except Exception as e:
        logging.error(f"Failed to connect to Chainworks API: {e}")
        logging.error("Bot will start anyway. API will retry connection in background.")

    # ---- Run ----
    logging.info("Starting bot in POLLING mode")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await db_handler.close()
        await engine.disconnect()


if __name__ == "__main__":
    _token = os.getenv('BOT_TOKEN')
    if not _token:
        logging.error("BOT_TOKEN not set!")
        sys.exit(1)
    try:
        asyncio.run(main(_token))
    except (KeyboardInterrupt, SystemExit):
        logging.info("Bot stopped!")
    except Exception as e:
        logging.error(f"Bot crashed with error: {str(e)}")
        logging.error(traceback.format_exc())
        raise
