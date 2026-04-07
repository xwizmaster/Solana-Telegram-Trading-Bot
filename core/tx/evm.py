"""
Transaction helper functions for the new unsigned transaction flow.
Handles getting unsigned transactions, signing with private keys, and sending.
"""
import asyncio
import logging
from typing import List, Dict, Any, Optional, Literal
from api_interfaces.chainworks import ChainworksEngine as ChainworksClient

# Set up logger for transaction helpers
logger = logging.getLogger(__name__)


async def batch_buy_with_private_keys(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    chain: str,
    token_address: str,
    amount: str,
    slippage: float,
    gas: Dict[str, int],
    send_route: Literal['Private', 'Public', 'Both'] = 'Public',
    fee_bps: int = 0,
    fee_recipient: Optional[str] = None,
    telegram_callback=None,
    user_data: Optional[Dict] = None
) -> dict:
    """
    Execute batch buy transactions using the new unsigned transaction flow.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallets: List of wallet dictionaries with 'address', 'private_key', etc.
        chain: Chain identifier ('eth', 'base', 'bsc')
        token_address: Token contract address to buy
        amount: Amount in wei to buy with
        slippage: Slippage in basis points
        gas: Gas settings dict with maxPriorityFeePerGas
        send_route: Route type - 'Private', 'Public', or 'Both'
        fee_bps: Fee in basis points
        fee_recipient: Fee recipient address
        telegram_callback: Optional callback for notifications
        user_data: Optional user data for callbacks
        
    Returns:
        dict: Combined results from all transactions
    """
    all_signed_transactions = []
    wallet_transaction_map = []  # Track which wallet corresponds to which transactions
    slippage_bps = int(slippage * 100)
    
    logger.info(f"🔵 BUY: Starting batch buy for {len(wallets)} wallets on {chain}")
    logger.info(f"   Token: {token_address}, Amount: {amount}, Slippage: {slippage_bps}bps, Route: {send_route}")
    
    # Step 1: Get unsigned transactions for each wallet
    for idx, wallet in enumerate(wallets, 1):
        wallet_addr = wallet['address']
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}...")
        try:
            response = await chainworks_client.get_buy_transaction(
                chain=chain,
                wallet=wallet['address'],
                token=token_address,
                amount_in=amount,
                slippage_bps=slippage_bps,
                fee_bps=fee_bps,
                fee_recipient=fee_recipient,
                send_route=send_route,
                max_fee_per_gas=None,  # Let API determine
                max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas'),
                deadline_ms=None
            )
            
            if not response.get('success'):
                # Store error for this wallet
                error_msg = response.get('error', {}).get('message', 'Unknown error')
                logger.error(f"      ❌ Failed to get unsigned transaction: {error_msg}")
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': error_msg,
                    'signed_transactions': []
                })
                continue
            
            result = response.get('result', {})
            transactions = result.get('transactions', [])
            
            logger.info(f"      ✅ Got {len(transactions)} unsigned transaction(s)")
            
            if not transactions:
                logger.warning(f"      ⚠️ No transactions returned from API")
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': 'No transactions returned',
                    'signed_transactions': []
                })
                continue
            
            # Step 2: Sign all transactions for this wallet
            wallet_signed_txs = []
            for tx_idx, tx in enumerate(transactions, 1):
                raw_transaction = tx['rawTransaction']
                transaction_hash = tx['transactionHash']
                routes = tx['routes']
                
                logger.info(f"      🔑 Signing tx {tx_idx}/{len(transactions)}: {transaction_hash[:16]}...")
                
                # Sign the transaction
                signature = chainworks_client.sign_transaction(
                    transaction_hash,
                    wallet['private_key']
                )
                
                signed_tx = {
                    'rawTransaction': raw_transaction,
                    'signature': signature,
                    'routesIds': [r['id'] for r in routes]
                }
                
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            logger.info(f"      ✅ Successfully signed {len(wallet_signed_txs)} transaction(s)")
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': None,
                'signed_transactions': wallet_signed_txs
            })
            
        except Exception as e:
            logger.error(f"      ❌ Exception occurred: {str(e)}", exc_info=True)
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': str(e),
                'signed_transactions': []
            })
    
    # Step 3: Send all signed transactions in one batch
    if not all_signed_transactions:
        logger.error(f"❌ BUY: No transactions were successfully signed")
        return {
            'success': False,
            'error': {
                'code': 'NO_SIGNED_TRANSACTIONS',
                'message': 'No transactions were successfully signed'
            },
            'wallet_results': wallet_transaction_map
        }
    
    logger.info(f"📤 BUY: Sending {len(all_signed_transactions)} signed transaction(s) to blockchain...")
    
    try:
        send_response = await chainworks_client.send_signed_transactions(
            chain=chain,
            signed_transactions=all_signed_transactions,
            simulate_before_send=False
        )
        
        if send_response.get('success'):
            logger.info(f"✅ BUY: Transactions sent successfully!")
            
            # Step 4: Register callbacks if provided
            if telegram_callback:
                result = send_response.get('result', {})
                
                # Handle both dict and list response formats
                if isinstance(result, dict):
                    sent_transactions = result.get('sentTransactions', [])
                elif isinstance(result, list):
                    sent_transactions = result
                else:
                    sent_transactions = []
                
                logger.info(f"   Registering {len(sent_transactions)} transaction callbacks...")
                
                # Register callback for each transaction log ID
                for sent_tx in sent_transactions:
                    if isinstance(sent_tx, dict):
                        tx_log_id = sent_tx.get('transactionLogId')
                        if tx_log_id:
                            chainworks_client.register_transaction_callback(
                                tx_log_id=tx_log_id,
                                callback=telegram_callback,
                                user_data=user_data
                            )
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"❌ BUY: Failed to send transactions: {error_msg}")
            
            # Log detailed error information for partial results
            partial_result = send_response.get('partialResult', {})
            if partial_result:
                # Handle new partial result format with success/failed arrays
                if isinstance(partial_result, dict):
                    successful_txs = partial_result.get('successfullySentTransactions', [])
                    failed_txs = partial_result.get('sendFailedTransactions', [])
                    
                    logger.error(f"   Partial results - Successful: {len(successful_txs)}, Failed: {len(failed_txs)}")
                    
                    if failed_txs:
                        logger.error(f"   Failed transactions:")
                        for idx, tx in enumerate(failed_txs, 1):
                            if isinstance(tx, dict):
                                error_detail = tx.get('error', 'Unknown error')
                                wallet_addr = tx.get('from', 'Unknown')
                                logger.error(f"      [{idx}] Wallet: {wallet_addr[:10]}..., Error: {error_detail}")
                            else:
                                logger.error(f"      [{idx}] {tx}")
                    
                    if successful_txs:
                        logger.info(f"   Successful transactions: {len(successful_txs)} sent")
                else:
                    # Old format - list of results
                    logger.error(f"   Partial results ({len(partial_result)} items):")
                    for idx, pr in enumerate(partial_result, 1):
                        if isinstance(pr, dict):
                            pr_error = pr.get('error', {})
                            if isinstance(pr_error, dict):
                                logger.error(f"      [{idx}] Error: {pr_error.get('message', 'Unknown')}")
                                logger.error(f"           Code: {pr_error.get('code', 'N/A')}")
                            else:
                                logger.error(f"      [{idx}] Error: {pr_error}")
                            logger.error(f"           Success: {pr.get('success', False)}")
                        else:
                            logger.error(f"      [{idx}] {pr}")
        
        # Attach wallet mapping for result processing
        send_response['wallet_results'] = wallet_transaction_map
        return send_response
        
    except Exception as e:
        logger.error(f"❌ BUY: Exception when sending transactions: {str(e)}", exc_info=True)
        return {
            'success': False,
            'error': {
                'code': 'SEND_FAILED',
                'message': f'Failed to send signed transactions: {str(e)}'
            },
            'wallet_results': wallet_transaction_map
        }


