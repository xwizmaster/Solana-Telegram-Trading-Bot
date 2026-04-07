"""
Transfer handlers - native and token transfers between wallets.
"""

import logging
import traceback
import base58

from web3 import Web3
from aiogram import Router
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext

from db import db_handler
from config import CHAIN_NATIVE_DECIMALS, CHAIN_NATIVE_SYMBOL, PUBLIC_PRIVATE_MAP
from core.globals import get_bot, get_chainworks_client
from core.states import SettingsStates
from core.chain_utils import is_svm_chain, fetch_wallet_balances
from core.ui.messages import (
    get_transfer_text,
    get_transfer_wallets_text,
    get_transfer_wallet_text,
    get_transfer_recipient_text,
    get_transfer_amount_text,
    get_transfer_error_text,
    get_transfer_confirmation_text
)
from core.ui.keyboards import (
    get_transfer_chains_keyboard,
    get_transfer_wallets_keyboard,
    get_transfer_wallet_keyboard,
    get_back_keyboard
)
from core.tx.svm import (
    get_wallet_balance as svm_get_wallet_balance,
    execute_transfer_sol as svm_execute_transfer_sol,
    get_token_balance as svm_get_token_balance,
    get_token_meta as svm_get_token_meta,
    execute_transfer_token as svm_execute_transfer_token
)
from core.tx.evm import (
    batch_transfer_eth_with_private_keys,
    batch_transfer_token_with_private_keys
)
from core.trading.notifications import create_telegram_notification_callback

logger = logging.getLogger(__name__)

router = Router(name="transfer")


@router.callback_query(lambda c: c.data == "transfer")
async def cb_transfer(callback: CallbackQuery):
    """Show transfer chains selection."""
    try:
        await callback.message.edit_text(
            get_transfer_text(),
            reply_markup=get_transfer_chains_keyboard()
        )
    except Exception as e:
        logging.error(f"Error in cb_transfer: {e}")
        await callback.answer("Error. Retry.", show_alert=True)


