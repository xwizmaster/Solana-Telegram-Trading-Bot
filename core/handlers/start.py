"""
Start command and main menu handlers.
"""

import json
import logging
import traceback

from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.enums import ContentType
from aiogram.fsm.context import FSMContext

from db import db_handler
from config import DEFAULT_SETTINGS, CHAINS_WALLETS
from core.globals import get_bot, get_chainworks_client
from core.ui.messages import start_message, get_wallet_creation_message
from core.ui.keyboards import get_start_keyboard
from core.scanning.address import detect_address_type
from utils.helpers import create_wallet

logger = logging.getLogger(__name__)

router = Router(name="start")


@router.message(Command(commands=["start"]))
async def start(message: Message):
    """Handle /start command with optional deeplink parameters."""
    try:
        bot = get_bot()
        chainworks_client = get_chainworks_client()
        
        user_id = message.from_user.id
        username = message.from_user.username or "Unknown"
        firstname = message.from_user.first_name or "Unknown"

        # Insert or update user in database
        await db_handler.insert_user(username, user_id, firstname)
        
        # Only initialize settings if they don't already exist (to prevent overwriting custom settings)
        for chain, settings in DEFAULT_SETTINGS.items():
            # Check if buy settings already exist for this user/chain
            existing_buy_settings = await db_handler.get_user_settings(user_id, chain, 'buy')
            if not existing_buy_settings:
                # Initialize buy settings only if they don't exist
                buy_settings = settings.get('buy', {})
                await db_handler.upsert_user_settings(
                    user_id, chain, 'buy',
                    min_liquidity=buy_settings.get('min_liquidity', 0),
                    max_market_cap=buy_settings.get('max_market_cap', 0),
                    max_buy_tax=buy_settings.get('max_buy_tax', 100),
                    gas_price_1=buy_settings.get('gas_price_1', 3),
                    gas_price_2=buy_settings.get('gas_price_2', 5),
                    gas_price_3=buy_settings.get('gas_price_3', 7),
                    slippage=buy_settings.get('slippage', 100),
                    buy_amount_1=buy_settings.get('buy_amount_1', 0.01),
                    buy_amount_2=buy_settings.get('buy_amount_2', 0.025),
                    buy_amount_3=buy_settings.get('buy_amount_3', 0.05),
                    buy_amount_4=buy_settings.get('buy_amount_4', 0.1),
                    buy_amount_5=buy_settings.get('buy_amount_5', 0.25),
                    buy_amount_6=buy_settings.get('buy_amount_6', 0.5),
                    buy_amount_7=buy_settings.get('buy_amount_7', 1)
                )

            # Check if sell settings already exist for this user/chain
            existing_sell_settings = await db_handler.get_user_settings(user_id, chain, 'sell')
            if not existing_sell_settings:
                # Initialize sell settings only if they don't exist
                sell_settings = settings.get('sell', {})
                await db_handler.upsert_user_settings(
                    user_id, chain, 'sell',
                    min_liquidity=sell_settings.get('min_liquidity', 0),
                    max_market_cap=sell_settings.get('max_market_cap', 0),
                    max_sell_tax=sell_settings.get('max_sell_tax', 100),
                    gas_price_1=sell_settings.get('gas_price_1', 3),
                    gas_price_2=sell_settings.get('gas_price_2', 5),
                    gas_price_3=sell_settings.get('gas_price_3', 7),
                    slippage=sell_settings.get('slippage', 100),
                    buy_amount_1=sell_settings.get('buy_amount_1', 0.25),
                    buy_amount_2=sell_settings.get('buy_amount_2', 0.5),
                    buy_amount_3=sell_settings.get('buy_amount_3', 0.75),
                    buy_amount_4=sell_settings.get('buy_amount_4', 1)
                )
        
        # Check if user has a wallet already on each chain
        wallets = await db_handler.get_wallets_by_user(user_id)
        available_chains = [wallet['chain'] for wallet in wallets]
        
        for chain in CHAINS_WALLETS:
            if chain not in available_chains:
                address, private_key = await create_wallet(user_id, chain, CHAINS_WALLETS[chain], chainworks_client)
                await message.reply(get_wallet_creation_message(chain, address, private_key))

        # Handle deeplink arguments
        args = message.text.split(' ', 1)[1] if len(message.text.split(' ', 1)) > 1 else None
        if not args:
            keyboard = get_start_keyboard()
            await message.reply(start_message, reply_markup=keyboard, disable_web_page_preview=True)
            return
        
        # Check if it's a CA (contract address)
        parts = args.split('--')

        if len(parts) == 1:
            address = parts[0].strip()
            address_info = detect_address_type(address)
            if address_info:
                scan_function = address_info['function']
                message_id = message.message_id
                scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = await scan_function(address, user_id, message_id, chainworks_client)
                if scan_report:
                    # Check if scan was successful (has valid data)
                    scan_successful = (
                        price is not None and 
                        price > 0 and  # Exclude LP tokens and tokens with 0/None price
                        symbol is not None and 
                        name is not None and 
                        mcap is not None and  # Exclude tokens without market cap
                        mcap > 0 and
                        not scan_report.startswith("Was not able to scan") and
                        not scan_report.startswith("Support is coming soon")
                    )
                    
                    if scan_successful:
                        # Get user settings for the chain
                        user_settings = await db_handler.get_user_settings(user_id, chain, 'buy')
                        user_settings = dict(user_settings[0]) if user_settings else {}
                        gas_price = user_settings.get('gas_price_1')
                        slippage = user_settings.get('slippage')
                        
                        # Create keyboard and send message with keyboard
                        keyboard = await address_info['keyboard_function'](user_id, chain)
                        m = await bot.send_message(message.chat.id, scan_report, disable_web_page_preview=True, reply_markup=keyboard)
                        
                        # Insert scan into database
                        await db_handler.insert_scan(
                            user_id=user_id,
                            message_id=m.message_id,
                            chain=chain,
                            scan_type=address_info['name'],
                            ca=ca,
                            price=price,
                            pair=pair,
                            symbol=symbol,
                            name=name,
                            mcap=mcap,
                            liq=liq,
                            status=status,
                            gas_price=gas_price,
                            slippage=slippage,
                            decimals=decimals,
                            required_approvals=json.dumps(required_approvals) if required_approvals else None
                        )
                    else:
                        # Scan failed - send message without keyboard
                        await bot.send_message(message.chat.id, scan_report, disable_web_page_preview=True)
                    
                    return
    except:
        traceback.print_exc()


