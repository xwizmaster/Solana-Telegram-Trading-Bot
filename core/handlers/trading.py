"""
Trading handlers - buy/sell from scan results, slippage, gas selection.
"""

import json
import logging
import traceback
from datetime import datetime

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext

from db import db_handler
from config import CHAIN_NATIVE_SYMBOL
from core.globals import get_chainworks_client
from core.states import SlippageStates, BuyAmountStates, SellPercentageStates
from core.chain_utils import is_svm_chain
from core.scanning.scans import get_evm_scan, get_svm_scan
from core.ui.keyboards import get_evm_scan_keyboard, get_svm_scan_keyboard
from core.settings import update_user_setting
from core.trading.evm_buy import execute_buy_and_approve
from core.trading.svm_buy import execute_svm_buy
from core.trading.evm_sell import execute_sell_and_record
from core.trading.svm_sell import execute_svm_sell
router = Router(name="trading")


async def get_gas_level_from_price(user_id, chain, stored_gas_price):
    """Determine which gas level (1, 2, or 3) matches the stored gas price."""
    if not stored_gas_price:
        return 1

    settings = await db_handler.get_user_settings(user_id, chain, action_type='buy')
    if not settings or len(settings) == 0:
        return 1  # No settings, default to first gas level
    
    user_setting = settings[0]
    gas_price_1 = user_setting.get('gas_price_1')
    gas_price_2 = user_setting.get('gas_price_2')
    gas_price_3 = user_setting.get('gas_price_3')
    
    if not gas_price_1 or not gas_price_2 or not gas_price_3:
        return 1  # Missing gas prices, default to first
    
    gas_prices = [float(gas_price_1), float(gas_price_2), float(gas_price_3)]
    stored_price = float(stored_gas_price)
    
    for i, price in enumerate(gas_prices):
        if abs(price - stored_price) < 0.0001:
            return i + 1
    return 1  # No match found, default to first gas level


@router.callback_query(lambda c: c.data == "refresh")
async def refresh_manual_scan(callback: CallbackQuery):
    """Refresh the manual scan."""
    chainworks_client = get_chainworks_client()

    message_id = callback.message.message_id
    user_id = callback.from_user.id
    scan_data = await db_handler.get_scans(user_id=user_id, message_id=message_id)
    if not scan_data:
        await callback.answer("No scan data found.", show_alert=True)
        return
    scan_data = dict(scan_data[0])
    chain = scan_data['chain']
    token_address = scan_data['ca']
    
    # Use appropriate scan and keyboard based on chain type
    if is_svm_chain(chain):
        scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = await get_svm_scan(token_address, user_id, message_id, chainworks_client)
    else:
        scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = await get_evm_scan(token_address, user_id, message_id, chainworks_client)
    
    await db_handler.update_scan(
        scan_id=scan_data['id'],
        user_id=user_id,
        message_id=message_id,
        chain=chain,
        scan_type=scan_data['type'],
        ca=ca,
        price=price,
        pair=pair,
        symbol=symbol,
        name=name,
        mcap=mcap,
        liq=liq,
        status=status,
        gas_price=scan_data['gas_price'],
        slippage=scan_data['slippage'],
        decimals=decimals,
        extra_data=scan_data['extra_data'],
        required_approvals=json.dumps(required_approvals) if required_approvals else None
    )
    current_time = datetime.utcnow().strftime("%H:%M:%S UTC")
    scan_report += f"\n<i>Last updated: {current_time}</i>"

    # Determine selected gas level from stored gas_price
    gas_selected = await get_gas_level_from_price(user_id, chain, scan_data.get('gas_price'))

    if is_svm_chain(chain):
        keyboard = await get_svm_scan_keyboard(user_id, chain, gas_selected=gas_selected)
    else:
        keyboard = await get_evm_scan_keyboard(user_id, chain, gas_selected=gas_selected)
    await callback.message.edit_text(scan_report, reply_markup=keyboard, disable_web_page_preview=True)


@router.callback_query(F.data == "slippage")
async def set_slippage(callback: CallbackQuery, state: FSMContext):
    """Handle slippage adjustment from scan."""
    await state.set_state(SlippageStates.waiting_for_slippage)
    scan_data = await db_handler.get_scans(user_id=callback.from_user.id, message_id=callback.message.message_id)
    scan_data = dict(scan_data[0])
    message = await callback.message.reply("Enter slippage (e.g. 10):")
    await state.update_data(callback_message=callback.message, text_message=message, scan_data=scan_data)


