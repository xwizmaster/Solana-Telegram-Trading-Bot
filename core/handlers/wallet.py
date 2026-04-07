"""
Wallet management handlers - create, rename, delete, toggle wallets.
"""

import logging
import traceback

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext

from db import db_handler
from config import CHAINS_WALLETS, MAX_WALLETS_PER_CHAIN
from core.globals import get_chainworks_client
from core.states import WalletStates
from core.chain_utils import is_svm_chain, fetch_wallet_balances, get_single_wallet_balance, toggle_wallet_status
from core.ui.messages import (
    wallets_chain_message,
    wallets_message_per_chain,
    wallet_message,
    get_wallet_creation_message
)
from core.ui.keyboards import (
    get_wallets_chains_keyboard,
    get_wallets_id_keyboard,
    wallet_management_keyboard,
    get_evm_scan_keyboard,
    get_svm_scan_keyboard
)
from utils.helpers import create_wallet

logger = logging.getLogger(__name__)

router = Router(name="wallet")


@router.callback_query(F.data == "wallets")
async def cb_wallets(callback_query: CallbackQuery):
    """Show wallet chains selection."""
    reply_text = wallets_chain_message()
    keyboard = get_wallets_chains_keyboard()
    await callback_query.message.edit_text(reply_text, reply_markup=keyboard, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("wallets_"))
async def cb_wallets_per_chain(callback_query: CallbackQuery):
    """Show wallets for a specific chain."""
    user_id = callback_query.from_user.id
    chain = callback_query.data.split("_")[1]
    wallets = await db_handler.get_wallets_by_user(user_id, chain)

    # Fetch wallet balances
    wallet_balances = await fetch_wallet_balances(wallets, chain)

    reply_text = wallets_message_per_chain(wallets, chain, wallet_balances)
    keyboard = get_wallets_id_keyboard(wallets)
    await callback_query.message.edit_text(reply_text, reply_markup=keyboard, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("generate_wallet_"))
async def cb_generate_wallet(callback_query: CallbackQuery):
    """Generate a new wallet for the specified chain."""
    chainworks_client = get_chainworks_client()
    user_id = callback_query.from_user.id
    chain = callback_query.data.split("_")[2]  # Now getting chain from the callback data
    wallets = await db_handler.get_wallets_by_user(user_id, chain)
    number_of_wallets = len(wallets)
    if number_of_wallets >= MAX_WALLETS_PER_CHAIN:
        await callback_query.answer("Max wallets reached.")
        return

    # Simply use the next sequential number based on total wallet count + 1
    # This maintains chronological order and avoids complex gap-filling logic
    next_wallet_number = number_of_wallets + 1

    # Generate the wallet with the first available name
    address, private_key = await create_wallet(
        user_id, chain, CHAINS_WALLETS[chain], chainworks_client,
        wallet_name=f"W{next_wallet_number}", is_active=False
    )

    # Show the wallet creation message
    await callback_query.message.reply(
        get_wallet_creation_message(chain, address, private_key),
        disable_web_page_preview=True
    )

    # Get updated wallet list and show it
    wallets = await db_handler.get_wallets_by_user(user_id, chain)
    keyboard = get_wallets_id_keyboard(wallets)

    # Fetch wallet balances
    wallet_balances = await fetch_wallet_balances(wallets, chain)

    edited_text = wallets_message_per_chain(wallets, chain, wallet_balances)
    await callback_query.message.edit_text(
        edited_text,
        reply_markup=keyboard,
        disable_web_page_preview=True
    )


@router.callback_query(F.data.startswith("wallet_"))
async def cb_wallet(callback_query: CallbackQuery):
    """Show details of a specific wallet."""
    wallet_id = int(callback_query.data.split("_")[1])
    wallet_list = await db_handler.get_wallet_by_id(wallet_id)
    if not wallet_list:
        await callback_query.answer("Wallet not found.", show_alert=True)
        return

    wallet = wallet_list[0]  # Get the first (and should be only) wallet from the list
    chain = wallet['chain']

    # Fetch wallet balance
    balance = await get_single_wallet_balance(wallet['address'], chain)

    keyboard = wallet_management_keyboard(wallet_id, chain)
    await callback_query.message.edit_text(
        wallet_message(wallet, balance),
        reply_markup=keyboard,
        disable_web_page_preview=True
    )


@router.callback_query(F.data.startswith("delete_"))
async def cb_delete_wallet(callback_query: CallbackQuery):
    """Delete a wallet."""
    user_id = callback_query.from_user.id
    wallet_id = int(callback_query.data.split("_")[1])
    chain_of_wallet = await db_handler.get_wallet_by_id(wallet_id)
    chain_of_wallet = chain_of_wallet[0]['chain']
    wallets_by_user = await db_handler.get_wallets_by_user(user_id, chain_of_wallet)
    number_of_wallets = len(wallets_by_user)
    if number_of_wallets <= 1:
        await callback_query.answer("Need more than one wallet to delete.", show_alert=True)
        return

    await db_handler.delete_wallet(wallet_id)
    await callback_query.answer("Wallet deleted.")
    # Return to wallets list
    wallets = await db_handler.get_wallets_by_user(callback_query.from_user.id, chain_of_wallet)
    keyboard = get_wallets_id_keyboard(wallets)
    await callback_query.message.edit_text("Wallets:", reply_markup=keyboard)


