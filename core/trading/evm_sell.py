"""
EVM sell execution logic.
Handles token selling with approval handling, balance checking, and transaction recording.
"""

import asyncio
import logging
import traceback

from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

from config import (
    CHAIN_NATIVE_DECIMALS, CHAIN_NATIVE_SYMBOL,
    PUBLIC_PRIVATE_MAP, FEE_RECIPIENT, EXPLORER_TX_LINKS, SPENDER_ADDRESS
)
from db import db_handler
from core.globals import get_bot
from core.tx.evm import batch_sell_with_private_keys, batch_approve_with_private_keys
from utils.helpers import get_native_price
from core.globals import get_chainworks_client
from core.trading.notifications import create_telegram_notification_callback


def _mc():
    """Lazy accessor for the shared Chainworks engine."""
    return get_chainworks_client()


async def binary_search_sell_amount(
    chain: str,
    wallet_address: str,
    token_address: str,
    token_balance: int,
    target_native_out: int,
    slippage_bps: int,
    tolerance_pct: float = 0.05
) -> int:
    """
    Binary search to find the token amount to sell to achieve target native output.
    Accounts for AMM price impact.
    
    Args:
        chain: Chain identifier
        wallet_address: Wallet address
        token_address: Token contract address
        token_balance: Total token balance available
        target_native_out: Target native token output in wei
        slippage_bps: Slippage in basis points
        tolerance_pct: Acceptable tolerance percentage (default 5%)
    
    Returns:
        int: Token amount to sell, or 0 if no valid amount found
    """
    low = 1
    high = token_balance
    best_amount = 0
    best_output = 0
    max_iterations = 20
    
    for iteration in range(max_iterations):
        if low > high:
            break
            
        mid = (low + high) // 2
        
        try:
            quote = await _mc().get_sell_quote(
                chain=chain,
                wallet=wallet_address,
                token=token_address,
                amount_in=str(mid),
                slippage_bps=slippage_bps
            )
            
            if not quote.get('success') or not quote.get('result'):
                high = mid - 1
                continue
            
            amount_out_raw = quote['result'].get('amountOut', '0')
            if isinstance(amount_out_raw, str) and amount_out_raw.startswith('0x'):
                amount_out = int(amount_out_raw, 16)
            else:
                amount_out = int(amount_out_raw) if amount_out_raw else 0
            
            # Check if we're within tolerance of target
            diff_pct = abs(amount_out - target_native_out) / target_native_out if target_native_out > 0 else 1
            
            if diff_pct <= tolerance_pct:
                return mid
            
            if amount_out < target_native_out:
                # Need to sell more tokens
                low = mid + 1
                if amount_out > best_output:
                    best_amount = mid
                    best_output = amount_out
            else:
                # Selling too many tokens
                high = mid - 1
                best_amount = mid
                best_output = amount_out
                
        except Exception as e:
            logging.warning(f"Binary search quote error at {mid}: {e}")
            high = mid - 1
    
    return best_amount