@router.callback_query(lambda c: c.data and c.data.startswith("transfer-chain-"))
async def cb_transfer_handler(callback: CallbackQuery):
    """Show wallets for selected chain."""
    try:
        chain = callback.data.split("-")[2]
        wallets = await db_handler.get_wallets_by_user(callback.from_user.id, chain)
        
        # Fetch wallet balances for display
        wallet_balances = await fetch_wallet_balances(wallets, chain)
        
        keyboard = get_transfer_wallets_keyboard(wallets, chain)
        await callback.message.edit_text(
            get_transfer_wallets_text(wallets, chain, wallet_balances),
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in cb_transfer_handler: {e}")
        await callback.answer("Error. Retry.", show_alert=True)


@router.callback_query(lambda c: c.data and c.data.startswith("transfer-wallet-"))
async def cb_transfer_wallet(callback: CallbackQuery):
    """Show transfer options for selected wallet."""
    chainworks_client = get_chainworks_client()
    try:
        wallet_id = int(callback.data.split("-")[2])
        wallet = await db_handler.get_wallet_by_id(wallet_id)
        if not wallet:
            await callback.answer("Wallet not found!", show_alert=True)
            return
        wallet = wallet[0]
        chain = wallet['chain']
        
        # Fetch wallet balance for display
        try:
            if is_svm_chain(chain):
                balance_result = await svm_get_wallet_balance(chainworks_client, wallet['address'], chain)
                if balance_result and balance_result.get('success') and balance_result.get('result'):
                    balance_raw = balance_result['result'].get('balance', 0)
                    if isinstance(balance_raw, str) and balance_raw.startswith('0x'):
                        balance = int(balance_raw, 16)
                    else:
                        balance = int(balance_raw)
                else:
                    balance = 0
            else:
                balance_result = await chainworks_client.get_wallet_balance(wallet['address'], chain)
                balance = int(balance_result['result']['balance'], 16)
            
            decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18 if not is_svm_chain(chain) else 9)
            balance_decimal = balance / (10 ** decimals)
        except Exception as e:
            logging.error(f"Error fetching balance for wallet {wallet['address']}: {e}")
            balance_decimal = 0.0
        
        keyboard = get_transfer_wallet_keyboard(wallet, chain)
        await callback.message.edit_text(
            get_transfer_wallet_text(wallet, chain, balance_decimal),
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in cb_transfer_wallet: {e}")
        await callback.answer("Error. Retry.", show_alert=True)


@router.callback_query(lambda c: c.data and c.data.startswith("transfer-native-"))
async def cb_transfer_native(callback: CallbackQuery, state: FSMContext):
    """Handle native token transfer initiation."""
    try:
        wallet_id = int(callback.data.split("-")[2])
        wallet_data = await db_handler.get_wallet_by_id(wallet_id)
        if not wallet_data:
            await callback.answer("Wallet not found!", show_alert=True)
            return
        wallet = wallet_data[0]
        chain = wallet['chain']

        # Store wallet info in state
        await state.set_state(SettingsStates.waiting_for_recipient)
        await state.update_data(wallet=wallet, chain=chain, callback_message=callback.message)

        try:
            await callback.message.edit_text(
                get_transfer_recipient_text(wallet, chain),
                reply_markup=get_back_keyboard(f"transfer-wallet-{wallet_id}"),
                parse_mode="HTML"
            )
        except Exception as edit_error:
            logging.warning(f"Could not edit message in cb_transfer_native: {edit_error}")
            try:
                await callback.message.answer(
                    get_transfer_recipient_text(wallet, chain),
                    reply_markup=get_back_keyboard(f"transfer-wallet-{wallet_id}"),
                    parse_mode="HTML"
                )
            except Exception as send_error:
                logging.error(f"Could not send message in cb_transfer_native: {send_error}")
                await callback.answer("Error. Retry.", show_alert=True)
                return

    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in cb_transfer_native: {e}")
        await callback.answer("Error. Retry.", show_alert=True)


@router.message(SettingsStates.waiting_for_recipient)
async def process_transfer_recipient(message: Message, state: FSMContext):
    """Process recipient address input."""
    chainworks_client = get_chainworks_client()
    try:
        data = await state.get_data()
        wallet = data['wallet']
        chain = data['chain']
        callback_message = data['callback_message']

        recipient = message.text.strip()
        
        # Address validation
        if is_svm_chain(chain):
            try:
                decoded = base58.b58decode(recipient)
                if len(decoded) != 32:
                    raise ValueError("Invalid Solana address.")
            except Exception:
                raise ValueError("Invalid Solana address.")
        else:
            if not recipient.startswith('0x') or len(recipient) != 42:
                raise ValueError("Invalid address. Must be 0x + 42 chars.")

            try:
                if not Web3.is_address(recipient):
                    raise ValueError("Invalid Ethereum address.")
            except ImportError:
                try:
                    int(recipient, 16)
                except ValueError:
                    raise ValueError("Invalid hex address.")

        # Get wallet balance
        try:
            if is_svm_chain(chain):
                balance_result = await svm_get_wallet_balance(chainworks_client, wallet['address'], chain)
                if balance_result and balance_result.get('success') and balance_result.get('result'):
                    balance_raw = balance_result['result'].get('balance', 0)
                    if isinstance(balance_raw, str) and balance_raw.startswith('0x'):
                        balance = int(balance_raw, 16)
                    else:
                        balance = int(balance_raw)
                else:
                    balance = 0
            else:
                balance_result = await chainworks_client.get_wallet_balance(wallet['address'], chain)
                balance = int(balance_result['result']['balance'], 16)
        except Exception as e:
            logging.error(f"Error fetching wallet balance: {e}")
            raise ValueError("Unable to fetch wallet balance.")
        
        # Store recipient and balance, move to amount state
        await state.set_state(SettingsStates.waiting_for_amount)
        await state.update_data(recipient=recipient, balance=balance)

        try:
            await callback_message.edit_text(
                get_transfer_amount_text(wallet, chain, recipient, balance),
                reply_markup=get_back_keyboard(f"transfer-wallet-{wallet['id']}"),
                parse_mode="HTML"
            )
        except Exception as edit_error:
            logging.warning(f"Could not edit message in process_transfer_recipient: {edit_error}")
            try:
                await callback_message.answer(
                    get_transfer_amount_text(wallet, chain, recipient, balance),
                    reply_markup=get_back_keyboard(f"transfer-wallet-{wallet['id']}"),
                    parse_mode="HTML"
                )
            except Exception as send_error:
                logging.error(f"Could not send message in process_transfer_recipient: {send_error}")
                await message.reply(
                    "Error updating message. Restart transfer.",
                    reply_markup=get_back_keyboard(f"transfer-wallet-{wallet['id']}")
                )
                
        await message.delete()

    except ValueError as e:
        data = await state.get_data()
        await state.clear() 
        await message.reply(
            get_transfer_error_text(str(e)),
            reply_markup=get_back_keyboard(f"transfer-wallet-{data['wallet']['id']}"),
            parse_mode="HTML"
        )
    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in process_transfer_recipient: {e}")
        await state.clear()
        await message.reply("Internal error. Retry.")


@router.message(SettingsStates.waiting_for_amount)
async def process_transfer_amount(message: Message, state: FSMContext):
    """Process amount input and execute transfer."""
    bot = get_bot()
    chainworks_client = get_chainworks_client()

    try:
        data = await state.get_data()
        wallet = data['wallet']
        chain = data['chain']
        recipient = data['recipient']
        balance = data['balance']
        callback_message = data['callback_message']
        user_id = message.from_user.id
        chat_id = message.chat.id

        # Parse amount
        amount_text = message.text.strip()
        if amount_text.endswith('%'):
            percentage = float(amount_text[:-1])
            if not 0 < percentage <= 100:
                raise ValueError("✕ Percentage must be between 0 and 100")
            amount = int(balance * percentage / 100)
        else:
            try:
                amount_decimal = float(amount_text)
                if amount_decimal <= 0:
                    raise ValueError("✕ Amount must be greater than 0")

                decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18)
                amount = int(amount_decimal * (10 ** decimals))

                if amount >= balance:
                    max_amount = balance * 0.99
                    max_decimal = max_amount / (10 ** decimals)
                    native_symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())
                    raise ValueError(f"✕ Amount exceeds balance. Max: {max_decimal:.6f} {native_symbol}")

            except ValueError as ve:
                if "✕" in str(ve):
                    raise ve
                raise ValueError("✕ Invalid amount format.")

        # Execute transfer
        try:
            if is_svm_chain(chain):
                result = await svm_execute_transfer_sol(
                    chainworks_client=chainworks_client,
                    wallet_address=wallet['address'],
                    private_key=wallet['private_key'],
                    recipient=recipient,
                    amount=str(amount),
                    prio_fees="1000000",
                    chain=chain
                )

                # Register a status callback so the user gets a confirmation
                # message once the engine reports the tx as mined. Without
                # this, the UI stays stuck on "Transfer Submitted".
                tx_log_id = result.get('transactionLogId') if isinstance(result, dict) else None
                if result.get('success') and tx_log_id:
                    telegram_callback = await create_telegram_notification_callback(
                        bot.send_message
                    )
                    user_data = {
                        'user_id': user_id,
                        'chat_id': chat_id,
                        'request_metadata': {
                            'operation': 'transfer_eth',
                            'chain': chain,
                            'wallet': wallet['address'],
                            'amount': amount,
                            'recipient': recipient,
                        },
                    }
                    chainworks_client.register_transaction_callback(
                        tx_log_id,
                        callback=telegram_callback,
                        user_data=user_data,
                    )
            else:
                telegram_callback = await create_telegram_notification_callback(
                    bot.send_message
                )
                
                user_data = {
                    'user_id': user_id,
                    'chat_id': chat_id,
                    'request_metadata': {
                        'operation': 'transfer_eth',
                        'chain': chain,
                        'wallet': wallet['address'],
                        'amount': amount,
                        'recipient': recipient
                    }
                }
                
                result = await batch_transfer_eth_with_private_keys(
                    chainworks_client=chainworks_client,
                    wallets=[wallet],
                    chain=chain,
                    recipient=recipient,
                    amount=str(amount),
                    gas={'maxPriorityFeePerGas': int(3 * 10**9)},
                    send_route=PUBLIC_PRIVATE_MAP[chain],
                    telegram_callback=telegram_callback,
                    user_data=user_data
                )
            
        except Exception as transfer_error:
            logging.error(f"Transfer failed: {transfer_error}")
            await state.clear()
            await message.reply(
                get_transfer_error_text(f"Transfer failed: {str(transfer_error)}"),
                reply_markup=get_back_keyboard(f"transfer-wallet-{wallet['id']}"),
                parse_mode="HTML"
            )
            return

        await state.clear()
        
        if result.get('success') is False:
            error = result.get('error', 'Transfer failed')
            if isinstance(error, dict):
                error_msg = error.get('message', 'Transfer failed')
            else:
                error_msg = str(error)
            logging.error(f"Final transfer result failed: {error_msg}")
            try:
                await callback_message.edit_text(
                    get_transfer_error_text(error_msg),
                    reply_markup=get_back_keyboard(f"transfer-wallet-{wallet['id']}"),
                    parse_mode="HTML"
                )
            except Exception as edit_error:
                logging.warning(f"Could not edit error message: {edit_error}")
                await message.reply(
                    get_transfer_error_text(error_msg),
                    reply_markup=get_back_keyboard(f"transfer-wallet-{wallet['id']}"),
                    parse_mode="HTML"
                )
            await message.delete()
            return

        # Show success confirmation
        try:
            await callback_message.edit_text(
                get_transfer_confirmation_text(wallet, chain, recipient, amount, balance),
                reply_markup=get_back_keyboard("mainmenu"),
                parse_mode="HTML"
            )
        except Exception as edit_error:
            logging.warning(f"Could not edit confirmation message: {edit_error}")
            await message.reply(
                get_transfer_confirmation_text(wallet, chain, recipient, amount, balance),
                reply_markup=get_back_keyboard("mainmenu"),
                parse_mode="HTML"
            )

        # Record transaction in database
        try:
            tx_hash = 'unknown'
            
            if is_svm_chain(chain):
                tx_hash = result.get('signature', 'unknown')
            else:
                result_data = result.get('result', {})
                
                if isinstance(result_data, list) and len(result_data) > 0:
                    first_result = result_data[0]
                    if isinstance(first_result, dict):
                        sent_txs = first_result.get('sentTransactions', [])
                        if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                            if isinstance(sent_txs[0], dict):
                                tx_hash = sent_txs[0].get('transactionHash', 'unknown')
                        
                        if tx_hash == 'unknown':
                            tx_hash = first_result.get('transactionHash', 'unknown')
                elif isinstance(result_data, dict):
                    sent_txs = result_data.get('sentTransactions', [])
                    if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                        if isinstance(sent_txs[0], dict):
                            tx_hash = sent_txs[0].get('transactionHash', 'unknown')
                    
                    if tx_hash == 'unknown':
                        tx_hash = result_data.get('transactionHash', 'unknown')
            
            await db_handler.insert_transaction(
                message.from_user.id,
                chain,
                "native", 
                "native", 
                amount, 
                amount, 
                amount,
                tx_hash
            )
            logging.info(f"Successfully recorded {chain.upper()} transfer transaction: {tx_hash}")
        except Exception as db_error:
            logging.error(f"Error recording transaction: {db_error}")
        
        await message.delete()

    except ValueError as e:
        data = await state.get_data()
        await state.clear()
        await message.reply(
            get_transfer_error_text(str(e)),
            reply_markup=get_back_keyboard(f"transfer-wallet-{data['wallet']['id']}"),
            parse_mode="HTML"
        )
    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in process_transfer_amount: {e}")
        await state.clear()
        await message.reply("Internal error. Retry.")