@router.message(F.content_type == ContentType.PINNED_MESSAGE)
async def wipe_my_pin_notice(msg: types.Message):
    """
    Automatically delete pinned message service notices from the bot itself.
    This prevents clutter when the bot pins its own messages.
    """
    try:
        bot = get_bot()
        # Get bot info to check if the pinned message originated from this bot
        me = await bot.get_me()
        
        # Only delete if the service notice originated from the bot
        if msg.from_user.id == me.id:
            await msg.delete()
    except Exception as e:
        # Silently handle any errors to avoid disrupting bot operation
        logger.debug(f"Error deleting pinned message notice: {e}")


@router.callback_query(F.data == "mainmenu")
async def cb_mainmenu(callback_query: CallbackQuery, state: FSMContext):
    """Return to main menu."""
    await state.clear()
    keyboard = get_start_keyboard()
    await callback_query.message.edit_text(start_message, reply_markup=keyboard, disable_web_page_preview=True)


@router.callback_query(F.data == "close")
async def cb_close(callback_query: CallbackQuery, state: FSMContext):
    """Close/delete the current message."""
    await state.clear()
    await callback_query.message.delete()


@router.callback_query(F.data == "#")
async def cb_noop(callback_query: CallbackQuery):
    """Handle no-op callback for label buttons (GAS, BUY, SELL headers, token counter)."""
    await callback_query.answer()
