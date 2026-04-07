"""
Scan handlers - contract address detection and token scanning.
"""

import json
import traceback

from aiogram import Router
from aiogram.types import Message, CallbackQuery

from db import db_handler
from config import CHAINS_WALLETS
from core.globals import get_chainworks_client
from core.scanning.address import ADDRESS_PATTERNS
from core.ui.messages import get_buy_token_text
from core.chain_utils import is_svm_chain

router = Router(name="scan")


@router.message()
async def web3_contract_scan(message: Message):
    """
    Scan contract addresses found in messages.
    This is a catch-all handler that processes EVM and SVM addresses.
    """
    chainworks_client = get_chainworks_client()

    try:
        # Skip messages from the bot itself to avoid processing bot-generated content
        if message.from_user.is_bot:
            return

        text = message.text or message.caption
        if not text:
            return
        if text.startswith("/") and not text.startswith("/start"):
            return
        # Check if user exists - try multiple chains
        check_user = None
        for check_chain in CHAINS_WALLETS.keys():
            check_user = await db_handler.get_wallets_by_user(user_id=message.from_user.id, chain=check_chain)
            if check_user:
                break
        if not check_user:
            await message.reply("Run /start first.")
            return

        user_id = message.from_user.id
        message_id = message.message_id

        # Process each address type
        for addr in ADDRESS_PATTERNS:
            matches = addr['pattern'].findall(text)
            for address in matches:
                scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = await addr['function'](address, user_id, message_id, chainworks_client)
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
                        keyboard = await addr['keyboard_function'](user_id, chain)
                        m = await message.reply(scan_report, reply_markup=keyboard, disable_web_page_preview=True)
                    else:
                        # Scan failed - send message without keyboard
                        m = await message.reply(scan_report, disable_web_page_preview=True)
                        return

                    # Insert scan into database
                    await db_handler.insert_scan(
                        user_id=user_id,
                        message_id=m.message_id,
                        chain=chain,
                        scan_type=addr['name'],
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
                    return
    except Exception as e:
        traceback.print_exc()


@router.callback_query(lambda c: c.data == "buy_token")
async def cb_buy_token(callback: CallbackQuery):
    """Show buy token help text."""
    text = get_buy_token_text()
    await callback.message.edit_text(text)