# Token transfer handlers
@router.callback_query(lambda c: c.data and c.data.startswith("transfer-token-"))
async def cb_transfer_token(callback: CallbackQuery, state: FSMContext):
    """Handle token transfer initiation."""
    try:
        parts = callback.data.split('-')
        if len(parts) != 4:
            await callback.answer("Error. Contact admin.", show_alert=True)
            return
            
        wallet_id = int(parts[2])
        chain = parts[3]
        
        wallet = await db_handler.get_wallet_by_id(wallet_id)
        if not wallet:
            await callback.answer("Wallet not found.", show_alert=True)
            return

        await state.set_state(SettingsStates.waiting_for_token_address)
        await state.update_data(wallet=wallet, chain=chain, callback_message=callback.message)

        if is_svm_chain(chain):
            tip_text = "<i>Paste the full token mint address.</i>"
        else:
            tip_text = "<i>Paste the full 0x... address.</i>"

        await callback.message.edit_text(
            "◎ <b>Token Transfer</b>\n\n"
            f"<b>Enter token contract address:</b>\n\n"
            f"{tip_text}",
            reply_markup=None,
            parse_mode="HTML"
        )
        
    except Exception as e:
        traceback.print_exc()
        await callback.answer("Error. Retry.", show_alert=True)


@router.message(SettingsStates.waiting_for_token_address)
async def process_token_address(message: Message, state: FSMContext):
    """Process token address input."""
    chainworks_client = get_chainworks_client()
    try:
        data = await state.get_data()
        wallet = data['wallet']
        if not wallet:
            raise ValueError("Wallet not found")
            
        wallet_dict = dict(wallet[0])
        chain = data['chain']
        callback_message = data['callback_message']

        token_address = message.text.strip()
        
        if is_svm_chain(chain):
            try:
                decoded = base58.b58decode(token_address)
                if len(decoded) != 32:
                    raise ValueError("Invalid Solana token address. Must be a valid base58 public key.")
            except Exception:
                raise ValueError("Invalid Solana token address format. Please use a valid base58 address.")
            
            token_info = await svm_get_token_meta(chainworks_client, token_address, chain)
            balance_result = await svm_get_token_balance(chainworks_client, wallet_dict['address'], token_address, chain)
            
            if not token_info.get('success') or not token_info.get('result'):
                raise ValueError("Could not fetch token information. Please check the token address.")
            
            balance_raw = balance_result.get('result', {}).get('balance', 0)
            if isinstance(balance_raw, str) and balance_raw.startswith('0x'):
                token_balance = int(balance_raw, 16)
            else:
                token_balance = int(balance_raw) if balance_raw else 0
            
            decimals = int(token_info['result'].get('decimals', 9))
            token_name = token_info['result'].get('name', 'Unknown')
            token_symbol = token_info['result'].get('symbol', 'TOKEN')
        else:
            if not token_address.startswith('0x') or len(token_address) != 42:
                raise ValueError("Invalid token address format. Please use a valid 0x... address.")

            token_info = await chainworks_client.get_token_meta(token_address, chain)
            balance_result = await chainworks_client.get_token_balance(wallet_dict['address'], token_address, chain)
            
            if not token_info.get('result'):
                raise ValueError("Could not fetch token information. Please check the token address.")
            
            token_balance = int(balance_result['result']['balance'], 16)
            decimals = int(token_info['result']['decimals'])
            token_name = token_info['result']['name']
            token_symbol = token_info['result']['symbol']
        
        token_balance_formatted = token_balance / (10 ** decimals)

        await state.set_state(SettingsStates.waiting_for_token_recipient)
        await state.update_data(
            token_address=token_address,
            token_info={'name': token_name, 'symbol': token_symbol, 'decimals': decimals},
            token_balance=token_balance
        )

        if is_svm_chain(chain):
            tip_text = "<i>Paste the full address.</i>"
        else:
            tip_text = "<i>Paste the full 0x... address.</i>"

        await callback_message.edit_text(
            f"◎ <b>Token Transfer</b>\n\n"
            f"<b>Token:</b> {token_name} ({token_symbol})\n"
            f"<b>Balance:</b> {token_balance_formatted:.6f}\n\n"
            f"<b>Enter recipient address:</b>\n\n"
            f"{tip_text}",
            reply_markup=None,
            parse_mode="HTML"
        )

        await message.delete()
        
    except ValueError as e:
        await state.clear()
        await message.reply(
            f"△ <b>Invalid Input</b>\n\n{str(e)}",
            parse_mode="HTML"
        )
    except Exception as e:
        await state.clear()
        traceback.print_exc()
        await message.reply(
            "△ <b>Error</b>\n\nFailed to process token address. Retry.",
            parse_mode="HTML"
        )


