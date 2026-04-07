"""
SVM (Solana) sell execution logic.
Handles the entire flow for selling tokens on Solana chains.
"""

import asyncio
import logging
import traceback

from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

from config import EXPLORER_TX_LINKS, PUBLIC_PRIVATE_MAP
from db import db_handler
from core.tx.svm import (
    execute_sell as svm_execute_sell,
    batch_execute_sell as svm_batch_execute_sell,
    get_wallet_balance as svm_get_wallet_balance,
    get_token_balance as svm_get_token_balance,
    get_token_report as svm_get_token_report,
    wait_for_svm_transaction_completion,
    sol_to_lamports, lamports_to_sol
)
from utils.helpers import get_native_price
from core.globals import get_chainworks_client


def _mc():
    """Lazy accessor for the shared Chainworks engine."""
    return get_chainworks_client()

# Fee recipient for Solana
FEE_RECIPIENT_SOL = "So11111111111111111111111111111111111111112"


async def execute_svm_sell(context_message: Message, user_id: int, scan_data: dict, percentage: float):
    """
    Execute sell transaction for SVM (Solana) tokens.
    Uses the SVM transaction helpers for Solana-specific transaction flow.
    Matches EVM sell messaging format.

    Returns:
        bool: True if at least one sell transaction succeeded, False otherwise
    """
    try:
        chain = scan_data['chain']
        token_address = scan_data['ca']
        token_decimals = scan_data.get('decimals', 9)
        
        # Get gas (priority fee) and slippage settings
        gas_price = scan_data.get('gas_price')
        slippage = scan_data.get('slippage')
        
        if not gas_price:
            await context_message.reply("Priority fee not set.")
            return False

        if not slippage:
            await context_message.reply("Slippage not set.")
            return False
        
        slippage_bps = int(float(slippage) * 100)
        # bribeFees must be at least 1000000 lamports (0.001 SOL) for Private routes
        bribe_fees_raw = sol_to_lamports(float(gas_price))
        bribe_fees = str(max(bribe_fees_raw, 1000000))
        
        # Get active wallets with token balance
        wallets = await db_handler.get_wallets_by_user(user_id, chain)
        active_wallets = []
        skipped_wallets = []
        
        for wallet in wallets:
            if not wallet.get('is_active'):
                continue
            try:
                balance_response = await svm_get_token_balance(_mc(), wallet['address'], token_address, chain)
                if balance_response.get('result'):
                    balance_raw = balance_response['result'].get('balance', 0)
                    if isinstance(balance_raw, str) and balance_raw.startswith('0x'):
                        token_balance = int(balance_raw, 16)
                    else:
                        token_balance = int(balance_raw) if balance_raw else 0
                    if token_balance > 0:
                        active_wallets.append({
                            'wallet': wallet,
                            'token_balance': token_balance
                        })
                    else:
                        addr = wallet['address']
                        skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: No token balance")
                else:
                    addr = wallet['address']
                    skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: Failed to fetch token balance")
            except Exception as e:
                addr = wallet['address']
                skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: {str(e)}")
        
        if not active_wallets:
            error_msg = "No active wallets with token balance."
            if skipped_wallets:
                error_msg += "\n" + "\n".join(skipped_wallets)
            await context_message.reply(error_msg)
            return False
        
        # --- Snapshot balances BEFORE sell ---
        wallet_original_index = {w['address']: i for i, w in enumerate(wallets)}
        
        wallet_balances_before = []
        for idx, wallet_info in enumerate(active_wallets):
            wallet = wallet_info['wallet']
            try:
                sol_resp = await svm_get_wallet_balance(_mc(), wallet['address'], chain)
                sol_balance = 0
                if sol_resp.get('result'):
                    bal_raw = sol_resp['result'].get('balance', 0)
                    sol_balance = int(bal_raw, 16) if isinstance(bal_raw, str) and bal_raw.startswith('0x') else int(bal_raw or 0)
                
                original_idx = wallet_original_index.get(wallet['address'], idx)
                wallet_balances_before.append({
                    'index': original_idx,
                    'address': wallet['address'],
                    'sol_balance': lamports_to_sol(sol_balance),
                    'token_balance': wallet_info['token_balance'] / (10 ** token_decimals)
                })
            except Exception as e:
                logging.warning(f"Failed to get balance before for {wallet['address'][:10]}...: {e}")
                original_idx = wallet_original_index.get(wallet['address'], idx)
                wallet_balances_before.append({
                    'index': original_idx,
                    'address': wallet['address'],
                    'sol_balance': 0,
                    'token_balance': wallet_info['token_balance'] / (10 ** token_decimals)
                })
        
        # Send initial message
        initial_message = await context_message.reply(
            f"◆ <b>Submitting sell</b>\n\n"
            f"Selling: {percentage}% of balance\n"
            f"Token: <code>{token_address[:10]}...{token_address[-8:]}</code>\n"
            f"Wallets: {len(active_wallets)}\n\n"
            f"◷ Processing...",
            parse_mode='HTML'
        )
        
        # Build wallet list and amounts for batch sell
        wallets_for_batch = []
        wallet_amounts = {}
        error_messages = []
        
        for idx, wallet_info in enumerate(active_wallets):
            wallet = wallet_info['wallet']
            token_balance = wallet_info['token_balance']
            
            # Calculate amount to sell based on percentage
            if percentage >= 100:
                amount_to_sell = token_balance
            else:
                amount_to_sell = int(token_balance * percentage / 100)
            
            amount_to_sell = min(amount_to_sell, token_balance)
            
            if amount_to_sell <= 0:
                error_messages.append(f"W{idx+1} ({wallet['address'][:6]}...): Calculated sell amount is 0")
                continue
            
            wallets_for_batch.append(wallet)
            wallet_amounts[wallet['address']] = str(amount_to_sell)
        
        if not wallets_for_batch:
            await initial_message.edit_text(
                f"✕ <b>No wallets to sell</b>\n\nAll wallets have 0 sell amount.",
                parse_mode='HTML'
            )
            return False
        
        # Execute batch sell (parallel)
        batch_result = await svm_batch_execute_sell(
            chainworks_client=_mc(),
            wallets=wallets_for_batch,
            token_address=token_address,
            amount="0",  # Not used when wallet_amounts provided
            wallet_amounts=wallet_amounts,
            slippage_bps=slippage_bps,
            prio_fees="0",
            bribe_fees=bribe_fees,
            fee_recipient=FEE_RECIPIENT_SOL,
            fee_bps=0,
            send_route="Antimev",
            chain=chain
        )
        
        batch_results = batch_result.get('results', [])
        tx_log_ids = batch_result.get('transaction_log_ids', [])
        success_count = 0
        successful_wallet_indices = []
        tx_log_id_to_result_idx = {}
        
        # Convert batch results to format expected by rest of code
        results = []
        for idx, r in enumerate(batch_results):
            wallet = wallets_for_batch[idx] if idx < len(wallets_for_batch) else {}
            results.append({
                'wallet': wallet,
                'index': idx,
                'success': r.get('success', False),
                'signature': r.get('signature', ''),
                'transactionLogId': r.get('transactionLogId', ''),
                'error': r.get('error', ''),
                'confirmed': False
            })
            
            if r.get('success'):
                success_count += 1
                successful_wallet_indices.append(idx)
                tx_log_id = r.get('transactionLogId', '')
                if tx_log_id:
                    tx_log_id_to_result_idx[tx_log_id] = idx
                logging.info(f"SVM Sell success for wallet {wallet.get('address', '')[:10]}... - Sig: {r.get('signature', 'N/A')[:20]}...")
            else:
                error = r.get('error', 'Unknown error')
                error_messages.append(f"W{idx+1} ({wallet.get('address', '')[:6]}...): {error}")
        
        if not batch_result.get('success') and success_count == 0:
            batch_error = batch_result.get('error', {})
            if isinstance(batch_error, dict):
                batch_error = batch_error.get('message', 'Batch sell failed')
            error_messages.append(f"Batch sell failed: {batch_error}")
        
        # Wait for transaction confirmations
        if success_count > 0 and tx_log_ids:
            await initial_message.edit_text(
                f"◷ <b>Mining sells</b>\n\n"
                f"Selling: {percentage}% of balance\n"
                f"Submitted: {len(tx_log_ids)}\n\n"
                f"◷ Processing...",
                parse_mode='HTML'
            )
            
            confirmation_results = await wait_for_svm_transaction_completion(
                chainworks_client=_mc(),
                transaction_log_ids=tx_log_ids,
                timeout=60
            )
            
            confirmed_count = 0
            tracking_error_count = 0
            for tx_log_id, conf_result in confirmation_results.items():
                is_confirmed = conf_result.get('success', False)
                status = conf_result.get('status', '')
                error_msg = conf_result.get('error', '')
                
                is_tracking_error = (
                    status in ['error', 'timedout', 'timeout'] and
                    ('tracking' in str(error_msg).lower() or 'timeout' in str(error_msg).lower())
                )
                
                if is_confirmed:
                    confirmed_count += 1
                elif is_tracking_error:
                    tracking_error_count += 1
                    is_confirmed = True
                    
                if tx_log_id in tx_log_id_to_result_idx:
                    result_idx = tx_log_id_to_result_idx[tx_log_id]
                    results[result_idx]['confirmed'] = is_confirmed
                    results[result_idx]['tracking_error'] = is_tracking_error
                    if not is_confirmed:
                        wallet_addr = results[result_idx]['wallet']['address']
                        error_detail = conf_result.get('error', 'Transaction not confirmed on-chain')
                        tx_sig = results[result_idx].get('signature', '')
                        tx_link = f"<a href='{EXPLORER_TX_LINKS.get(chain, 'https://solscan.io/tx/')}{tx_sig}'>tx</a>" if tx_sig else ""
                        error_messages.append(f"W{results[result_idx]['index']+1} ({wallet_addr[:6]}...): {error_detail} {tx_link}")
            
            confirmed_count += tracking_error_count
            if tracking_error_count > 0:
                logging.info(f"   ⚠️ {tracking_error_count} transaction(s) had tracking errors but were submitted - checking balances")
            
            logging.info(f"SVM Sell confirmation: {confirmed_count}/{len(tx_log_ids)} confirmed")
        else:
            confirmed_count = 0
        
        # --- Get balances AFTER and generate report ---
        if confirmed_count > 0:
            await initial_message.edit_text(
                f"● <b>Mined</b>\n\n"
                f"{confirmed_count}/{len(active_wallets)} confirmed\n"
                f"Checking balances...",
                parse_mode='HTML'
            )
            
            await asyncio.sleep(0.4)
            
            native_price = await get_native_price(chain, _mc())
            
            # Get total supply for percentage calculations
            total_supply = 0
            current_mcap = 0.0
            current_price_usd = 0.0
            try:
                token_report = await svm_get_token_report(_mc(), token_address, chain)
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
            total_sol_received = 0
            total_tokens_sold = 0
            
            for item in results:
                if not item.get('success') or not item.get('confirmed', False):
                    continue
                
                wallet = item['wallet']
                idx = item['index']
                before = next((b for b in wallet_balances_before if b['address'] == wallet['address']), None)
                if not before:
                    continue
                
                try:
                    sol_resp = await svm_get_wallet_balance(_mc(), wallet['address'], chain)
                    sol_balance_after = 0
                    if sol_resp.get('result'):
                        bal_raw = sol_resp['result'].get('balance', 0)
                        sol_balance_after = int(bal_raw, 16) if isinstance(bal_raw, str) and bal_raw.startswith('0x') else int(bal_raw or 0)
                    sol_balance_after = lamports_to_sol(sol_balance_after)
                    
                    token_resp = await svm_get_token_balance(_mc(), wallet['address'], token_address, chain)
                    token_balance_after = 0
                    if token_resp.get('result'):
                        tok_raw = token_resp['result'].get('balance', 0)
                        token_balance_after = int(tok_raw, 16) if isinstance(tok_raw, str) and tok_raw.startswith('0x') else int(tok_raw or 0)
                    token_balance_after = token_balance_after / (10 ** token_decimals)
                    
                    sol_received = sol_balance_after - before['sol_balance']
                    tokens_sold = before['token_balance'] - token_balance_after
                    
                    if tokens_sold > 0:
                        total_sol_received += sol_received
                        total_tokens_sold += tokens_sold
                        
                        pct_sold = (tokens_sold / total_supply * 100) if total_supply > 0 else 0
                        pct_str = f"{pct_sold:.4f}%" if pct_sold < 1 else f"{pct_sold:.3f}%"
                        
                        dollar_received = sol_received * native_price if native_price else 0
                        wallet_dollar_value = sol_balance_after * native_price if native_price else 0
                        
                        tx_sig = item.get('signature', '')
                        tx_link = f"<a href='{EXPLORER_TX_LINKS.get(chain, 'https://solscan.io/tx/')}{tx_sig}'>tx</a>" if tx_sig else ""
                        
                        wallet_reports.append(
                            f"<b>W{before['index']+1}:</b> +{sol_received:.4f} SOL (${dollar_received:.2f}) ← {pct_str} {tx_link}\n"
                            f"      ∎ {sol_balance_after:.4f} SOL (${wallet_dollar_value:.2f})"
                        )
                        
                        tx_hash = item.get('signature', '')
                        
                        # Validation: Prevent astronomical amounts
                        MAX_REASONABLE_NATIVE = 1000000
                        MAX_REASONABLE_USD = 10000000
                        if (sol_received > MAX_REASONABLE_NATIVE or
                                dollar_received > MAX_REASONABLE_USD or
                                (native_price and native_price <= 0)):
                            logging.error(
                                f"Suspicious SVM sell transaction - User: {user_id}, "
                                f"Native: {sol_received}, USD: {dollar_received}, Price: {native_price}"
                            )
                        else:
                            await db_handler.insert_transaction(
                                user_id=user_id,
                                chain=chain,
                                tx_type='sell',
                                token=token_address,
                                native_amount=float(sol_received),
                                dollar_amount=float(dollar_received),
                                token_amount=float(tokens_sold),
                                transaction_hash=tx_hash
                            )
                            logging.info(f"Recorded SVM sell transaction: {tokens_sold:.4f} tokens -> {sol_received:.4f} SOL")
                except Exception as e:
                    logging.warning(f"Failed to get balance after for {wallet['address'][:10]}...: {e}")
            
            total_dollar_received = total_sol_received * native_price if native_price else 0
            total_pct_sold = (total_tokens_sold / total_supply * 100) if total_supply > 0 else 0
            total_pct_str = f"{total_pct_sold:.4f}%" if total_pct_sold < 1 else f"{total_pct_sold:.3f}%"
            
            final_message = f"● <b>Sell Complete</b>\n\n"
            final_message += f"{confirmed_count}/{len(active_wallets)} wallets\n\n"
            final_message += "<b><u>Details:</u></b>\n"
            final_message += "\n".join(wallet_reports) if wallet_reports else "No balance changes detected\n"
            final_message += f"\n\n∎ <b>Total:</b> +{total_sol_received:.4f} SOL (${total_dollar_received:.2f}) ← {total_pct_str}"
            
            if error_messages:
                final_message += "\n\n✕ <b>Errors:</b>\n" + "\n".join(error_messages)

            from core.trading.common import build_position_summary
            position_summary = await build_position_summary(
                user_id, chain, token_address,
                current_mcap, current_price_usd, native_price, is_sell=True
            )
            final_message += position_summary

            await initial_message.edit_text(final_message, parse_mode='HTML', disable_web_page_preview=True)

            return True
        else:
            await initial_message.edit_text(
                f"✕ <b>All Solana sells failed</b>\n\n"
                f"<b>Errors:</b>\n" + "\n".join(error_messages),
                parse_mode='HTML'
            )
            return False
            
    except Exception as e:
        traceback.print_exc()
        await context_message.reply("Solana sell error. Retry.")
        return False