async def execute_sell_and_record(context_message: Message, user_id: int, scan_data: dict, percentage: float):
    """
    Unified function for executing sell transactions with comprehensive approval handling,
    balance checking, mining confirmation, and transaction recording.

    Returns:
        bool: True if at least one sell transaction succeeded, False otherwise
    """
    try:
        # --- 1. Initial Setup ---
        chain = scan_data['chain']
        token_address = scan_data['ca']
        token_decimals = scan_data.get('decimals', 18)
        
        # Get gas price setting
        gas_price = scan_data.get('gas_price')
        if not gas_price:
            await context_message.reply("Gas not set.")
            return False
        gas = {"maxPriorityFeePerGas": int(float(gas_price) * 10**9)}
        
        try:
            slippage = float(scan_data.get('slippage'))
        except (TypeError, ValueError):
            await context_message.reply("Slippage not set.")
            return False
        
        # --- 2. Retrieve Active Wallets with Token Balance ---
        wallets = await db_handler.get_wallets_by_user(user_id, chain)
        active_wallets = []
        skipped_wallets = []
        for wallet in wallets:
            if not wallet.get('is_active'):
                continue
            try:
                token_balance_response = await _mc().get_token_balance(wallet['address'], token_address, chain)
                token_balance = token_balance_response['result']['balance']
                if token_balance and int(token_balance, 16) > 0:
                    active_wallets.append({
                        'wallet': wallet,
                        'token_balance': int(token_balance, 16)
                    })
                else:
                    addr = wallet['address']
                    skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: No token balance")
            except Exception as e:
                addr = wallet['address']
                skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: {str(e)}")
        
        if not active_wallets:
            error_msg = "No active wallets with token balance."
            if skipped_wallets:
                error_msg += "\n" + "\n".join(skipped_wallets)
            await context_message.reply(error_msg)
            return False
        
        # --- 3. Check Approvals Before Selling ---
        approved_wallets = []
        wallets_needing_approval = []
        
        for wallet_info in active_wallets:
            wallet = wallet_info['wallet']
            approvals = await db_handler.get_token_approvals(chain, token_address, wallet['address'])
            has_approval = any(approval['status'] == "approved" for approval in approvals)
            
            if has_approval:
                approved_wallets.append(wallet_info)
            else:
                wallets_needing_approval.append(wallet_info)
        
        # --- 4. Handle Approvals if Needed ---
        if wallets_needing_approval:
            wallets_for_approval = [w['wallet'] for w in wallets_needing_approval]
            required_approvals = [{'spender': SPENDER_ADDRESS[chain], 'token': token_address}]
            
            bot_instance = get_bot()
            telegram_callback = await create_telegram_notification_callback(
                bot_instance.send_message
            )
            
            user_data = {
                'user_id': user_id,
                'chat_id': context_message.chat.id,
                'request_metadata': {
                    'operation': 'approve',
                    'chain': chain,
                    'wallet': wallets_needing_approval[0]['wallet']['address'] if wallets_needing_approval else 'Multiple',
                    'token_address': token_address,
                    'approval': required_approvals[0]
                }
            }
            
            approval_results = await batch_approve_with_private_keys(
                chainworks_client=_mc(),
                wallets=wallets_for_approval,
                chain=chain,
                required_approvals=required_approvals,
                gas=gas,
                send_route=PUBLIC_PRIVATE_MAP[chain],
                telegram_callback=None,
                user_data=user_data
            )
            
            # Handle response structure
            if approval_results.get('success') is False:
                result_list = approval_results.get('partialResult', [])
            else:
                result_list = approval_results.get('result', [])
            
            # Extract transaction log IDs to wait for mining
            approval_tx_log_ids = []
            if isinstance(result_list, dict):
                sent_txs = result_list.get('sentTransactions', [])
                for tx in sent_txs:
                    if isinstance(tx, dict) and tx.get('transactionLogId'):
                        approval_tx_log_ids.append(tx['transactionLogId'])
            elif isinstance(result_list, list):
                for result in result_list:
                    if isinstance(result, dict):
                        sent_txs = result.get('sentTransactions', [])
                        for tx in sent_txs:
                            if isinstance(tx, dict) and tx.get('transactionLogId'):
                                approval_tx_log_ids.append(tx['transactionLogId'])
            
            # Wait for approvals to be mined
            if approval_tx_log_ids:
                logging.info(f"⏳ Waiting for {len(approval_tx_log_ids)} approval transaction(s) to be mined...")
                await context_message.reply("◷ Waiting for approval to confirm...")
                mining_results = await _mc().wait_for_transactions_completion(approval_tx_log_ids, timeout=60)
                
                all_mined = all(
                    r.get('status') == 'succeeded' or r.get('success') == True
                    for r in mining_results.values()
                )
                if not all_mined:
                    failed = [tid for tid, r in mining_results.items() if r.get('status') != 'succeeded']
                    logging.warning(f"⚠️ Some approvals may not have mined: {failed}")
                else:
                    logging.info(f"✅ All approval transactions mined successfully")
            
            # Process each wallet's approval result
            for idx, wallet in enumerate(wallets_for_approval):
                result = result_list[idx] if idx < len(result_list) else None
                
                approval_successful = False
                tx_hash = None
                
                if result:
                    sent_txs = result.get('sentTransactions', [])
                    if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                        if isinstance(sent_txs[0], dict):
                            tx_hash = sent_txs[0].get('transactionHash')
                    
                    if not tx_hash:
                        tx_hash = result.get('hash') or result.get('transactionHash')
                    
                    if tx_hash:
                        approval_successful = True
                    elif result.get('success') or not result.get('error'):
                        approval_successful = True
                
                if approval_successful:
                    for required_approval in required_approvals:
                        await db_handler.insert_approval(
                            user_id=user_id,
                            wallet_id=wallet['wallet_id'],
                            wallet_address=wallet['address'],
                            chain=chain,
                            token_address=required_approval['token'],
                            spender_address=required_approval['spender'],
                            transaction_hash=tx_hash,
                            status="approved"
                        )
                    
                    for w in wallets_needing_approval:
                        if w['wallet']['address'] == wallet['address']:
                            approved_wallets.append(w)
                            break
                else:
                    error_detail = result.get('error', 'Unknown error') if result else 'No result returned'
                    error_msg = f"Approval failed for wallet {wallet['address'][:6]}...{wallet['address'][-4:]}: {error_detail}"
                    skipped_wallets.append(error_msg)
        
        if not approved_wallets:
            await context_message.reply("No wallets with proper approval. Errors:\n" + "\n".join(skipped_wallets))
            return False
        
        # --- 5. Get Fresh Token Balances Before Selling ---
        approved_wallet_addresses = [wallet_info['wallet']['address'] for wallet_info in approved_wallets]
        native_balances_response, token_balances_response = await _mc().batch_get_balances(approved_wallet_addresses, token_address, chain)
        native_balances_before = native_balances_response.get('result', [])
        token_balances_before = token_balances_response.get('result', [])
        
        wallet_original_index = {w['address']: i for i, w in enumerate(wallets)}
        
        wallet_balances_before = []
        for i, (wallet_info, native_bal, token_bal) in enumerate(zip(approved_wallets, native_balances_before, token_balances_before)):
            native_balance = int(native_bal['balance'], 16) / (10 ** CHAIN_NATIVE_DECIMALS[chain])
            token_balance = int(token_bal['balance'], 16) / (10 ** token_decimals)
            original_idx = wallet_original_index.get(wallet_info['wallet']['address'], i)
            wallet_balances_before.append({
                'index': original_idx,
                'address': wallet_info['wallet']['address'],
                'native_balance': native_balance,
                'token_balance': token_balance
            })
        
        # --- 6. Prepare Wallet Data for Batch Sell ---
        wallets_with_amounts = []
        for i, wallet_info in enumerate(approved_wallets):
            wallet = wallet_info['wallet']
            fresh_token_balance_raw = int(token_balances_before[i]['balance'], 16)
            
            if percentage >= 100:
                amount_to_sell = fresh_token_balance_raw
            else:
                amount_to_sell = int(fresh_token_balance_raw * percentage / 100)
            
            amount_to_sell = min(amount_to_sell, fresh_token_balance_raw)
            
            wallets_with_amounts.append({
                'wallet': wallet,
                'amount': str(amount_to_sell)
            })
        
        # --- 7. Execute Batch Sell Transaction ---
        initial_message = await context_message.reply(
            f"◆ <b>Submitting sell</b>\n\n"
            f"Selling: {percentage}% of balance\n"
            f"Token: <code>{token_address[:10]}...{token_address[-8:]}</code>\n"
            f"Wallets: {len(approved_wallets)}\n\n"
            f"◷ Processing...",
            parse_mode='HTML'
        )
        
        bot_instance = get_bot()
        telegram_callback = await create_telegram_notification_callback(
            bot_instance.send_message
        )
        
        total_tokens_to_sell = sum(int(w['amount']) for w in wallets_with_amounts)
        
        user_data = {
            'user_id': user_id,
            'chat_id': context_message.chat.id,
            'request_metadata': {
                'operation': 'sell',
                'chain': chain,
                'wallet': wallets_with_amounts[0]['wallet']['address'] if wallets_with_amounts else 'Multiple',
                'token_address': token_address,
                'token_decimals': token_decimals,
                'amount': str(total_tokens_to_sell),
                'native_received': None
            }
        }
        
        wallet_amounts_map = {w['wallet']['address']: w['amount'] for w in wallets_with_amounts}
        wallets_list = [w['wallet'] for w in wallets_with_amounts]
        
        results = await batch_sell_with_private_keys(
            chainworks_client=_mc(),
            wallets=wallets_list,
            chain=chain,
            token_address=token_address,
            amount=None,
            slippage=slippage,
            gas=gas,
            send_route=PUBLIC_PRIVATE_MAP[chain],
            fee_bps=0,
            fee_recipient=FEE_RECIPIENT,
            telegram_callback=telegram_callback,
            user_data=user_data,
            wallet_amounts=wallet_amounts_map
        )
        
        # --- 8. Check for Approval/Permit Required and Retry ---
        wallet_results = results.get('wallet_results', [])
        all_required_approvals = []
        wallets_needing_approval_retry = []
        wallets_with_permit_data = []
        
        logging.info(f"[SELL] Checking wallet results for approval/permit requirements...")
        
        for wr in wallet_results:
            error_msg = str(wr.get('error', ''))
            req_approvals = wr.get('required_approvals', [])
            permit_data = wr.get('permit_data')
            
            logging.info(f"   Wallet {wr['wallet']['address'][:10]}...: error={error_msg[:50] if error_msg else 'None'}, approvals={len(req_approvals)}, has_permit_data={permit_data is not None}")
            
            if req_approvals and 'Approval required' in error_msg:
                all_required_approvals.extend(req_approvals)
                wallets_needing_approval_retry.append(wr['wallet'])
            
            if permit_data and 'Permit is required' in error_msg:
                wallets_with_permit_data.append({
                    'wallet': wr['wallet'],
                    'permit_data': permit_data
                })
                logging.info(f"   🔑 Permit signing required for wallet {wr['wallet']['address'][:10]}...")
        
        # Handle V3 permit signing and retry
        if wallets_with_permit_data:
            logging.info(f"🔑 Signing permits for {len(wallets_with_permit_data)} wallet(s)...")
            
            await initial_message.edit_text(
                f"⊘ <b>Permit Required (V3)</b>\n\n"
                f"◷ Signing permit...",
                parse_mode='HTML'
            )
            
            for wp in wallets_with_permit_data:
                wallet = wp['wallet']
                pdata = wp['permit_data']
                
                signature = _mc().sign_transaction(
                    pdata['hashToSign'],
                    wallet['private_key']
                )
                
                sig_without_prefix = signature[2:] if signature.startswith('0x') else signature
                permit = pdata['prefix'] + sig_without_prefix
                
                logging.info(f"   ✅ Permit signed for {wallet['address'][:10]}..., permit={permit[:40]}...")
                
                wallet_amount = wallet_amounts_map.get(wallet['address'])
                retry_response = await _mc().get_sell_transaction(
                    chain=chain,
                    wallet=wallet['address'],
                    token=token_address,
                    amount_in=wallet_amount,
                    slippage_bps=int(slippage * 100),
                    fee_bps=0,
                    fee_recipient=FEE_RECIPIENT,
                    send_route=PUBLIC_PRIVATE_MAP[chain],
                    max_fee_per_gas=None,
                    max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas'),
                    deadline_ms=None,
                    permit=permit
                )
                
                if retry_response.get('success'):
                    logging.info(f"   ✅ Retry with permit succeeded!")
                    retry_result = retry_response.get('result', {})
                    retry_txs = retry_result.get('transactions', [])
                    
                    if retry_txs:
                        signed_txs = []
                        for tx in retry_txs:
                            sig = _mc().sign_transaction(tx['transactionHash'], wallet['private_key'])
                            signed_txs.append({
                                'rawTransaction': tx['rawTransaction'],
                                'signature': sig,
                                'routesIds': [r['id'] for r in tx['routes']]
                            })
                        
                        send_response = await _mc().send_signed_transactions(
                            chain=chain,
                            signed_transactions=signed_txs
                        )
                        
                        if send_response.get('success'):
                            logging.info(f"   ✅ Permit sell transaction sent!")
                            results = send_response
                        else:
                            logging.error(f"   ❌ Failed to send permit sell: {send_response}")
                else:
                    retry_partial = retry_response.get('partialResult', {})
                    retry_approvals = retry_partial.get('requiredApprovals', [])
                    
                    if retry_approvals and 'APPROVAL_REQUIRED' in str(retry_response.get('error', {})):
                        logging.info(f"   🔄 Permit retry needs approval first: {retry_approvals}")
                        
                        await initial_message.edit_text(
                            f"⊘ <b>Approval Required (V3)</b>\n\n"
                            f"◷ Approving Permit2...",
                            parse_mode='HTML'
                        )
                        
                        approval_response = await batch_approve_with_private_keys(
                            chainworks_client=_mc(),
                            wallets=[wallet],
                            chain=chain,
                            required_approvals=retry_approvals,
                            gas=gas,
                            send_route=PUBLIC_PRIVATE_MAP[chain],
                            telegram_callback=None,
                            user_data=user_data
                        )
                        
                        approval_tx_ids = []
                        approval_result = approval_response.get('result', {})
                        
                        if isinstance(approval_result, dict):
                            sent_txs = approval_result.get('sentTransactions', [])
                        elif isinstance(approval_result, list):
                            sent_txs = approval_result
                        else:
                            sent_txs = []
                        
                        for tx in sent_txs:
                            if isinstance(tx, dict) and tx.get('transactionLogId'):
                                approval_tx_ids.append(tx['transactionLogId'])
                        
                        should_retry_sell = False
                        
                        if not approval_tx_ids:
                            logging.warning(f"   ⚠️ No tx IDs extracted, waiting 15s for approval to propagate...")
                            await asyncio.sleep(15)
                            should_retry_sell = True
                        else:
                            logging.info(f"   ⏳ Waiting for Permit2 approval to mine: {approval_tx_ids}")
                            mining_results = await _mc().wait_for_transactions_completion(approval_tx_ids, timeout=120)
                            all_mined = all(r.get('success') for r in mining_results.values())
                            
                            if all_mined or any(r.get('tx_hash') for r in mining_results.values()):
                                should_retry_sell = True
                            else:
                                logging.error(f"   ❌ Permit2 approval mining failed: {mining_results}")
                        
                        if should_retry_sell:
                            logging.info(f"   ✅ Permit2 approval confirmed, retrying sell with permit...")
                            
                            final_response = await _mc().get_sell_transaction(
                                chain=chain,
                                wallet=wallet['address'],
                                token=token_address,
                                amount_in=wallet_amount,
                                slippage_bps=int(slippage * 100),
                                fee_bps=0,
                                fee_recipient=FEE_RECIPIENT,
                                send_route=PUBLIC_PRIVATE_MAP[chain],
                                max_fee_per_gas=None,
                                max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas'),
                                deadline_ms=None,
                                permit=permit
                            )
                            
                            if final_response.get('success'):
                                logging.info(f"   ✅ Final retry with permit succeeded!")
                                final_txs = final_response.get('result', {}).get('transactions', [])
                                
                                if final_txs:
                                    signed_txs = []
                                    for tx in final_txs:
                                        sig = _mc().sign_transaction(tx['transactionHash'], wallet['private_key'])
                                        signed_txs.append({
                                            'rawTransaction': tx['rawTransaction'],
                                            'signature': sig,
                                            'routesIds': [r['id'] for r in tx['routes']]
                                        })
                                    
                                    send_response = await _mc().send_signed_transactions(
                                        chain=chain,
                                        signed_transactions=signed_txs
                                    )
                                    
                                    if send_response.get('success'):
                                        logging.info(f"   ✅ V3 sell transaction sent!")
                                        results = send_response
                                    else:
                                        logging.error(f"   ❌ Failed to send V3 sell: {send_response}")
                            else:
                                logging.error(f"   ❌ Final retry with permit failed: {final_response}")
                    else:
                        logging.error(f"   ❌ Retry with permit failed: {retry_response}")
        
        # If approval is required, approve and retry sell
        if all_required_approvals and wallets_needing_approval_retry:
            logging.info(f"🔄 Approval required for {len(wallets_needing_approval_retry)} wallet(s)")
            
            await initial_message.edit_text(
                f"⊘ <b>Approval Required</b>\n\n"
                f"◷ Approving token...",
                parse_mode='HTML'
            )
            
            # Dedupe approvals
            unique_approvals = []
            seen = set()
            for approval in all_required_approvals:
                key = (approval.get('token'), approval.get('spender'))
                if key not in seen:
                    seen.add(key)
                    unique_approvals.append(approval)
            
            approval_response = await batch_approve_with_private_keys(
                chainworks_client=_mc(),
                wallets=wallets_needing_approval_retry,
                chain=chain,
                required_approvals=unique_approvals,
                gas=gas,
                send_route=PUBLIC_PRIVATE_MAP[chain],
                telegram_callback=None,
                user_data=user_data
            )
            
            approval_tx_ids = []
            approval_result = approval_response.get('result', {})
            
            sent_txs = []
            if isinstance(approval_result, dict):
                sent_txs = approval_result.get('sentTransactions', [])
            elif isinstance(approval_result, list):
                sent_txs = approval_result
            
            for tx in sent_txs:
                if isinstance(tx, dict):
                    tx_log_id = tx.get('transactionLogId')
                    if tx_log_id:
                        approval_tx_ids.append(tx_log_id)
            
            approval_confirmed = False
            if approval_tx_ids:
                mining_results = await _mc().wait_for_transactions_completion(approval_tx_ids, timeout=60)
                
                all_succeeded = all(
                    r.get('status') == 'succeeded' or r.get('success') == True
                    for r in mining_results.values()
                )
                
                if all_succeeded:
                    approval_confirmed = True
                    for wallet in wallets_needing_approval_retry:
                        for approval in unique_approvals:
                            await db_handler.insert_approval(
                                user_id=user_id,
                                wallet_id=wallet.get('wallet_id'),
                                wallet_address=wallet['address'],
                                chain=chain,
                                token_address=approval['token'],
                                spender_address=approval['spender'],
                                transaction_hash=None,
                                status="approved"
                            )
                    logging.info(f"✅ Approvals confirmed, retrying sell...")
                else:
                    has_tx_hash = any(r.get('tx_hash') for r in mining_results.values())
                    if has_tx_hash:
                        logging.warning(f"⚠️ Approval tracking error but tx_hash exists")
                        await initial_message.edit_text(
                            f"⊘ <b>Approval Sent</b>\n\n"
                            f"◷ Waiting for confirmation...",
                            parse_mode='HTML'
                        )
                        await asyncio.sleep(12)
                        approval_confirmed = True
                    else:
                        logging.error(f"❌ Approval failed: {mining_results}")
            
            if not approval_confirmed:
                await initial_message.edit_text(
                    f"✕ <b>Approval Failed</b>\n\n"
                    f"Could not confirm approval. Retry.",
                    parse_mode='HTML'
                )
                return False

            # Retry sell
            await initial_message.edit_text(
                f"◆ <b>Retrying sell</b>\n\n"
                f"Selling: {percentage}% of balance\n"
                f"◷ Processing...",
                parse_mode='HTML'
            )
            
            results = await batch_sell_with_private_keys(
                chainworks_client=_mc(),
                wallets=wallets_list,
                chain=chain,
                token_address=token_address,
                amount=None,
                slippage=slippage,
                gas=gas,
                send_route=PUBLIC_PRIVATE_MAP[chain],
                fee_bps=0,
                fee_recipient=FEE_RECIPIENT,
                telegram_callback=telegram_callback,
                user_data=user_data,
                wallet_amounts=wallet_amounts_map
            )
        
        # --- 8b. Process Transaction Results ---
        success_count = 0
        error_messages = []
        successful_wallets = []
        transaction_results = []
        
        logging.info(f"Sell results: success={results.get('success')}, has_result={bool(results.get('result'))}, has_partialResult={bool(results.get('partialResult'))}")
        
        if results.get('success') == True and results.get('result'):
            transaction_results = results.get('result')
            logging.info(f"Using 'result' field: {len(transaction_results)} items, type: {type(transaction_results)}")
        elif results.get('success') == False and results.get('partialResult'):
            partial = results.get('partialResult', {})
            
            successful_txs = partial.get('successfullySentTransactions', [])
            failed_txs = partial.get('sendFailedTransactions', [])
            
            logging.info(f"Partial results - Successful: {len(successful_txs)}, Failed: {len(failed_txs)}")
            
            transaction_results = successful_txs + failed_txs
            
            if not successful_txs:
                await initial_message.edit_text(
                    f"✕ <b>All sells failed</b>\n\nCheck balances and retry.",
                    parse_mode='HTML'
                )
                return False
        else:
            await initial_message.edit_text(
                f"✕ <b>Transaction Failed</b>\n\nCheck balances and retry.",
                parse_mode='HTML'
            )
            return False
        
        for i, result in enumerate(transaction_results):
            if isinstance(result, dict):
                transaction_hash = result.get('transactionHash') or result.get('hash')
                transaction_log_id = result.get('transactionLogId')
                
                if transaction_hash or transaction_log_id:
                    success_count += 1
                    if i < len(approved_wallets):
                        successful_wallets.append(approved_wallets[i]['wallet'])
                else:
                    error = (result.get('error') or 
                            result.get('message') or 
                            result.get('reason') or 
                            'Transaction failed')
                    wallet_name = approved_wallets[i]['wallet'].get('name', f"W{i+1}") if i < len(approved_wallets) else f"W{i+1}"
                    error_messages.append(f"{wallet_name}: {error}")
            else:
                wallet_name = approved_wallets[i]['wallet'].get('name', f"W{i+1}") if i < len(approved_wallets) else f"W{i+1}"
                error_messages.append(f"{wallet_name}: Invalid response format")
        
        # --- 9. Handle Mining Confirmation and Final Results ---
        if success_count > 0:
            transaction_log_ids = []
            for result in transaction_results:
                if isinstance(result, dict) and result.get('transactionLogId'):
                    transaction_log_ids.append(result['transactionLogId'])
            
            if transaction_log_ids:
                await initial_message.edit_text(
                    f"◷ <b>Mining sells</b>\n\n"
                    f"Selling: {percentage}% of balance\n"
                    f"Token: <code>{token_address[:10]}...{token_address[-8:]}</code>\n"
                    f"Submitted: {len(transaction_log_ids)}\n\n"
                    f"◷ Processing...",
                    parse_mode='HTML'
                )
                
                completion_results = await _mc().wait_for_transactions_completion(
                    transaction_log_ids, timeout=180
                )
                
                mined_count = sum(1 for result in completion_results.values() 
                                if result.get('success') is True)
                failed_count = sum(1 for result in completion_results.values() 
                                 if result.get('success') is False)
                
                if mined_count == 0:
                    await initial_message.edit_text(
                        f"✕ <b>Failed to mine</b>\n\nCheck network and retry.",
                        parse_mode='HTML'
                    )
                    return False
                elif failed_count > 0:
                    await initial_message.edit_text(
                        f"△ <b>Partial Mining</b>\n\n"
                        f"● Mined: {mined_count}/{len(transaction_log_ids)}\n"
                        f"✕ Failed: {failed_count}\n\n"
                        f"Checking balances...",
                        parse_mode='HTML'
                    )
                    await asyncio.sleep(2)
                else:
                    await initial_message.edit_text(
                        f"● <b>All mined</b>\n\n"
                        f"{mined_count}/{len(transaction_log_ids)} confirmed\n"
                        f"Checking balances...",
                        parse_mode='HTML'
                    )
                    await asyncio.sleep(1)
            else:
                await asyncio.sleep(12)
            
            # --- 10. Get Updated Balances and Generate Report ---
            successful_wallet_addresses = [wallet['address'] for wallet in successful_wallets]
            native_balances_response, token_balances_response = await _mc().batch_get_balances(successful_wallet_addresses, token_address, chain)
            native_balances_after = native_balances_response.get('result', [])
            token_balances_after = token_balances_response.get('result', [])
            
            native_price = await get_native_price(chain, _mc())
            
            # Get total supply for percentage calculations
            total_supply = 0
            current_mcap = 0.0
            current_price_usd = 0.0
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
            total_native_received = 0
            total_tokens_sold = 0
            
            for i, (wallet, native_bal, token_bal) in enumerate(zip(successful_wallets, native_balances_after, token_balances_after)):
                before = next(b for b in wallet_balances_before if b['address'] == wallet['address'])
                native_after = int(native_bal['balance'], 16) / (10 ** CHAIN_NATIVE_DECIMALS[chain])
                token_after = int(token_bal['balance'], 16) / (10 ** token_decimals)
                
                native_received = native_after - before['native_balance']
                tokens_sold = before['token_balance'] - token_after
                total_native_received += native_received
                total_tokens_sold += tokens_sold
                
                pct_sold = (tokens_sold / total_supply * 100) if total_supply > 0 else 0
                pct_str = f"{pct_sold:.4f}%" if pct_sold < 1 else f"{pct_sold:.3f}%"
                
                dollar_received = native_received * native_price if native_price else 0
                wallet_dollar_value = native_after * native_price if native_price else 0
                
                wallet_index = next((idx for idx, item in enumerate(approved_wallets)
                                      if item['wallet']['address'] == wallet['address']), None)
                tx_hash = ''
                if wallet_index is not None and wallet_index < len(transaction_results):
                    result = transaction_results[wallet_index]
                    if isinstance(result, dict):
                        sent_txs = result.get('sentTransactions', [])
                        if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                            if isinstance(sent_txs[0], dict):
                                tx_hash = sent_txs[0].get('transactionHash', '')
                        if not tx_hash:
                            tx_hash = result.get('transactionHash') or result.get('hash') or ''
                
                explorer_base = EXPLORER_TX_LINKS.get(chain, '')
                tx_link = f"<a href='{explorer_base}{tx_hash}'>tx</a>" if tx_hash and explorer_base else ""
                
                wallet_idx = before['index'] + 1
                wallet_reports.append(
                    f"<b>W{wallet_idx}:</b> +{native_received:.4f} {CHAIN_NATIVE_SYMBOL[chain]} (${dollar_received:.2f}) ← {pct_str} {tx_link}\n"
                    f"      ∎ {native_after:.4f} {CHAIN_NATIVE_SYMBOL[chain]} (${wallet_dollar_value:.2f})"
                )
                
                # Record transaction
                wallet_index = next(idx for idx, item in enumerate(approved_wallets)
                                      if item['wallet']['address'] == wallet['address'])
                
                transaction_hash = None
                if wallet_index < len(transaction_results):
                    result = transaction_results[wallet_index]
                    if isinstance(result, dict):
                        sent_txs = result.get('sentTransactions', [])
                        if sent_txs and isinstance(sent_txs, list) and len(sent_txs) > 0:
                            if isinstance(sent_txs[0], dict):
                                transaction_hash = sent_txs[0].get('transactionHash')
                        
                        if not transaction_hash:
                            transaction_hash = result.get('transactionHash') or result.get('hash')
                
                if transaction_hash:
                    dollar_received = native_received * native_price
                    
                    # Validation
                    MAX_REASONABLE_NATIVE = 1000000
                    MAX_REASONABLE_USD = 10000000
                    
                    if (native_received > MAX_REASONABLE_NATIVE or 
                        dollar_received > MAX_REASONABLE_USD or
                        native_price <= 0):
                        logging.error(f"Suspicious sell transaction detected - User: {user_id}, "
                                    f"Native: {native_received}, USD: {dollar_received}, Price: {native_price}")
                        continue
                    
                    logging.info(f"Recording sell transaction: {tokens_sold:.6f} tokens → {native_received:.6f} {CHAIN_NATIVE_SYMBOL[chain]} (${dollar_received:.2f})")
                    
                    await db_handler.insert_transaction(
                        user_id=user_id,
                        chain=chain,
                        tx_type='sell',
                        token=token_address,
                        native_amount=float(native_received),
                        dollar_amount=float(dollar_received),
                        token_amount=float(tokens_sold),
                        transaction_hash=transaction_hash
                    )
                    logging.info(f"Successfully recorded sell transaction: {transaction_hash}")
            
            total_pct_sold = (total_tokens_sold / total_supply * 100) if total_supply > 0 else 0
            total_pct_str = f"{total_pct_sold:.4f}%" if total_pct_sold < 1 else f"{total_pct_sold:.3f}%"
            
            final_message = f"● <b>Sell Complete</b>\n\n"
            final_message += f"{success_count}/{len(approved_wallets)} wallets\n\n"
            final_message += "<b><u>Details:</u></b>\n"
            final_message += "\n".join(wallet_reports)
            final_message += f"\n\n∎ <b>Total:</b> +{total_native_received:.4f} {CHAIN_NATIVE_SYMBOL[chain]} (${total_native_received * native_price:.2f}) ← {total_pct_str}"

            if error_messages:
                final_message += "\n\n✕ <b>Errors:</b>\n" + "\n".join(error_messages)

            from core.trading.common import build_position_summary
            position_summary = await build_position_summary(
                user_id, chain, token_address,
                current_mcap, current_price_usd, native_price, is_sell=True
            )
            final_message += position_summary

            await initial_message.edit_text(final_message, parse_mode='HTML')

            sell_succeeded = True

            return sell_succeeded
        else:
            await initial_message.edit_text(
                f"✕ <b>All sells failed</b>\n\n"
                f"<b>Errors:</b>\n" + "\n".join(error_messages),
                parse_mode='HTML'
            )
            return False

    except Exception as e:
        traceback.print_exc()
        await context_message.reply("Sell error. Retry.")
        return False