async def batch_sell_with_private_keys(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    chain: str,
    token_address: str,
    amount: str = None,
    slippage: float = None,
    gas: Dict[str, int] = None,
    send_route: Literal['Private', 'Public', 'Both'] = 'Public',
    fee_bps: int = 0,
    fee_recipient: Optional[str] = None,
    telegram_callback=None,
    user_data: Optional[Dict] = None,
    wallet_amounts: Optional[Dict[str, str]] = None
) -> dict:
    """
    Execute batch sell transactions using the new unsigned transaction flow.
    
    Args:
        wallet_amounts: Optional dict mapping wallet address to amount (for per-wallet amounts).
                       If provided, 'amount' parameter is ignored.
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    slippage_bps = int(slippage * 100)
    
    logger.info(f"🔴 SELL: Starting batch sell for {len(wallets)} wallets on {chain}")
    logger.info(f"   Token: {token_address}, Slippage: {slippage_bps}bps, Route: {send_route}")
    if wallet_amounts:
        logger.info(f"   Using per-wallet amounts (total unique wallets: {len(wallet_amounts)})")
    
    for idx, wallet in enumerate(wallets, 1):
        # Determine amount for this wallet
        if wallet_amounts:
            wallet_amount = wallet_amounts.get(wallet['address'], amount)
        else:
            wallet_amount = amount
        
        wallet_addr = wallet['address']
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}, amount: {wallet_amount}")
        
        try:
            response = await chainworks_client.get_sell_transaction(
                chain=chain,
                wallet=wallet['address'],
                token=token_address,
                amount_in=wallet_amount,
                slippage_bps=slippage_bps,
                fee_bps=fee_bps,
                fee_recipient=fee_recipient,
                send_route=send_route,
                max_fee_per_gas=None,
                max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas'),
                deadline_ms=None
            )
            
            if not response.get('success'):
                error_msg = response.get('error', {}).get('message', 'Unknown error')
                logger.error(f"      ❌ Failed to get unsigned sell transaction: {error_msg}")
                logger.error(f"      📋 Full API response: {response}")
                
                # Check for approval/permit requirement in partialResult
                partial_result = response.get('partialResult', {})
                required_approvals = partial_result.get('requiredApprovals', [])
                required_action = partial_result.get('requiredAction', '')
                possible_actions = partial_result.get('possibleActions', [])
                
                logger.info(f"      🔍 requiredAction: {required_action}")
                logger.info(f"      🔍 requiredApprovals: {required_approvals}")
                
                # Extract permit signing data if SEND_PERMIT is required
                permit_data = None
                if required_action == 'SEND_PERMIT' and possible_actions:
                    for action in possible_actions:
                        if action.get('type') == 'SIGN_PAYLOAD':
                            permit_data = {
                                'hashToSign': action.get('payload', {}).get('hashToSign'),
                                'prefix': action.get('payload', {}).get('prefix'),
                                'meta': action.get('meta', {})
                            }
                            logger.info(f"      🔑 Permit signing required: hash={permit_data['hashToSign'][:20]}...")
                            break
                
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': error_msg,
                    'signed_transactions': [],
                    'required_approvals': required_approvals,  # Pass through for retry
                    'permit_data': permit_data  # V3 permit signing data
                })
                continue
            
            result = response.get('result', {})
            transactions = result.get('transactions', [])
            
            logger.info(f"      ✅ Got {len(transactions)} unsigned transaction(s)")
            
            if not transactions:
                logger.warning(f"      ⚠️ No transactions returned from API")
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': 'No transactions returned',
                    'signed_transactions': []
                })
                continue
            
            wallet_signed_txs = []
            for tx_idx, tx in enumerate(transactions, 1):
                logger.info(f"      🔑 Signing tx {tx_idx}/{len(transactions)}: {tx['transactionHash'][:16]}...")
                
                signature = chainworks_client.sign_transaction(
                    tx['transactionHash'],
                    wallet['private_key']
                )
                
                signed_tx = {
                    'rawTransaction': tx['rawTransaction'],
                    'signature': signature,
                    'routesIds': [r['id'] for r in tx['routes']]
                }
                
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            logger.info(f"      ✅ Successfully signed {len(wallet_signed_txs)} transaction(s)")
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': None,
                'signed_transactions': wallet_signed_txs
            })
            
        except Exception as e:
            logger.error(f"      ❌ Exception occurred: {str(e)}", exc_info=True)
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': str(e),
                'signed_transactions': []
            })
    
    if not all_signed_transactions:
        logger.error(f"❌ SELL: No transactions were successfully signed")
        return {
            'success': False,
            'error': {
                'code': 'NO_SIGNED_TRANSACTIONS',
                'message': 'No transactions were successfully signed'
            },
            'wallet_results': wallet_transaction_map
        }
    
    logger.info(f"📤 SELL: Sending {len(all_signed_transactions)} signed transaction(s) to blockchain...")
    
    try:
        send_response = await chainworks_client.send_signed_transactions(
            chain=chain,
            signed_transactions=all_signed_transactions,
            simulate_before_send=False
        )
        
        if send_response.get('success'):
            logger.info(f"✅ SELL: Transactions sent successfully!")
            
            if telegram_callback:
                result = send_response.get('result', {})
                
                # Handle both dict and list response formats
                if isinstance(result, dict):
                    sent_transactions = result.get('sentTransactions', [])
                elif isinstance(result, list):
                    sent_transactions = result
                else:
                    sent_transactions = []
                
                logger.info(f"   Registering {len(sent_transactions)} transaction callbacks...")
                
                for sent_tx in sent_transactions:
                    if isinstance(sent_tx, dict):
                        tx_log_id = sent_tx.get('transactionLogId')
                        if tx_log_id:
                            chainworks_client.register_transaction_callback(
                                tx_log_id=tx_log_id,
                                callback=telegram_callback,
                                user_data=user_data
                            )
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"❌ SELL: Failed to send transactions: {error_msg}")
            
            # Log detailed error information for partial results
            partial_result = send_response.get('partialResult', {})
            if partial_result:
                # Handle new partial result format with success/failed arrays
                if isinstance(partial_result, dict):
                    successful_txs = partial_result.get('successfullySentTransactions', [])
                    failed_txs = partial_result.get('sendFailedTransactions', [])
                    
                    logger.error(f"   Partial results - Successful: {len(successful_txs)}, Failed: {len(failed_txs)}")
                    
                    if failed_txs:
                        logger.error(f"   Failed transactions:")
                        for idx, tx in enumerate(failed_txs, 1):
                            if isinstance(tx, dict):
                                error_detail = tx.get('error', 'Unknown error')
                                wallet_addr = tx.get('from', 'Unknown')
                                logger.error(f"      [{idx}] Wallet: {wallet_addr[:10]}..., Error: {error_detail}")
                            else:
                                logger.error(f"      [{idx}] {tx}")
                    
                    if successful_txs:
                        logger.info(f"   Successful transactions: {len(successful_txs)} sent")
                else:
                    # Old format - list of results
                    logger.error(f"   Partial results ({len(partial_result)} items):")
                    for idx, pr in enumerate(partial_result, 1):
                        if isinstance(pr, dict):
                            pr_error = pr.get('error', {})
                            if isinstance(pr_error, dict):
                                logger.error(f"      [{idx}] Error: {pr_error.get('message', 'Unknown')}")
                                logger.error(f"           Code: {pr_error.get('code', 'N/A')}")
                            else:
                                logger.error(f"      [{idx}] Error: {pr_error}")
                            logger.error(f"           Success: {pr.get('success', False)}")
                        else:
                            logger.error(f"      [{idx}] {pr}")
        
        send_response['wallet_results'] = wallet_transaction_map
        return send_response
        
    except Exception as e:
        logger.error(f"❌ SELL: Exception when sending transactions: {str(e)}", exc_info=True)
        return {
            'success': False,
            'error': {
                'code': 'SEND_FAILED',
                'message': f'Failed to send signed transactions: {str(e)}'
            },
            'wallet_results': wallet_transaction_map
        }


async def batch_approve_with_private_keys(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    chain: str,
    required_approvals: List[Dict[str, str]],
    gas: Dict[str, int],
    send_route: Literal['Private', 'Public', 'Both'] = 'Public',
    telegram_callback=None,
    user_data: Optional[Dict] = None
) -> dict:
    """
    Execute batch approve transactions using the new unsigned transaction flow.
    
    Args:
        required_approvals: List of dicts with 'token' and 'spender' keys
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    logger.info(f"✅ APPROVE: Starting batch approve for {len(wallets)} wallets on {chain}")
    logger.info(f"   Required approvals: {len(required_approvals)}, Route: {send_route}")
    
    for idx, wallet in enumerate(wallets, 1):
        wallet_addr = wallet['address']
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}...")
        
        wallet_signed_txs = []
        wallet_errors = []
        
        for approval_idx, approval in enumerate(required_approvals, 1):
            logger.info(f"      Approval {approval_idx}/{len(required_approvals)}: Token {approval['token'][:10]}... → Spender {approval['spender'][:10]}...")
            try:
                response = await chainworks_client.get_approve_transaction(
                    chain=chain,
                    wallet=wallet['address'],
                    token=approval['token'],
                    spender=approval['spender'],
                    send_route=send_route,
                    max_fee_per_gas=None,
                    max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas')
                )
                
                if not response.get('success'):
                    # Check if already approved
                    error_msg = response.get('error', {}).get('message', '')
                    if 'already approved' in error_msg.lower():
                        logger.info(f"         ℹ️ Already approved, skipping")
                        continue  # Skip already approved
                    logger.error(f"         ❌ Failed: {error_msg}")
                    wallet_errors.append(f"{approval['token']}: {error_msg}")
                    continue
                
                result = response.get('result', {})
                
                # Check if response indicates already approved
                if result.get('message') and 'already approved' in result.get('message', '').lower():
                    logger.info(f"         ℹ️ Already approved (from result), skipping")
                    continue
                
                transactions = result.get('transactions', [])
                
                logger.info(f"         ✅ Got {len(transactions)} unsigned transaction(s)")
                
                if not transactions:
                    logger.warning(f"         ⚠️ No transactions returned")
                    continue
                
                for tx_idx, tx in enumerate(transactions, 1):
                    logger.info(f"         🔑 Signing tx {tx_idx}: {tx['transactionHash'][:16]}...")
                    signature = chainworks_client.sign_transaction(
                        tx['transactionHash'],
                        wallet['private_key']
                    )
                    
                    signed_tx = {
                        'rawTransaction': tx['rawTransaction'],
                        'signature': signature,
                        'routesIds': [r['id'] for r in tx['routes']]
                    }
                    
                    all_signed_transactions.append(signed_tx)
                    wallet_signed_txs.append(signed_tx)
                
            except Exception as e:
                logger.error(f"         ❌ Exception: {str(e)}", exc_info=True)
                wallet_errors.append(f"{approval['token']}: {str(e)}")
        
        wallet_transaction_map.append({
            'wallet': wallet,
            'error': '; '.join(wallet_errors) if wallet_errors else None,
            'signed_transactions': wallet_signed_txs
        })
    
    if not all_signed_transactions:
        logger.info(f"✅ APPROVE: All approvals already exist or no new approvals needed")
        return {
            'success': True,  # Not an error if all already approved
            'result': {
                'message': 'All approvals already exist or no new approvals needed'
            },
            'wallet_results': wallet_transaction_map
        }
    
    logger.info(f"📤 APPROVE: Sending {len(all_signed_transactions)} signed transaction(s) to blockchain...")
    
    try:
        send_response = await chainworks_client.send_signed_transactions(
            chain=chain,
            signed_transactions=all_signed_transactions,
            simulate_before_send=False
        )
        
        if send_response.get('success'):
            logger.info(f"✅ APPROVE: Transactions sent successfully!")
            
            if telegram_callback:
                result = send_response.get('result', {})
                
                # Handle both dict and list response formats
                if isinstance(result, dict):
                    sent_transactions = result.get('sentTransactions', [])
                elif isinstance(result, list):
                    sent_transactions = result
                else:
                    sent_transactions = []
                
                logger.info(f"   Registering {len(sent_transactions)} transaction callbacks...")
                
                for sent_tx in sent_transactions:
                    if isinstance(sent_tx, dict):
                        tx_log_id = sent_tx.get('transactionLogId')
                        if tx_log_id:
                            chainworks_client.register_transaction_callback(
                                tx_log_id=tx_log_id,
                                callback=telegram_callback,
                                user_data=user_data
                            )
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"❌ APPROVE: Failed to send transactions: {error_msg}")
        
        send_response['wallet_results'] = wallet_transaction_map
        return send_response
        
    except Exception as e:
        logger.error(f"❌ APPROVE: Exception when sending transactions: {str(e)}", exc_info=True)
        return {
            'success': False,
            'error': {
                'code': 'SEND_FAILED',
                'message': f'Failed to send signed transactions: {str(e)}'
            },
            'wallet_results': wallet_transaction_map
        }


