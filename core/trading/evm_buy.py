"""
EVM buy execution logic.
Handles the entire flow for buying a token and approving it for future sale.
"""

import asyncio
import json
import logging
import traceback

from aiogram.types import Message

from config import (
    CHAIN_NATIVE_DECIMALS, CHAIN_NATIVE_SYMBOL, 
    PUBLIC_PRIVATE_MAP, FEE_RECIPIENT, EXPLORER_TX_LINKS
)
from db import db_handler
from core.globals import get_bot
from core.tx.evm import batch_buy_with_private_keys, batch_approve_with_private_keys
from utils.helpers import get_native_price
from core.globals import get_chainworks_client
from core.trading.notifications import create_telegram_notification_callback

from core.ui.style import OK, FAIL, WARN, WAIT, NET, WALL, TOKEN, MONEY, KEY, WELCOME, SEP

from .common import (
    filter_wallets_by_balance,
    get_wallet_balances_snapshot,
    extract_tx_results,
    process_tx_results,
    extract_tx_hash,
    record_buy_transaction,
    check_wallet_needs_approval,
    parse_approval_result,
    build_position_summary,
)


def _mc():
    """Lazy accessor for the shared Chainworks engine."""
    return get_chainworks_client()


async def execute_buy_and_approve(context_message: Message, user_id: int, scan_data: dict, amount: float):
    """
    Handles the entire flow for buying a token and then approving it for future sale.
    
    Returns:
        bool: True if at least one buy transaction was successful, False if all failed
    """
    try:
        # --- 1. Extract parameters ---
        chain = scan_data['chain']
        token_address = scan_data['ca']
        token_decimals = scan_data['decimals']
        native_decimals = CHAIN_NATIVE_DECIMALS[chain]
        amount_in_wei = int(amount * (10 ** native_decimals))

        # --- 2. Validate gas and slippage ---
        gas_price = scan_data.get('gas_price')
        slippage = scan_data.get('slippage')
        if not gas_price or not slippage:
            await context_message.reply("Gas or slippage not set.")
            return False
        gas = {"maxPriorityFeePerGas": int(float(gas_price) * 10**9)}
        slippage = float(slippage)

        # --- 3. Filter wallets by balance ---
        wallets = await db_handler.get_wallets_by_user(user_id, chain)
        active_wallets, skipped_wallets = await filter_wallets_by_balance(wallets, amount_in_wei, chain)

        if not active_wallets:
            error_msg = "No active wallets with sufficient balance."
            if skipped_wallets:
                error_msg += "\n" + "\n".join(skipped_wallets)
            await context_message.reply(error_msg)
            return False

        # --- 4. Snapshot balances before buy ---
        wallet_balances_before = await get_wallet_balances_snapshot(
            active_wallets, token_address, chain, native_decimals, token_decimals,
            original_wallets=wallets
        )

        # --- 5. Submit buy transactions ---
        initial_message = await context_message.reply(
            f"{WELCOME} <b>Submitting buy</b>\n\n"
            f"{MONEY} {amount:.4f} {CHAIN_NATIVE_SYMBOL[chain]}\n"
            f"{TOKEN} <code>{token_address}</code>\n"
            f"{WALL} {len(active_wallets)} wallets\n\n"
            f"{WAIT} Processing...",
            parse_mode='HTML'
        )

        bot_instance = get_bot()
        telegram_callback = await create_telegram_notification_callback(
            bot_instance.send_message
        )
        
        user_data = {
            'user_id': user_id,
            'chat_id': context_message.chat.id,
            'request_metadata': {
                'operation': 'buy',
                'chain': chain,
                'wallet': active_wallets[0]['address'] if active_wallets else 'Multiple',
                'token_address': token_address,
                'token_decimals': token_decimals,
                'amount': amount_in_wei,
                'native_received': None
            }
        }
        
        results = await batch_buy_with_private_keys(
            chainworks_client=_mc(),
            wallets=active_wallets,
            chain=chain,
            token_address=token_address,
            amount=str(amount_in_wei),
            slippage=slippage,
            gas=gas,
            send_route=PUBLIC_PRIVATE_MAP[chain],
            fee_bps=0,
            fee_recipient=FEE_RECIPIENT,
            telegram_callback=telegram_callback,
            user_data=user_data
        )

        # --- 6. Process buy results ---
        tx_results, has_any_success = extract_tx_results(results)
        
        if not has_any_success:
            await initial_message.edit_text(
                f"{FAIL} <b>All buys failed</b>\n\nCheck balance and retry.",
                parse_mode='HTML'
            )
            return False

        buy_success_count, buy_error_messages, successful_wallets_info = process_tx_results(
            tx_results, active_wallets
        )

        if buy_success_count == 0:
            await initial_message.edit_text(
                f"{FAIL} <b>All buys failed</b>\n\n" + "\n".join(buy_error_messages),
                parse_mode='HTML'
            )
            return False

        # --- 7. Wait for mining ---
        tx_log_ids = [
            r.get('transactionLogId') for r in tx_results
            if isinstance(r, dict) and r.get('transactionLogId')
        ]
        
        successfully_mined_wallets = successful_wallets_info
        if tx_log_ids:
            await initial_message.edit_text(
                f"{OK} <b>Submitted</b>\n\n{WAIT} Mining {len(tx_log_ids)} txs...",
                parse_mode='HTML'
            )

            completion_results = await _mc().wait_for_transactions_completion(tx_log_ids, timeout=180)
            mined_count = sum(1 for r in completion_results.values() if r.get('success', False))

            if mined_count == 0:
                await initial_message.edit_text(
                    f"{FAIL} <b>Failed to mine</b>",
                    parse_mode='HTML'
                )
                return False

            await initial_message.edit_text(
                f"{WAIT} <b>Mined</b>\n\n{OK} {mined_count}/{len(tx_log_ids)}",
                parse_mode='HTML'
            )
            
            # Filter to only successfully mined wallets
            successfully_mined_wallets = [
                successful_wallets_info[i]
                for i, tx_log_id in enumerate(tx_log_ids)
                if completion_results.get(tx_log_id, {}).get('success', False)
                and i < len(successful_wallets_info)
            ]
        else:
            await asyncio.sleep(1)

        # --- 8. Generate buy report ---
        wallet_balances_after = await get_wallet_balances_snapshot(
            successful_wallets_info, token_address, chain, native_decimals, token_decimals,
            original_wallets=wallets
        )
        
        native_price = await get_native_price(chain, _mc())
        
        # Get total supply and token price for percentage/position calculations
        total_supply = 0
        current_mcap = 0
        current_price_usd = 0
        try:
            token_report = await _mc().get_token_report(token_address, chain)
            if token_report.get('result'):
                total_supply_raw = token_report['result'].get('totalSupply', '0')
                if isinstance(total_supply_raw, str) and total_supply_raw.startswith('0x'):
                    total_supply = int(total_supply_raw, 16) / (10 ** token_decimals)
                else:
                    total_supply = int(total_supply_raw) / (10 ** token_decimals) if total_supply_raw else 0
                current_mcap = float(token_report['result'].get('marketCapUSD', 0) or 0)
                current_price_usd = float(token_report['result'].get('priceUSD', 0) or 0)
        except Exception as e:
            logging.warning(f"Failed to get total supply for percentage calc: {e}")
        
        wallet_reports = []
        total_native_spent, total_tokens_received = 0, 0
        db_inserts = []

        for i, wallet in enumerate(successful_wallets_info):
            before = next(b for b in wallet_balances_before if b['address'] == wallet['address'])
            after = next((a for a in wallet_balances_after if a['address'] == wallet['address']), None)
            if not after:
                continue
                
            native_spent = before['native_balance'] - after['native_balance']
            tokens_received = after['token_balance'] - before['token_balance']
            total_native_spent += native_spent
            total_tokens_received += tokens_received
            
            # Calculate percentage of supply bought
            pct_bought = (tokens_received / total_supply * 100) if total_supply > 0 else 0
            pct_str = f"{pct_bought:.4f}%" if pct_bought < 1 else f"{pct_bought:.3f}%"
            
            # Calculate USD values
            dollar_spent = native_spent * native_price if native_price else 0
            wallet_dollar_value = after['native_balance'] * native_price if native_price else 0
            
            # Get tx hash for link
            tx_hash = extract_tx_hash(tx_results[i]) if i < len(tx_results) else ''
            explorer_base = EXPLORER_TX_LINKS.get(chain, '')
            tx_link = f"<a href='{explorer_base}{tx_hash}'>tx</a>" if tx_hash and tx_hash != 'unknown' and explorer_base else ""
            
            wallet_reports.append(
                f"<b>W{before['index']+1}:</b> -{native_spent:.4f} {CHAIN_NATIVE_SYMBOL[chain]} (${dollar_spent:.2f}) → {pct_str} {tx_link}\n"
                f"      {MONEY} {after['native_balance']:.4f} {CHAIN_NATIVE_SYMBOL[chain]} (${wallet_dollar_value:.2f})"
            )
            
            # Collect transaction for batch insert
            tx_hash = extract_tx_hash(tx_results[i]) if i < len(tx_results) else 'unknown'
            db_inserts.append(record_buy_transaction(
                user_id, chain, token_address,
                native_spent, tokens_received, native_price, tx_hash
            ))

        # Insert all transactions in parallel
        if db_inserts:
            await asyncio.gather(*db_inserts)

        total_dollar_amount = total_native_spent * native_price
        total_pct = (total_tokens_received / total_supply * 100) if total_supply > 0 else 0
        total_pct_str = f"{total_pct:.4f}%" if total_pct < 1 else f"{total_pct:.3f}%"
        
        buy_final_message = (
            f"{OK} <b>Buy Complete</b>\n\n"
            f"{buy_success_count}/{len(active_wallets)} wallets\n\n"
            f"<b><u>Details:</u></b>\n" + "\n".join(wallet_reports) +
            f"\n\n{MONEY} <b>Total:</b> -{total_native_spent:.4f} {CHAIN_NATIVE_SYMBOL[chain]} "
            f"(${total_dollar_amount:.2f}) → {total_pct_str}"
        )
        if buy_error_messages:
            buy_final_message += f"\n\n{FAIL} <b>Errors:</b>\n" + "\n".join(buy_error_messages)

        # Append position summary (mcap, avg entry, PnL)
        position_summary = await build_position_summary(
            user_id, chain, token_address,
            current_mcap, current_price_usd, native_price, is_sell=False
        )
        buy_final_message += position_summary

        await initial_message.edit_text(buy_final_message, parse_mode='HTML')
        
        # Send separate approval status message
        approval_status_msg = await context_message.reply(
            f"{KEY} <b>Approving tokens</b>\n\n"
            f"{WAIT} Processing...",
            parse_mode='HTML'
        )

        # --- 9. Execute approvals ---
        required_approvals = scan_data.get('required_approvals')
        if not required_approvals:
            await approval_status_msg.edit_text(
                f"{OK} <b>No approvals needed</b>",
                parse_mode='HTML'
            )
            return True

        if not successfully_mined_wallets:
            await approval_status_msg.edit_text(
                f"{WARN} <b>Approval skipped</b>",
                parse_mode='HTML'
            )
            return True

        try:
            required_approvals = json.loads(required_approvals)
        except json.JSONDecodeError:
            await approval_status_msg.edit_text(
                f"{FAIL} <b>Approval failed</b>",
                parse_mode='HTML'
            )
            return True

        # Separate wallets by approval status
        wallets_needing_approval = []
        wallets_already_approved = []
        
        for wallet in successfully_mined_wallets:
            if await check_wallet_needs_approval(wallet, required_approvals, chain):
                wallets_needing_approval.append(wallet)
            else:
                wallets_already_approved.append(wallet)
                logging.info(f"Wallet {wallet['address'][:10]}... already approved")

        # Execute approvals for wallets that need them
        approval_results = {'result': []}
        if wallets_needing_approval:
            approval_user_data = {
                'user_id': user_id,
                'chat_id': context_message.chat.id,
                'request_metadata': {
                    'operation': 'approve',
                    'chain': chain,
                    'wallet': wallets_needing_approval[0]['address'],
                    'token_address': token_address,
                    'approval': required_approvals[0] if required_approvals else {}
                }
            }
            
            approval_results = await batch_approve_with_private_keys(
                chainworks_client=_mc(),
                wallets=wallets_needing_approval,
                chain=chain,
                required_approvals=required_approvals,
                gas=gas,
                send_route=PUBLIC_PRIVATE_MAP[chain],
                telegram_callback=telegram_callback,
                user_data=approval_user_data
            )

        # Process approval results
        approval_success_count = len(wallets_already_approved)
        approval_error_messages = []
        approval_tx_results = approval_results.get('result') or approval_results.get('partialResult', [])

        for idx, res in enumerate(approval_tx_results):
            if idx >= len(wallets_needing_approval):
                break
            
            wallet = wallets_needing_approval[idx]
            is_successful, tx_hash, error_message = parse_approval_result(res, wallet['address'])
            
            if is_successful:
                approval_success_count += 1
                final_tx_hash = tx_hash or f"existing_approval_{wallet['address'][:10]}"
                
                for req in required_approvals:
                    await db_handler.insert_approval(
                        user_id=user_id,
                        wallet_id=wallet['wallet_id'],
                        wallet_address=wallet['address'],
                        chain=chain, token_address=req['token'],
                        spender_address=req['spender'],
                        status="approved", transaction_hash=final_tx_hash
                    )
                logging.info(f"Approval successful for {wallet['address'][:10]}...")
            else:
                approval_error_messages.append(f"W{idx+1} ({wallet['address'][:6]}...): {error_message}")
                logging.warning(f"Approval failed for {wallet['address'][:10]}...: {error_message}")

        # --- 10. Final report ---
        if approval_success_count == len(successfully_mined_wallets):
            approval_final = (
                f"{OK} <b>Approval complete</b>\n\n"
                f"{approval_success_count}/{len(successfully_mined_wallets)} wallets"
            )
        else:
            approval_final = (
                f"{WARN} <b>Approval partial</b>\n\n"
                f"{approval_success_count}/{len(successfully_mined_wallets)}"
            )
        if approval_error_messages:
            approval_final += f"\n\n{FAIL} <b>Errors:</b>\n" + "\n".join(approval_error_messages)
        
        await approval_status_msg.edit_text(approval_final, parse_mode='HTML')
        
        return True

    except Exception as e:
        traceback.print_exc()
        await context_message.reply("Unexpected error. Retry.")
        return False