@router.message(SlippageStates.waiting_for_slippage)
async def process_slippage(message: Message, state: FSMContext):
    """Process slippage input."""
    chainworks_client = get_chainworks_client()

    try:
        slippage = float(message.text)
        if slippage <= 0 or slippage > 100:
            await state.clear()
            await message.reply("Slippage must be 0.1-100%.")
            return

        data = await state.get_data()
        await state.clear()
        scan_data = data['scan_data']
        callback_message = data['callback_message']
        text_message = data['text_message']
        await text_message.delete()
        await message.delete()

        await update_user_setting(message.from_user.id, scan_data['chain'], "buy", "slippage", slippage)
        await update_user_setting(message.from_user.id, scan_data['chain'], "sell", "slippage", slippage)

        await db_handler.update_scan(
            scan_id=scan_data['id'],
            user_id=scan_data['user_id'],
            message_id=scan_data['message_id'],
            chain=scan_data['chain'],
            scan_type=scan_data['type'],
            ca=scan_data['ca'],
            price=scan_data['price'],
            pair=scan_data['pair'],
            symbol=scan_data['symbol'],
            name=scan_data['name'],
            mcap=scan_data['mcap'],
            liq=scan_data['liq'],
            status=scan_data['status'],
            gas_price=scan_data['gas_price'],
            slippage=slippage,
            decimals=scan_data['decimals'],
            extra_data=scan_data['extra_data'],
            required_approvals=scan_data.get('required_approvals')
        )
        
        # Refresh keyboard and scan - preserve gas selection
        gas_selected = await get_gas_level_from_price(message.from_user.id, scan_data['chain'], scan_data.get('gas_price'))

        if is_svm_chain(scan_data['chain']):
            keyboard = await get_svm_scan_keyboard(message.from_user.id, scan_data['chain'], gas_selected=gas_selected)
            scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = await get_svm_scan(scan_data['ca'], message.from_user.id, scan_data['message_id'], chainworks_client)
        else:
            keyboard = await get_evm_scan_keyboard(message.from_user.id, scan_data['chain'], gas_selected=gas_selected)
            scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = await get_evm_scan(scan_data['ca'], message.from_user.id, scan_data['message_id'], chainworks_client)
        await callback_message.edit_text(scan_report, reply_markup=keyboard, disable_web_page_preview=True)
        
    except ValueError:
        await state.clear()
        await message.reply("Invalid number.")


@router.callback_query(lambda c: c.data.startswith('gas_'))
async def handle_gas_selection(callback: CallbackQuery):
    """Handle gas price selection from scan."""
    try:
        gas_selected = int(callback.data.split('_')[1])
        message_id = callback.message.message_id
        user_id = callback.from_user.id

        scan_data = await db_handler.get_scans(user_id=user_id, message_id=message_id)
        scan_data = dict(scan_data[0])
        chain = scan_data['chain']
        
        settings = await db_handler.get_user_settings(user_id, chain, action_type='buy')
        if settings and len(settings) > 0:
            user_setting = settings[0]
            gas_prices = [
                float(user_setting.get('gas_price_1', '10')),
                float(user_setting.get('gas_price_2', '20')),
                float(user_setting.get('gas_price_3', '30'))
            ]
        else:
            gas_prices = [10, 20, 30]
        
        selected_gas_price = gas_prices[gas_selected - 1]
        
        current_gas_price = float(scan_data.get('gas_price', 0))
        if abs(current_gas_price - selected_gas_price) < 0.0001:
            await callback.answer(f"Gas {selected_gas_price:.1f} GWEI active.")
            return
        
        await db_handler.update_scan(
            scan_id=scan_data['id'],
            user_id=user_id,
            message_id=message_id,
            chain=chain,
            scan_type=scan_data['type'],
            ca=scan_data['ca'],
            price=scan_data['price'],
            pair=scan_data['pair'],
            symbol=scan_data['symbol'],
            name=scan_data['name'],
            mcap=scan_data['mcap'],
            liq=scan_data['liq'],
            status=scan_data['status'],
            gas_price=selected_gas_price,
            slippage=scan_data['slippage'],
            decimals=scan_data['decimals'],
            extra_data=scan_data['extra_data'],
            required_approvals=scan_data.get('required_approvals')
        )
        
        if is_svm_chain(chain):
            keyboard = await get_svm_scan_keyboard(user_id, chain, gas_selected=gas_selected)
        else:
            keyboard = await get_evm_scan_keyboard(user_id, chain, gas_selected=gas_selected)
        await callback.message.edit_reply_markup(reply_markup=keyboard)
        await callback.answer(f"Gas: {selected_gas_price:.1f} GWEI")
        
    except Exception as e:
        logging.error(f"Error in gas selection handler: {str(e)}")
        await callback.answer("Gas selection error.", show_alert=True)


@router.callback_query(lambda c: c.data.startswith('buy_amount_'))
async def handle_buy_amount(callback: CallbackQuery, state: FSMContext):
    """Handle buy callbacks for predefined amounts."""
    try:
        user_id = callback.from_user.id
        scan_data_list = await db_handler.get_scans(user_id=user_id, message_id=callback.message.message_id)
        if not scan_data_list:
            await callback.answer("Scan expired.", show_alert=True)
            return
        scan_data = dict(scan_data_list[0])

        if callback.data == 'buy_amount_x':
            await state.set_state(BuyAmountStates.waiting_for_amount)
            message = await callback.message.reply(f"Enter {CHAIN_NATIVE_SYMBOL[scan_data['chain']]} amount to buy:")
            await state.update_data(callback_message=callback.message, text_message=message, scan_data=scan_data)
            await callback.answer()
            return

        amount = float(callback.data.split('_')[2])
        await callback.answer(f"Buying {amount} {CHAIN_NATIVE_SYMBOL[scan_data['chain']]}...")
        
        if is_svm_chain(scan_data['chain']):
            buy_success = await execute_svm_buy(
                context_message=callback.message,
                user_id=user_id,
                scan_data=scan_data,
                amount=amount
            )
        else:
            buy_success = await execute_buy_and_approve(
                context_message=callback.message,
                user_id=user_id,
                scan_data=scan_data,
                amount=amount
            )
        
    except Exception as e:
        logging.error(f"Error in buy amount handler: {str(e)}")
        traceback.print_exc()
        await callback.message.reply("Buy error.")
        await callback.answer("Error.", show_alert=True)