@router.message(SettingsStates.waiting_for_token_recipient)
async def process_token_recipient(message: Message, state: FSMContext):
    """Process token transfer recipient address input."""
    try:
        data = await state.get_data()
        chain = data['chain']
        token_info = data['token_info']
        token_balance = data['token_balance']
        callback_message = data['callback_message']

        recipient = message.text.strip()
        
        if is_svm_chain(chain):
            try:
                decoded = base58.b58decode(recipient)
                if len(decoded) != 32:
                    raise ValueError("Invalid Solana address. Must be a valid base58 public key.")
            except Exception:
                raise ValueError("Invalid Solana address format. Please use a valid base58 address.")
        else:
            if not recipient.startswith('0x') or len(recipient) != 42:
                raise ValueError("Invalid recipient address format. Please use a valid 0x... address.")

        await state.set_state(SettingsStates.waiting_for_token_amount)
        await state.update_data(recipient=recipient)

        decimals = int(token_info['decimals'])
        token_balance_formatted = token_balance / (10 ** decimals)
        await callback_message.edit_text(
            f"◎ <b>Token Transfer</b>\n\n"
            f"<b>Token:</b> {token_info['name']} ({token_info['symbol']})\n"
            f"<b>Balance:</b> {token_balance_formatted:.6f}\n"
            f"<b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n\n"
            f"<b>Enter amount:</b>\n"
            f"<i>e.g. 100 or 50%</i>",
            reply_markup=None,
            parse_mode="HTML"
        )

        await message.delete()
        
    except ValueError as e:
        await state.clear()
        await message.reply(
            f"△ <b>Invalid Address</b>\n\n{str(e)}",
            parse_mode="HTML"
        )
    except Exception as e:
        await state.clear()
        traceback.print_exc()
        await message.reply(
            "△ <b>Error</b>\n\nFailed to process recipient. Retry.",
            parse_mode="HTML"
        )


