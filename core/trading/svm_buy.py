"""
SVM (Solana) buy execution logic.
Handles the entire flow for buying a token on Solana chains.
"""

import asyncio
import logging
import traceback

from aiogram.types import Message

from config import CHAIN_NATIVE_SYMBOL, EXPLORER_TX_LINKS, PUBLIC_PRIVATE_MAP
from db import db_handler
from core.trading.common import record_buy_transaction
from core.tx.svm import (
    execute_buy as svm_execute_buy,
    batch_execute_buy as svm_batch_execute_buy,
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


def parse_svm_balance(balance_raw) -> int:
    """
    Parse SVM balance from various formats (hex string or decimal).
    
    Returns:
        int: Balance in lamports/smallest unit
    """
    if isinstance(balance_raw, str) and balance_raw.startswith('0x'):
        return int(balance_raw, 16)
    return int(balance_raw) if balance_raw else 0


async def filter_svm_wallets_by_balance(
    wallets: list,
    amount_in_lamports: int,
    gas_price: float,
    chain: str
) -> tuple[list, list]:
    """
    Filter SVM wallets that have sufficient SOL balance for the transaction.
    Uses parallel fetching for faster balance checks.
    
    Returns:
        tuple: (active_wallets, skipped_wallets_messages)
    """
    active_wallets, skipped_wallets = [], []
    fee_buffer = float(gas_price) + 0.002  # priority fee + base tx fee buffer
    required_lamports = amount_in_lamports + sol_to_lamports(fee_buffer)
    required_sol = lamports_to_sol(required_lamports)
    
    # Filter to only active wallets first
    candidate_wallets = [w for w in wallets if w.get('is_active')]
    if not candidate_wallets:
        return active_wallets, skipped_wallets
    
    # Fetch all balances in parallel
    async def fetch_balance(wallet):
        addr = wallet['address']
        try:
            balance_response = await svm_get_wallet_balance(_mc(), addr, chain)
            if balance_response.get('success') and balance_response.get('result'):
                balance_lamports = parse_svm_balance(balance_response['result'].get('balance', 0))
                return wallet, balance_lamports, None
            else:
                return wallet, None, "Failed to fetch balance"
        except Exception as e:
            return wallet, None, str(e)
    
    results = await asyncio.gather(*[fetch_balance(w) for w in candidate_wallets])
    
    for wallet, balance_lamports, error in results:
        addr = wallet['address']
        if error:
            skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: {error}")
        elif balance_lamports >= required_lamports:
            active_wallets.append(dict(wallet))  # Convert Record to dict for mutability
            logging.debug(f"SVM wallet {addr[:8]}... passed: {lamports_to_sol(balance_lamports):.4f} SOL")
        else:
            balance_sol = lamports_to_sol(balance_lamports)
            skipped_wallets.append(
                f"Wallet {addr[:6]}...{addr[-4:]}: Insufficient ({balance_sol:.4f} SOL, need {required_sol:.4f})"
            )
    
    logging.info(f"SVM balance check: {len(active_wallets)} passed, {len(skipped_wallets)} skipped")
    return active_wallets, skipped_wallets


async def execute_single_svm_buy(
    wallet: dict,
    token_address: str,
    amount_in_lamports: int,
    slippage_bps: int,
    bribe_fees: str,
    chain: str
) -> dict:
    """
    Execute a single SVM buy transaction for one wallet.
    
    Returns:
        dict: Result with success status, signature, and any errors
    """
    try:
        result = await svm_execute_buy(
            chainworks_client=_mc(),
            wallet_address=wallet['address'],
            private_key=wallet['private_key'],
            token_address=token_address,
            amount=str(amount_in_lamports),
            slippage_bps=slippage_bps,
            prio_fees="0",
            bribe_fees=bribe_fees,
            fee_recipient=FEE_RECIPIENT_SOL,
            fee_bps=0,
            chain=chain
        )
        return result
    except Exception as e:
        return {'success': False, 'error': str(e)}


async def wait_for_svm_confirmation(result: dict, wallet_address: str) -> bool:
    """
    Wait for SVM transaction confirmation.
    
    Returns:
        bool: True if confirmed or submitted successfully
    """
    tx_log_id = result.get('transactionLogId', '')
    
    if not tx_log_id:
        return True
    
    try:
        confirmation_results = await wait_for_svm_transaction_completion(
            chainworks_client=_mc(),
            transaction_log_ids=[tx_log_id],
            timeout=60
        )
        confirmation = confirmation_results.get(tx_log_id, {})
        
        if confirmation.get('success'):
            logging.info(f"SVM tx confirmed for {wallet_address[:10]}...")
        else:
            logging.warning(f"SVM tx confirmation timeout for {wallet_address[:10]}... - may still confirm")
        
        return True
    except Exception as e:
        logging.warning(f"SVM confirmation error for {wallet_address[:10]}...: {e}")
        return True


def build_svm_buy_report(
    success_count: int,
    total_wallets: int,
    amount: float,
    token_address: str,
    results: list,
    active_wallets: list,
    error_messages: list,
    wallet_reports: list = None,
    total_sol_spent: float = 0,
    total_tokens_received: float = 0,
    total_dollar_amount: float = 0,
    supply_percentage: float = 0,
    chain: str = 'solana'
) -> str:
    """
    Build the final SVM buy report message (matching EVM format).
    """
    message = (
        f"● <b>Buy Complete</b>\n\n"
        f"{success_count}/{total_wallets} wallets\n\n"
    )

    if wallet_reports:
        message += "<b><u>Details:</u></b>\n" + "\n".join(wallet_reports) + "\n\n"
        if supply_percentage > 1:
            pct_str = f"{supply_percentage:.3f}%"
        elif supply_percentage > 0:
            pct_str = f"{supply_percentage:.4f}%"
        else:
            pct_str = "0%"
        message += f"∎ <b>Total:</b> -{total_sol_spent:.4f} SOL (${total_dollar_amount:.2f}) → +{total_tokens_received:.2f} tokens ({pct_str} supply)\n"
    else:
        tx_links = [
            f"W{idx+1}: <a href='{EXPLORER_TX_LINKS.get(chain, 'https://solscan.io/tx/')}{r['signature']}'>tx</a>"
            for idx, r in enumerate(results)
            if r.get('success') and r.get('signature')
        ]
        message += f"Amount per wallet: {amount:.4f} SOL\n"
        message += f"Token: <code>{token_address[:20]}...{token_address[-8:]}</code>\n\n"
        if tx_links:
            message += "<b>Transactions:</b>\n" + "\n".join(tx_links) + "\n"

    if error_messages:
        message += "\n✕ <b>Errors:</b>\n" + "\n".join(error_messages)

    return message


async def execute_svm_buy(context_message: Message, user_id: int, scan_data: dict, amount: float):
    """
    Execute buy transaction for SVM (Solana) tokens.
    
    Returns:
        bool: True if at least one buy transaction was successful
    """
    try:
        # --- 1. Extract parameters ---
        chain = scan_data['chain']
        token_address = scan_data['ca']
        token_decimals = scan_data.get('decimals', 9)
        amount_in_lamports = sol_to_lamports(amount)
        
        logging.info(f"SVM Buy: chain={chain}, user={user_id}, amount={amount} SOL")

        # --- 2. Validate gas and slippage ---
        gas_price = scan_data.get('gas_price')
        slippage = scan_data.get('slippage')
        
        if not gas_price or not slippage:
            await context_message.reply("Priority fee or slippage not set.")
            return False
        
        slippage_bps = int(float(slippage) * 100)
        bribe_fees = str(sol_to_lamports(float(gas_price)))

        # --- 3. Filter wallets by balance ---
        wallets = await db_handler.get_wallets_by_user(user_id, chain)
        active_wallets, skipped_wallets = await filter_svm_wallets_by_balance(
            wallets, amount_in_lamports, float(gas_price), chain
        )

        if not active_wallets:
            error_msg = "No active wallets with sufficient SOL balance."
            if skipped_wallets:
                error_msg += "\n" + "\n".join(skipped_wallets)
            await context_message.reply(error_msg)
            return False

        # --- 4. Snapshot balances BEFORE buy (parallel fetching) ---
        wallet_original_index = {w['address']: i for i, w in enumerate(wallets)}
        
        async def fetch_svm_balances(wallet, idx):
            try:
                sol_resp, token_resp = await asyncio.gather(
                    svm_get_wallet_balance(_mc(), wallet['address'], chain),
                    svm_get_token_balance(_mc(), wallet['address'], token_address, chain)
                )
                
                sol_balance = 0
                if sol_resp.get('result'):
                    bal_raw = sol_resp['result'].get('balance', 0)
                    sol_balance = int(bal_raw, 16) if isinstance(bal_raw, str) and bal_raw.startswith('0x') else int(bal_raw or 0)
                
                token_balance = 0
                if token_resp.get('result'):
                    tok_raw = token_resp['result'].get('balance', 0)
                    token_balance = int(tok_raw, 16) if isinstance(tok_raw, str) and tok_raw.startswith('0x') else int(tok_raw or 0)
                
                original_idx = wallet_original_index.get(wallet['address'], idx)
                return {
                    'index': original_idx,
                    'address': wallet['address'],
                    'sol_balance': lamports_to_sol(sol_balance),
                    'token_balance': token_balance / (10 ** token_decimals)
                }
            except Exception as e:
                logging.warning(f"Failed to get balance before for {wallet['address'][:10]}...: {e}")
                original_idx = wallet_original_index.get(wallet['address'], idx)
                return {
                    'index': original_idx,
                    'address': wallet['address'],
                    'sol_balance': 0,
                    'token_balance': 0
                }
        
        wallet_balances_before = await asyncio.gather(*[
            fetch_svm_balances(wallet, idx) for idx, wallet in enumerate(active_wallets)
        ])

        # --- 5. Send initial message ---
        initial_message = await context_message.reply(
            f"◆ <b>Submitting buy</b>\n\n"
            f"∎ {amount:.4f} SOL\n"
            f"◎ <code>{token_address}</code>\n"
            f"◈ {len(active_wallets)} wallets\n\n"
            f"◷ Processing...",
            parse_mode='HTML'
        )

        # --- 6. Execute batch buy (parallel) ---
        batch_result = await svm_batch_execute_buy(
            chainworks_client=_mc(),
            wallets=active_wallets,
            token_address=token_address,
            amount=str(amount_in_lamports),
            slippage_bps=slippage_bps,
            prio_fees="0",
            bribe_fees=bribe_fees,
            fee_recipient=FEE_RECIPIENT_SOL,
            fee_bps=0,
            send_route="Antimev",
            chain=chain
        )
        
        results = batch_result.get('results', [])
        error_messages = []
        success_count = 0
        successful_wallets = []
        
        if batch_result.get('success'):
            tx_log_ids = batch_result.get('transaction_log_ids', [])
            await initial_message.edit_text(
                f"● <b>Submitted</b>\n\n"
                f"◷ Mining {len(tx_log_ids)} txs...",
                parse_mode='HTML'
            )
            
            if tx_log_ids:
                confirmation_results = await wait_for_svm_transaction_completion(
                    chainworks_client=_mc(),
                    transaction_log_ids=tx_log_ids,
                    timeout=60
                )
                
                for idx, r in enumerate(results):
                    if r.get('success'):
                        tx_log_id = r.get('transactionLogId', '')
                        confirmation = confirmation_results.get(tx_log_id, {})
                        
                        tx_sig = r.get('signature', '')
                        tx_link = f"<a href='{EXPLORER_TX_LINKS.get(chain, 'https://solscan.io/tx/')}{tx_sig}'>tx</a>" if tx_sig else ""
                        
                        if confirmation:
                            if confirmation.get('success'):
                                success_count += 1
                                successful_wallets.append(active_wallets[idx] if idx < len(active_wallets) else None)
                                logging.info(f"SVM Buy confirmed: {r.get('wallet', '')[:10]}... - Sig: {tx_sig[:20]}...")
                            else:
                                error = confirmation.get('error', 'Transaction failed')
                                status = confirmation.get('status', '')
                                
                                is_tracking_error = (
                                    status in ['error', 'timedout', 'timeout'] and
                                    ('tracking' in str(error).lower() or 'timeout' in str(error).lower())
                                ) or 'tracking' in str(error).lower() or (
                                    status == 'failed' and not error
                                )
                                
                                if is_tracking_error and tx_sig:
                                    success_count += 1
                                    wallet_to_add = active_wallets[idx] if idx < len(active_wallets) else None
                                    if wallet_to_add:
                                        wallet_to_add['_tracking_error'] = True
                                    successful_wallets.append(wallet_to_add)
                                    logging.info(f"SVM Buy tracking error but tx submitted: {r.get('wallet', '')[:10]}...")
                                else:
                                    wallet_addr = r.get('wallet', 'Unknown')[:6]
                                    error_messages.append(f"W{idx+1} ({wallet_addr}...): {error} {tx_link}")
                                    logging.warning(f"SVM Buy failed confirmation: {r.get('wallet', '')[:10]}... - {error}")
                        elif tx_sig:
                            success_count += 1
                            successful_wallets.append(active_wallets[idx] if idx < len(active_wallets) else None)
                            logging.info(f"SVM Buy sent (no confirmation): {r.get('wallet', '')[:10]}... - Sig: {tx_sig[:20]}...")
                        else:
                            error_messages.append(f"W{idx+1}: No confirmation or signature")
                            logging.warning(f"SVM Buy unknown status: {r.get('wallet', '')[:10]}...")
                    else:
                        error = r.get('error', 'Unknown error')
                        wallet_addr = r.get('wallet', 'Unknown')[:6]
                        error_messages.append(f"W{idx+1} ({wallet_addr}...): {error}")
                        logging.warning(f"SVM Buy failed: {r.get('wallet', '')[:10]}... - {error}")
            else:
                for idx, r in enumerate(results):
                    if r.get('success'):
                        success_count += 1
                        successful_wallets.append(active_wallets[idx] if idx < len(active_wallets) else None)
                    else:
                        error = r.get('error', 'Unknown error')
                        wallet_addr = r.get('wallet', 'Unknown')[:6]
                        error_messages.append(f"W{idx+1} ({wallet_addr}...): {error}")
        else:
            for idx, r in enumerate(results):
                if r.get('success'):
                    success_count += 1
                    successful_wallets.append(active_wallets[idx] if idx < len(active_wallets) else None)
                else:
                    error = r.get('error', 'Unknown error')
                    wallet_addr = r.get('wallet', 'Unknown')[:6]
                    error_messages.append(f"W{idx+1} ({wallet_addr}...): {error}")

        # --- 7. Get balances AFTER and generate report (EVM-style) ---
        if success_count > 0:
            await initial_message.edit_text(
                f"◷ <b>Mined</b>\n\n"
                f"● {success_count}/{len(active_wallets)}\n\n"
                f"Checking balances...",
                parse_mode='HTML'
            )
            
            native_price = await get_native_price(chain, _mc())
            
            token_report = await svm_get_token_report(_mc(), token_address, chain)
            result = token_report['result']
            current_mcap = float(result.get('marketCapUSD', 0) or 0)
            current_price_usd = float(result.get('priceUSD', 0) or 0)
            total_supply_raw = result['totalSupply']
            if isinstance(total_supply_raw, str) and total_supply_raw.startswith('0x'):
                total_supply = int(total_supply_raw, 16) / (10 ** token_decimals)
            else:
                total_supply = float(total_supply_raw) / (10 ** token_decimals)
            
            wallet_reports = []
            total_sol_spent = 0
            total_tokens_received = 0
            
            wallets_to_check = []
            for idx, wallet in enumerate(active_wallets):
                if wallet not in successful_wallets:
                    continue
                before = next((b for b in wallet_balances_before if b['address'] == wallet['address']), None)
                if before:
                    wallets_to_check.append((idx, wallet, before))
            
            async def fetch_after_balances(wallet_addr):
                try:
                    sol_resp, token_resp = await asyncio.gather(
                        svm_get_wallet_balance(_mc(), wallet_addr, chain),
                        svm_get_token_balance(_mc(), wallet_addr, token_address, chain)
                    )
                    sol_balance = 0
                    if sol_resp.get('result'):
                        bal_raw = sol_resp['result'].get('balance', 0)
                        sol_balance = int(bal_raw, 16) if isinstance(bal_raw, str) and bal_raw.startswith('0x') else int(bal_raw or 0)
                    
                    token_balance = 0
                    if token_resp.get('result'):
                        tok_raw = token_resp['result'].get('balance', 0)
                        token_balance = int(tok_raw, 16) if isinstance(tok_raw, str) and tok_raw.startswith('0x') else int(tok_raw or 0)
                    
                    return lamports_to_sol(sol_balance), token_balance / (10 ** token_decimals), None
                except Exception as e:
                    return None, None, str(e)
            
            balance_results = await asyncio.gather(*[
                fetch_after_balances(wallet['address']) for _, wallet, _ in wallets_to_check
            ])
            
            # Check which wallets need retry (stale RPC)
            wallets_needing_retry = []
            for i, (idx, wallet, before) in enumerate(wallets_to_check):
                sol_after, token_after, error = balance_results[i]
                if error:
                    continue
                sol_spent = before['sol_balance'] - sol_after
                tokens_received = token_after - before['token_balance']
                if sol_spent <= 0 or tokens_received <= 0:
                    wallets_needing_retry.append(i)
            
            if wallets_needing_retry:
                await asyncio.sleep(0.5)
                retry_results = await asyncio.gather(*[
                    fetch_after_balances(wallets_to_check[i][1]['address']) for i in wallets_needing_retry
                ])
                for j, i in enumerate(wallets_needing_retry):
                    balance_results[i] = retry_results[j]
            
            db_inserts = []
            for i, (idx, wallet, before) in enumerate(wallets_to_check):
                sol_balance_after, token_balance_after, error = balance_results[i]
                if error:
                    logging.warning(f"Failed to get balance after for {wallet['address'][:10]}...: {error}")
                    continue
                
                sol_spent = before['sol_balance'] - sol_balance_after
                tokens_received = token_balance_after - before['token_balance']
                
                if sol_spent > 0 or tokens_received > 0:
                    total_sol_spent += sol_spent
                    total_tokens_received += tokens_received
                    
                    pct_bought = (tokens_received / total_supply * 100) if total_supply > 0 else 0
                    pct_str = f"{pct_bought:.4f}%" if pct_bought < 1 else f"{pct_bought:.3f}%"
                    
                    dollar_spent = sol_spent * native_price if native_price else 0
                    wallet_dollar_value = sol_balance_after * native_price if native_price else 0
                    
                    result = results[idx] if idx < len(results) else {}
                    tx_sig = result.get('signature', '')
                    tx_link = f"<a href='{EXPLORER_TX_LINKS.get(chain, 'https://solscan.io/tx/')}{tx_sig}'>tx</a>" if tx_sig else ""
                    
                    wallet_reports.append(
                        f"<b>W{before['index']+1}:</b> -{sol_spent:.4f} SOL (${dollar_spent:.2f}) → {pct_str} {tx_link}\n"
                        f"      ∎ {sol_balance_after:.4f} SOL (${wallet_dollar_value:.2f})"
                    )
                    
                    db_inserts.append(record_buy_transaction(
                        user_id=user_id,
                        chain=chain,
                        token_address=token_address,
                        native_spent=float(sol_spent),
                        tokens_received=float(tokens_received),
                        native_price=native_price,
                        transaction_hash=tx_sig
                    ))
                else:
                    result = results[idx] if idx < len(results) else {}
                    tx_sig = result.get('signature', '')
                    tx_link = f"<a href='{EXPLORER_TX_LINKS.get(chain, 'https://solscan.io/tx/')}{tx_sig}'>tx</a>" if tx_sig else ""
                    error_messages.append(f"W{before['index']+1} ({wallet['address'][:6]}...): Tx failed (no balance change) {tx_link}")
                    success_count -= 1
                    logging.warning(f"SVM Buy failed on-chain: {wallet['address'][:10]}... - no balance change")
            
            if db_inserts:
                await asyncio.gather(*db_inserts)
            
            total_dollar_amount = total_sol_spent * native_price if native_price else 0
            supply_percentage = (total_tokens_received / total_supply * 100) if total_supply > 0 else 0
            
            final_message = build_svm_buy_report(
                success_count, len(active_wallets), amount,
                token_address, results, active_wallets, error_messages,
                wallet_reports, total_sol_spent, total_tokens_received, total_dollar_amount,
                supply_percentage, chain
            )

            # Append position summary (mcap, avg entry, PnL)
            from core.trading.common import build_position_summary
            position_summary = await build_position_summary(
                user_id, chain, token_address,
                current_mcap, current_price_usd, native_price, is_sell=False
            )
            final_message += position_summary

            await initial_message.edit_text(final_message, parse_mode='HTML', disable_web_page_preview=True)
            
            return True
        else:
            await initial_message.edit_text(
                f"✕ <b>All buys failed</b>\n\n"
                f"<b>Errors:</b>\n" + "\n".join(error_messages),
                parse_mode='HTML'
            )
            return False

    except Exception as e:
        traceback.print_exc()
        await context_message.reply("Solana buy error. Retry.")
        return False