@router.message(BuyAmountStates.waiting_for_amount)
async def process_custom_buy_amount(message: Message, state: FSMContext):
    """Handle custom user-inputted buy amounts."""
    try:
        data = await state.get_data()
        await state.clear()
        scan_data = data['scan_data']
        callback_message = data['callback_message']
        text_message = data['text_message']

        await text_message.delete()
        await message.delete()

        try:
            amount = float(message.text)
            if amount <= 0:
                await callback_message.reply("Amount must be > 0.")
                return
            if amount > 1000:
                await callback_message.reply("Max 1000 per trade.")
                return
        except ValueError:
            await callback_message.reply("Invalid number.")
            return

        if is_svm_chain(scan_data['chain']):
            buy_success = await execute_svm_buy(
                context_message=callback_message,
                user_id=message.from_user.id,
                scan_data=scan_data,
                amount=amount
            )
        else:
            buy_success = await execute_buy_and_approve(
                context_message=callback_message,
                user_id=message.from_user.id,
                scan_data=scan_data,
                amount=amount
            )
        
    except Exception as e:
        logging.error(f"Error processing custom buy amount: {str(e)}")
        traceback.print_exc()


@router.callback_query(lambda c: c.data.startswith('sell_percentage_'))
async def handle_sell_percentage(callback: CallbackQuery, state: FSMContext):
    """Handle scan sell percentage."""
    try:
        scan_data_list = await db_handler.get_scans(
            user_id=callback.from_user.id,
            message_id=callback.message.message_id
        )
        if not scan_data_list:
            await callback.answer("No scan data.", show_alert=True)
            return
        scan_data = dict(scan_data_list[0])
        
        user_id = callback.from_user.id

        if callback.data == 'sell_percentage_X%':
            await state.set_state(SellPercentageStates.waiting_for_percentage)
            message = await callback.message.reply("Enter percentage (1-100):")
            await state.update_data(callback_message=callback.message, text_message=message, scan_data=scan_data)
            await callback.answer()
            return

        try:
            percentage_str = callback.data.split('_')[2].replace('%', '')
            percentage = float(percentage_str)
        except (IndexError, ValueError):
            await callback.answer("Invalid format.", show_alert=True)
            return

        await callback.answer(f"Selling {percentage}%...")
        
        if is_svm_chain(scan_data['chain']):
            await execute_svm_sell(
                context_message=callback.message,
                user_id=user_id,
                scan_data=scan_data,
                percentage=percentage
            )
        else:
            await execute_sell_and_record(
                context_message=callback.message,
                user_id=user_id,
                scan_data=scan_data,
                percentage=percentage
            )
        
    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in sell percentage handler: {str(e)}")
        await callback.message.reply("Sell error.")
        await callback.answer()


@router.message(SellPercentageStates.waiting_for_percentage)
async def process_custom_sell_percentage(message: Message, state: FSMContext):
    """Handle custom sell percentage input."""
    try:
        data = await state.get_data()
        await state.clear()
        scan_data = data['scan_data']
        callback_message = data['callback_message']
        text_message = data['text_message']
        chain = scan_data['chain']

        await text_message.delete()
        
        try:
            text_input = message.text.strip()
            if text_input.endswith('%'):
                text_input = text_input[:-1].strip()
            
            percentage = float(text_input)
            if percentage <= 0 or percentage > 100:
                await message.reply("Enter 1-100.")
                await message.delete()
                return
        except ValueError:
            await message.reply("Invalid percentage.")
            await message.delete()
            return
            
        gas_price = scan_data.get('gas_price')
        if not gas_price:
            await callback_message.reply("Gas not set.")
            return

        try:
            slippage = float(scan_data.get('slippage'))
        except (TypeError, ValueError):
            await callback_message.reply("Slippage not set.")
            return

        scan_data.update({
            'gas_price': gas_price,
            'slippage': slippage
        })
        
        user_id = message.from_user.id

        if is_svm_chain(chain):
            await execute_svm_sell(
                context_message=callback_message,
                user_id=user_id,
                scan_data=scan_data,
                percentage=percentage
            )
        else:
            await execute_sell_and_record(
                context_message=callback_message,
                user_id=user_id,
                scan_data=scan_data,
                percentage=percentage
            )
        
    except Exception as e:
        logging.error(f"Error processing custom sell percentage: {str(e)}")
        await message.reply("Sell error.")