async def batch_transfer_eth_with_private_keys(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    chain: str,
    recipient: str,
    amount: str,
    gas: Dict[str, int],
    send_route: Literal['Private', 'Public', 'Both'] = 'Public',
    telegram_callback=None,
    user_data: Optional[Dict] = None
) -> dict:
    """
    Execute batch ETH transfer transactions using the new unsigned transaction flow.
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    for wallet in wallets:
        try:
            response = await chainworks_client.get_transfer_transaction(
                chain=chain,
                wallet=wallet['address'],
                recipient=recipient,
                amount=amount,
                send_route=send_route,
                max_fee_per_gas=None,
                max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas')
            )
            
            if not response.get('success'):
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': response.get('error', {}).get('message', 'Unknown error'),
                    'signed_transactions': []
                })
                continue
            
            result = response.get('result', {})
            transactions = result.get('transactions', [])
            
            if not transactions:
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': 'No transactions returned',
                    'signed_transactions': []
                })
                continue
            
            wallet_signed_txs = []
            for tx in transactions:
                signature = chainworks_client.sign_transaction(
                    tx['transactionHash'],
                    wallet['private_key']
                )
                
                signed_tx = {
                    'rawTransaction': tx['rawTransaction'],
                    'signature': signature,
                    'routesIds': [r['id'] for r in tx['routes']]
                }
                
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': None,
                'signed_transactions': wallet_signed_txs
            })
            
        except Exception as e:
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': str(e),
                'signed_transactions': []
            })
    
    if not all_signed_transactions:
        return {
            'success': False,
            'error': {
                'code': 'NO_SIGNED_TRANSACTIONS',
                'message': 'No transactions were successfully signed'
            },
            'wallet_results': wallet_transaction_map
        }
    
    try:
        send_response = await chainworks_client.send_signed_transactions(
            chain=chain,
            signed_transactions=all_signed_transactions,
            simulate_before_send=False
        )
        
        if telegram_callback and send_response.get('success'):
            result = send_response.get('result', {})
            
            # Handle both dict and list response formats
            if isinstance(result, dict):
                sent_transactions = result.get('sentTransactions', [])
            elif isinstance(result, list):
                sent_transactions = result
            else:
                sent_transactions = []
            
            for sent_tx in sent_transactions:
                if isinstance(sent_tx, dict):
                    tx_log_id = sent_tx.get('transactionLogId')
                    if tx_log_id:
                        chainworks_client.register_transaction_callback(
                            tx_log_id=tx_log_id,
                            callback=telegram_callback,
                            user_data=user_data
                        )
        
        send_response['wallet_results'] = wallet_transaction_map
        return send_response
        
    except Exception as e:
        return {
            'success': False,
            'error': {
                'code': 'SEND_FAILED',
                'message': f'Failed to send signed transactions: {str(e)}'
            },
            'wallet_results': wallet_transaction_map
        }


async def batch_transfer_token_with_private_keys(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    chain: str,
    recipient: str,
    token: str,
    amount: str,
    gas: Dict[str, int],
    send_route: Literal['Private', 'Public', 'Both'] = 'Public',
    telegram_callback=None,
    user_data: Optional[Dict] = None
) -> dict:
    """
    Execute batch token transfer transactions using the new unsigned transaction flow.
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    for wallet in wallets:
        try:
            response = await chainworks_client.get_transfer_token_transaction(
                chain=chain,
                wallet=wallet['address'],
                recipient=recipient,
                token=token,
                amount=amount,
                send_route=send_route,
                max_fee_per_gas=None,
                max_priority_fee_per_gas=gas.get('maxPriorityFeePerGas')
            )
            
            if not response.get('success'):
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': response.get('error', {}).get('message', 'Unknown error'),
                    'signed_transactions': []
                })
                continue
            
            result = response.get('result', {})
            transactions = result.get('transactions', [])
            
            if not transactions:
                wallet_transaction_map.append({
                    'wallet': wallet,
                    'error': 'No transactions returned',
                    'signed_transactions': []
                })
                continue
            
            wallet_signed_txs = []
            for tx in transactions:
                signature = chainworks_client.sign_transaction(
                    tx['transactionHash'],
                    wallet['private_key']
                )
                
                signed_tx = {
                    'rawTransaction': tx['rawTransaction'],
                    'signature': signature,
                    'routesIds': [r['id'] for r in tx['routes']]
                }
                
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': None,
                'signed_transactions': wallet_signed_txs
            })
            
        except Exception as e:
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': str(e),
                'signed_transactions': []
            })
    
    if not all_signed_transactions:
        return {
            'success': False,
            'error': {
                'code': 'NO_SIGNED_TRANSACTIONS',
                'message': 'No transactions were successfully signed'
            },
            'wallet_results': wallet_transaction_map
        }
    
    try:
        send_response = await chainworks_client.send_signed_transactions(
            chain=chain,
            signed_transactions=all_signed_transactions,
            simulate_before_send=False
        )
        
        if telegram_callback and send_response.get('success'):
            result = send_response.get('result', {})
            
            # Handle both dict and list response formats
            if isinstance(result, dict):
                sent_transactions = result.get('sentTransactions', [])
            elif isinstance(result, list):
                sent_transactions = result
            else:
                sent_transactions = []
            
            for sent_tx in sent_transactions:
                if isinstance(sent_tx, dict):
                    tx_log_id = sent_tx.get('transactionLogId')
                    if tx_log_id:
                        chainworks_client.register_transaction_callback(
                            tx_log_id=tx_log_id,
                            callback=telegram_callback,
                            user_data=user_data
                        )
        
        send_response['wallet_results'] = wallet_transaction_map
        return send_response
        
    except Exception as e:
        return {
            'success': False,
            'error': {
                'code': 'SEND_FAILED',
                'message': f'Failed to send signed transactions: {str(e)}'
            },
            'wallet_results': wallet_transaction_map
        }