@router.message(SettingsStates.waiting_for_token_amount)
async def process_token_amount(message: Message, state: FSMContext):
    """Process token transfer amount input and execute transfer."""
    bot = get_bot()
    chainworks_client = get_chainworks_client()
    user_id = message.from_user.id
    chat_id = message.chat.id
    
    try:
        data = await state.get_data()
        await state.clear()
        wallet = data['wallet']
        chain = data['chain']
        token_address = data['token_address']
        token_info = data['token_info']
        token_balance = data['token_balance']
        recipient = data['recipient']
        callback_message = data['callback_message']

        amount_text = message.text.strip().replace(' ', '')
        decimals = int(token_info['decimals'])
        
        if '%' in amount_text:
            try:
                percentage_str = amount_text.replace('%', '').strip()
                percentage = float(percentage_str)
                
                if not 0 < percentage <= 100:
                    raise ValueError("Percentage must be between 0.01% and 100%")
                    
                amount = int(token_balance * percentage / 100)
                amount_display = f"{percentage}%"
                
            except ValueError as ve:
                if "could not convert" in str(ve).lower():
                    raise ValueError("Invalid percentage format. Use format like: 50%")
                raise ve
        else:
            try:
                amount_float = float(amount_text)
                if amount_float <= 0:
                    raise ValueError("Amount must be greater than 0")
                    
                amount = int(amount_float * (10 ** decimals))
                if amount > token_balance:
                    balance_formatted = token_balance / (10 ** decimals)
                    raise ValueError(f"Amount exceeds balance. Available: {balance_formatted:.6f} {token_info['symbol']}")
                    
                amount_display = f"{amount_float:.6f}"
                
            except ValueError as ve:
                if "could not convert" in str(ve).lower():
                    raise ValueError("Invalid amount format. Use numbers or percentage (50%)")
                raise ve

        if amount == 0:
            raise ValueError("Transfer amount cannot be zero")

        wallet_dict = dict(wallet[0])
        wallet_address = wallet_dict['address']
        
        wallets = [{
            'address': wallet_address,
            'wallet_id': wallet_dict['wallet_id'],
            'shard': wallet_dict['shard']
        }]

        try:
            await callback_message.edit_text(
                f"◎ <b>Processing Token Transfer</b>\n\n"
                f"<b>Token:</b> {token_info['name']} ({token_info['symbol']})\n"
                f"<b>Amount:</b> {amount_display}\n"
                f"<b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n\n"
                f"<i>Submitting transaction...</i>",
                parse_mode="HTML"
            )
        except Exception:
            await message.reply(
                f"◎ <b>Processing Token Transfer</b>\n\n"
                f"<b>Token:</b> {token_info['name']} ({token_info['symbol']})\n"
                f"<b>Amount:</b> {amount_display}\n"
                f"<b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n\n"
                f"<i>Submitting transaction...</i>",
                parse_mode="HTML"
            )

        try:
            if is_svm_chain(chain):
                result = await svm_execute_transfer_token(
                    chainworks_client=chainworks_client,
                    wallet_address=wallet_address,
                    private_key=wallet_dict['private_key'],
                    recipient=recipient,
                    token_address=token_address,
                    amount=str(amount),
                    prio_fees="1000000",
                    chain=chain
                )

                tx_log_id = result.get('transactionLogId') if isinstance(result, dict) else None
                if result.get('success') and tx_log_id:
                    telegram_callback = await create_telegram_notification_callback(
                        bot.send_message
                    )
                    user_data = {
                        'user_id': user_id,
                        'chat_id': chat_id,
                        'request_metadata': {
                            'operation': 'transfer_token',
                            'chain': chain,
                            'wallet': wallet_address,
                            'token_address': token_address,
                            'token_decimals': decimals,
                            'amount': str(amount),
                            'recipient': recipient,
                        },
                    }
                    chainworks_client.register_transaction_callback(
                        tx_log_id,
                        callback=telegram_callback,
                        user_data=user_data,
                    )
            else:
                telegram_callback = await create_telegram_notification_callback(
                    bot.send_message
                )
                
                user_data = {
                    'user_id': user_id,
                    'chat_id': chat_id,
                    'request_metadata': {
                        'operation': 'transfer_token',
                        'chain': chain,
                        'wallet': wallet_address,
                        'token_address': token_address,
                        'token_decimals': decimals,
                        'amount': str(amount),
                        'recipient': recipient,
                        'native_received': None
                    }
                }

                result = await batch_transfer_token_with_private_keys(
                    chainworks_client=chainworks_client,
                    wallets=wallets,
                    chain=chain,
                    recipient=recipient,
                    token=token_address,
                    amount=str(amount),
                    gas={'maxPriorityFeePerGas': int(3 * 10**9)},
                    send_route=PUBLIC_PRIVATE_MAP[chain],
                    telegram_callback=telegram_callback,
                    user_data=user_data
                )
        except Exception as transfer_error:
            logging.error(f"Token transfer failed: {transfer_error}")
            raise ValueError(f"Transfer failed: {str(transfer_error)}")

        if result.get('success', False):
            tx_hashes = []
            
            if is_svm_chain(chain):
                tx_signature = result.get('signature', '')
                if tx_signature:
                    tx_hashes.append(tx_signature)
            else:
                result_data = result.get('result', {})
                
                if isinstance(result_data, list):
                    for wallet_result in result_data:
                        if isinstance(wallet_result, dict):
                            sent_txs = wallet_result.get('sentTransactions', [])
                            if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                                if isinstance(sent_txs[0], dict):
                                    tx_hash = sent_txs[0].get('transactionHash')
                                    if tx_hash:
                                        tx_hashes.append(tx_hash)
                                        continue
                            
                            if wallet_result.get('success') and 'transactionHash' in wallet_result.get('result', {}):
                                tx_hashes.append(wallet_result['result']['transactionHash'])
                elif isinstance(result_data, dict):
                    sent_txs = result_data.get('sentTransactions', [])
                    if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                        if isinstance(sent_txs[0], dict):
                            tx_hash = sent_txs[0].get('transactionHash')
                            if tx_hash:
                                tx_hashes.append(tx_hash)
                
                if not tx_hashes and 'transactionHash' in result_data:
                    tx_hashes.append(result_data['transactionHash'])

            if tx_hashes:
                for tx_hash in tx_hashes:
                    try:
                        await db_handler.insert_transaction(
                            user_id, chain, 'transfer_out', token_address,
                            0, 0, amount / (10 ** decimals), tx_hash
                        )
                    except Exception as db_error:
                        print(f"Database logging error: {db_error}")

            success_message = (
                f"● <b>Token Transfer Submitted</b>\n\n"
                f"<b>Token:</b> {token_info['name']} ({token_info['symbol']})\n"
                f"<b>Amount:</b> {amount_display}\n"
                f"<b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n\n"
                f"<b>Tx:</b> <code>{tx_hashes[0] if tx_hashes else 'Processing...'}</code>\n\n"
                f"<i>You will be notified when mined.</i>"
            )
            
            try:
                await callback_message.edit_text(success_message, reply_markup=None, parse_mode="HTML")
            except Exception:
                await message.reply(success_message, parse_mode="HTML")
                
        else:
            error = result.get('error', 'Transfer failed')
            if isinstance(error, dict):
                error_msg = error.get('message', 'Transfer failed')
            else:
                error_msg = str(error)
            raise ValueError(f"Transfer failed: {error_msg}")

        await state.clear()

        try:
            await message.delete()
        except Exception:
            pass
            
    except ValueError as e:
        await state.clear()
        await message.reply(
            f"△ <b>Invalid Input</b>\n\n{str(e)}\n\n"
            f"<i>Try again with a valid amount or percentage.</i>",
            parse_mode="HTML"
        )
    except Exception as e:
        await state.clear()
        traceback.print_exc()
        await message.reply(
            f"✕ <b>Transfer Error</b>\n\n"
            f"Failed to process token transfer.\n\n"
            f"<i>Retry or contact support.</i>",
            parse_mode="HTML"
        )