@router.callback_query(F.data.startswith("rename_"))
async def cb_rename_wallet(callback_query: CallbackQuery, state: FSMContext):
    """Start wallet rename process."""
    wallet_id = int(callback_query.data.split("_")[1])
    # Get wallet info to store chain
    wallet_list = await db_handler.get_wallet_by_id(wallet_id)
    if not wallet_list:
        await callback_query.answer("Wallet not found.", show_alert=True)
        return

    wallet = wallet_list[0]
    await state.set_state(WalletStates.waiting_for_wallet_name)
    await state.update_data(wallet_id=wallet_id)
    await state.update_data(callback_message=callback_query.message)
    await state.update_data(chain=wallet['chain'])

    await callback_query.message.edit_text(
        "Send the new wallet name (max 10 chars):",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="Cancel", callback_data=f"wallets_{wallet['chain']}")]]
        )
    )


@router.message(WalletStates.waiting_for_wallet_name)
async def process_wallet_rename(message: Message, state: FSMContext):
    """Process wallet rename input."""
    try:
        data = await state.get_data()
        wallet_id = int(data.get("wallet_id"))
        new_name = message.text.strip()[:10]  # Limit to 10 characters
        callback_message = data.get("callback_message")
        chain = data.get("chain")

        # Validate input
        if not new_name:
            await state.clear()
            await callback_message.edit_text(
                "Name cannot be empty.",
                reply_markup=get_wallets_id_keyboard(await db_handler.get_wallets_by_user(message.from_user.id, chain))
            )
            await message.delete()
            return

        await db_handler.update_wallet(wallet_id, wallet_name=new_name)
        await state.clear()

        # Show updated wallet details
        wallet_list = await db_handler.get_wallet_by_id(wallet_id)
        if not wallet_list:
            await callback_message.edit_text(
                "Wallet not found.",
                reply_markup=get_wallets_chains_keyboard()
            )
            await message.delete()
            return

        wallet = wallet_list[0]  # Get the first (and should be only) wallet from the list
        wallet_chain = wallet['chain']

        # Fetch wallet balance
        balance = await get_single_wallet_balance(wallet['address'], wallet_chain)

        keyboard = wallet_management_keyboard(wallet_id, chain)
        await callback_message.edit_text(
            wallet_message(wallet, balance),
            reply_markup=keyboard,
            disable_web_page_preview=True
        )

        # Delete user's input message
        await message.delete()

    except Exception as e:
        logging.error(f"Error in process_wallet_rename: {e}")
        traceback.print_exc()
        await state.clear()  # Always clear state on error
        try:
            await message.reply("Rename error. Retry.")
        except:
            pass  # In case message sending fails


@router.callback_query(F.data.startswith("toggle_wallet_"))
async def toggle_wallet_callback(callback_query: CallbackQuery):
    """Toggle wallet active status (for scan keyboard)."""
    user_id = callback_query.from_user.id
    wallet_id = int(callback_query.data.split("_")[2])
    # Toggle wallet status
    await toggle_wallet_status(wallet_id)
    # Regenerate the keyboard
    wallet_list = await db_handler.get_wallet_by_id(wallet_id)
    if not wallet_list:
        await callback_query.answer("Wallet not found.", show_alert=True)
        return

    wallet = wallet_list[0]  # Get the first (and should be only) wallet from the list
    chain = wallet['chain']

    # Get stored gas selection from scan data to preserve it
    gas_selected = 1
    scan_data = await db_handler.get_scans(user_id=user_id, message_id=callback_query.message.message_id)
    if scan_data:
        stored_gas_price = scan_data[0].get('gas_price')
        if stored_gas_price:
            # Determine gas level from stored price
            settings = await db_handler.get_user_settings(user_id, chain, action_type='buy')
            if settings and len(settings) > 0:
                gas_price_1 = settings[0].get('gas_price_1')
                gas_price_2 = settings[0].get('gas_price_2')
                gas_price_3 = settings[0].get('gas_price_3')
                if gas_price_1 and gas_price_2 and gas_price_3:
                    gas_prices = [float(gas_price_1), float(gas_price_2), float(gas_price_3)]
                    for i, price in enumerate(gas_prices):
                        if abs(price - float(stored_gas_price)) < 0.0001:
                            gas_selected = i + 1
                            break

    # Use appropriate keyboard based on chain type (SVM vs EVM)
    if is_svm_chain(chain):
        keyboard = await get_svm_scan_keyboard(user_id=user_id, chain=chain, gas_selected=gas_selected)
    else:
        keyboard = await get_evm_scan_keyboard(user_id=user_id, chain=chain, gas_selected=gas_selected)

    # Update the message with the new keyboard
    await callback_query.message.edit_reply_markup(reply_markup=keyboard)
