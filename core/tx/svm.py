"""
SVM (Solana) Transaction helper functions.
Handles getting transactions, signing, sending, and batch operations for Solana.
"""
import asyncio
import logging
import base64
import base58
import time
from typing import List, Dict, Any, Optional, Literal, Tuple
from api_interfaces.chainworks import ChainworksEngine as ChainworksClient
from config import FEE_RECIPIENT_SOL

# Solana imports for transaction building and signing
try:
    from solders.keypair import Keypair
    from solders.pubkey import Pubkey
    from solders.transaction import VersionedTransaction
    from solders.message import MessageV0
    from solders.instruction import Instruction, AccountMeta
    from solders.hash import Hash   
    SOLANA_AVAILABLE = True
except ImportError:
    SOLANA_AVAILABLE = False
    print("Warning: solders not installed. Install with: pip install solders")

# Set up logger for SVM transaction helpers
logger = logging.getLogger(__name__)

# Default chain for SVM
DEFAULT_CHAIN = "sol"


async def get_token_report(
    chainworks_client: ChainworksClient,
    token_address: str,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get detailed token report for a Solana token.
    
    Args:
        chainworks_client: ChainworksClient instance
        token_address: Token mint address
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Token report with metadata, liquidity, pools, etc.
    """
    await chainworks_client.ensure_connected()
    
    response = await chainworks_client.sio.call('/svm/token/report', {
        "chain": chain,
        "token": token_address
    })
    
    chainworks_client._mark_request_successful()
    return response


async def get_token_meta(
    chainworks_client: ChainworksClient,
    token_address: str,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get token metadata for a Solana token.
    
    Args:
        chainworks_client: ChainworksClient instance
        token_address: Token mint address
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Token metadata (name, symbol, decimals, etc.)
    """
    await chainworks_client.ensure_connected()
    
    response = await chainworks_client.sio.call('/svm/token/meta', {
        "chain": chain,
        "token": token_address
    })
    
    chainworks_client._mark_request_successful()
    return response


async def get_wallet_balance(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get SOL balance for a wallet.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Wallet public key
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Balance response with 'balance' in lamports
    """
    await chainworks_client.ensure_connected()
    
    response = await chainworks_client.sio.call('/svm/wallet/balance', {
        "chain": chain,
        "wallet": wallet_address
    })
    
    chainworks_client._mark_request_successful()
    return response


async def get_token_balance(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    token_address: str,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get token balance for a wallet.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Wallet public key
        token_address: Token mint address
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Balance response with 'balance' in token's smallest unit
    """
    await chainworks_client.ensure_connected()
    
    response = await chainworks_client.sio.call('/svm/wallet/balance/token', {
        "chain": chain,
        "wallet": wallet_address,
        "token": token_address
    })
    
    chainworks_client._mark_request_successful()
    return response


async def wait_for_svm_transaction_completion(
    chainworks_client: ChainworksClient,
    transaction_log_ids: List[str],
    timeout: int = 180
) -> Dict[str, Dict]:
    """
    Wait for SVM transactions to complete by listening for server status updates.
    
    Uses the same event-based approach as EVM transactions - listens for
    transactionStatusUpdate events from the server instead of polling.
    
    Args:
        chainworks_client: ChainworksClient instance
        transaction_log_ids: List of transaction log IDs to wait for
        timeout: Maximum time to wait in seconds (default: 3 minutes)
        
    Returns:
        Dict mapping transaction_log_id to final status info:
        {
            'tx_log_id': {
                'success': bool,
                'status': str,  # 'succeeded', 'failed', 'error', 'timedout'
                'tx_hash': str or None,
                'block_number': int or None,
                'error': dict or None
            }
        }
    """
    if not transaction_log_ids:
        return {}
    
    start_time = time.time()
    logger.info(f"⏳ Waiting for {len(transaction_log_ids)} SVM transaction(s) to complete...")
    
    # Use the chainworks client's built-in transaction waiting mechanism
    results = await chainworks_client.wait_for_transactions_completion(transaction_log_ids, timeout)
    
    duration = time.time() - start_time
    
    # Log per-tx results
    succeeded = sum(1 for r in results.values() if r.get('success'))
    logger.info(f"✅ SVM transactions completed: {succeeded}/{len(transaction_log_ids)} succeeded ({duration:.2f}s)")
    for tx_id, r in results.items():
        logger.info(f"   [TX_RESULT] logId={tx_id[:16]}... success={r.get('success')} status='{r.get('status')}' hash={r.get('tx_hash', 'None')[:16] if r.get('tx_hash') else 'None'}... error={r.get('error') or 'none'}")
    
    return results


async def get_buy_transaction(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    token_address: str,
    amount: str,
    slippage_bps: int = 1000,
    swap_mode: Literal['ExactIn', 'ExactOut'] = 'ExactIn',
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    verify: bool = True,
    cu_limit: Optional[int] = None,
    send_route: str = "Public",
    pool: Optional[str] = None,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get a buy transaction for a Solana token.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Wallet public key
        token_address: Token mint address to buy
        amount: Amount in lamports (if ExactIn) or token units (if ExactOut)
        slippage_bps: Slippage in basis points (default: 1000 = 10%)
        swap_mode: 'ExactIn' or 'ExactOut'
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        fee_recipient: Fee recipient wallet (default: from config)
        fee_bps: Fee in basis points
        verify: Whether to verify the transaction
        cu_limit: Optional compute unit limit
        send_route: "Public", "PublicWithNonce", "Antimev", or "AntimevWithNonce"
        pool: Optional pool address to restrict quoting to a specific pool
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Transaction response with transactions array, quote, etc.
    """
    await chainworks_client.ensure_connected()
    
    payload = {
        "chain": chain,
        "token": token_address,
        "wallet": wallet_address,
        "slippageBps": slippage_bps,
        "swapMode": swap_mode,
        "prioFees": prio_fees,
        "bribeFees": bribe_fees,
        "verify": verify,
        "sendRoute": send_route
    }
    
    # Add amount based on swap mode
    if swap_mode == 'ExactIn':
        payload["amountIn"] = amount
    else:
        payload["amountOut"] = amount
    
    # Fee parameters (only include if fee_recipient is provided)
    if fee_recipient:
        payload["feeRecipient"] = fee_recipient
        payload["feeBps"] = fee_bps
    
    if cu_limit is not None:
        payload["cuLimit"] = cu_limit
    
    if pool is not None:
        payload["pool"] = pool
    
    response = await chainworks_client.sio.call('/svm/buy/transaction', payload)
    chainworks_client._mark_request_successful()
    return response


async def get_sell_transaction(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    token_address: str,
    amount_in: str,
    slippage_bps: int = 1000,
    swap_mode: Literal['ExactIn', 'ExactOut'] = 'ExactIn',
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    verify: bool = True,
    cu_limit: Optional[int] = None,
    send_route: str = "Antimev",
    pool: Optional[str] = None,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get a sell transaction for a Solana token.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Wallet public key
        token_address: Token mint address to sell
        amount_in: Amount of tokens to sell (in token's smallest unit)
        slippage_bps: Slippage in basis points (default: 1000 = 10%)
        swap_mode: 'ExactIn' or 'ExactOut'
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        fee_recipient: Fee recipient wallet (default: from config)
        fee_bps: Fee in basis points
        verify: Whether to verify the transaction
        cu_limit: Optional compute unit limit
        send_route: "Public", "PublicWithNonce", "Antimev", or "AntimevWithNonce"
        pool: Optional pool address to restrict quoting to a specific pool
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Transaction response with transactions array, quote, etc.
    """
    await chainworks_client.ensure_connected()
    
    payload = {
        "chain": chain,
        "token": token_address,
        "wallet": wallet_address,
        "amountIn": amount_in,
        "slippageBps": slippage_bps,
        "swapMode": swap_mode,
        "prioFees": prio_fees,
        "bribeFees": bribe_fees,
        "verify": verify,
        "sendRoute": send_route
    }
    
    # Fee parameters (only include if fee_recipient is provided)
    if fee_recipient:
        payload["feeRecipient"] = fee_recipient
        payload["feeBps"] = fee_bps
    
    if cu_limit is not None:
        payload["cuLimit"] = cu_limit
    
    if pool is not None:
        payload["pool"] = pool
    
    response = await chainworks_client.sio.call('/svm/sell/transaction', payload)
    chainworks_client._mark_request_successful()
    return response


async def get_transfer_sol_transaction(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    recipient: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    cu_limit: Optional[int] = None,
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get a SOL transfer transaction.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Sender wallet public key
        recipient: Recipient wallet public key
        amount: Amount in lamports
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        cu_limit: Optional compute unit limit
        send_route: "Public", "PublicWithNonce", "Antimev", or "AntimevWithNonce"
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Transaction response with transactions array
    """
    await chainworks_client.ensure_connected()
    
    payload = {
        "chain": chain,
        "wallet": wallet_address,
        "recipient": recipient,
        "amount": amount,
        "prioFees": prio_fees,
        "bribeFees": bribe_fees,
        "sendRoute": send_route
    }
    
    if cu_limit is not None:
        payload["cuLimit"] = cu_limit
    
    response = await chainworks_client.sio.call('/svm/transfer/transaction', payload)
    chainworks_client._mark_request_successful()
    return response


async def get_transfer_token_transaction(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    recipient: str,
    token_address: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    cu_limit: Optional[int] = None,
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get a token transfer transaction.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Sender wallet public key
        recipient: Recipient wallet public key
        token_address: Token mint address
        amount: Amount in token's smallest unit
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        cu_limit: Optional compute unit limit
        send_route: "Public", "PublicWithNonce", "Antimev", or "AntimevWithNonce"
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Transaction response with transactions array
    """
    await chainworks_client.ensure_connected()
    
    payload = {
        "chain": chain,
        "wallet": wallet_address,
        "recipient": recipient,
        "token": token_address,
        "amount": amount,
        "prioFees": prio_fees,
        "bribeFees": bribe_fees,
        "sendRoute": send_route
    }
    
    if cu_limit is not None:
        payload["cuLimit"] = cu_limit
    
    response = await chainworks_client.sio.call('/svm/transfer/token/transaction', payload)
    chainworks_client._mark_request_successful()
    return response


async def batch_buy(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    token_address: str,
    amount: str,
    slippage_bps: int = 1000,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch buy transactions for multiple Solana wallets.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallets: List of wallet dicts with 'address' key
        token_address: Token mint address to buy
        amount: Amount in lamports per wallet
        slippage_bps: Slippage in basis points
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        fee_recipient: Optional fee recipient
        fee_bps: Fee in basis points
        chain: Chain identifier
        
    Returns:
        dict: Combined results from all transactions
    """
    results = []
    
    logger.info(f"🟢 SVM BUY: Starting batch buy for {len(wallets)} wallets")
    logger.info(f"   Token: {token_address}, Amount: {amount}, Slippage: {slippage_bps}bps")
    
    for idx, wallet in enumerate(wallets, 1):
        wallet_addr = wallet['address']
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}...")
        
        try:
            response = await get_buy_transaction(
                chainworks_client=chainworks_client,
                wallet_address=wallet_addr,
                token_address=token_address,
                amount=amount,
                slippage_bps=slippage_bps,
                prio_fees=prio_fees,
                bribe_fees=bribe_fees,
                fee_recipient=fee_recipient,
                fee_bps=fee_bps,
                chain=chain
            )
            
            if response.get('success'):
                logger.info(f"      ✅ Got transaction for wallet {wallet_addr[:8]}")
                results.append({
                    'wallet': wallet_addr,
                    'success': True,
                    'response': response.get('result')
                })
            else:
                error_msg = response.get('error', {}).get('message', 'Unknown error')
                logger.error(f"      ❌ Failed: {error_msg}")
                results.append({
                    'wallet': wallet_addr,
                    'success': False,
                    'error': error_msg
                })
                
        except Exception as e:
            logger.error(f"      ❌ Exception: {str(e)}")
            results.append({
                'wallet': wallet_addr,
                'success': False,
                'error': str(e)
            })
    
    successful = sum(1 for r in results if r['success'])
    logger.info(f"✅ SVM BUY: Completed {successful}/{len(wallets)} transactions")
    
    return {
        'success': successful > 0,
        'results': results,
        'summary': {
            'total': len(wallets),
            'successful': successful,
            'failed': len(wallets) - successful
        }
    }


async def batch_sell(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    token_address: str,
    amount: Optional[str] = None,
    slippage_bps: int = 1000,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    wallet_amounts: Optional[Dict[str, str]] = None,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch sell transactions for multiple Solana wallets.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallets: List of wallet dicts with 'address' key
        token_address: Token mint address to sell
        amount: Amount in token units per wallet (ignored if wallet_amounts provided)
        slippage_bps: Slippage in basis points
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        fee_recipient: Optional fee recipient
        fee_bps: Fee in basis points
        wallet_amounts: Optional dict mapping wallet address to amount
        chain: Chain identifier
        
    Returns:
        dict: Combined results from all transactions
    """
    results = []
    
    logger.info(f"🔴 SVM SELL: Starting batch sell for {len(wallets)} wallets")
    logger.info(f"   Token: {token_address}, Slippage: {slippage_bps}bps")
    
    for idx, wallet in enumerate(wallets, 1):
        wallet_addr = wallet['address']
        
        # Determine amount for this wallet
        if wallet_amounts:
            wallet_amount = wallet_amounts.get(wallet_addr, amount)
        else:
            wallet_amount = amount
        
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}, amount: {wallet_amount}")
        
        try:
            response = await get_sell_transaction(
                chainworks_client=chainworks_client,
                wallet_address=wallet_addr,
                token_address=token_address,
                amount_in=wallet_amount,
                slippage_bps=slippage_bps,
                prio_fees=prio_fees,
                bribe_fees=bribe_fees,
                fee_recipient=fee_recipient,
                fee_bps=fee_bps,
                chain=chain
            )
            
            if response.get('success'):
                logger.info(f"      ✅ Got transaction for wallet {wallet_addr[:8]}")
                results.append({
                    'wallet': wallet_addr,
                    'success': True,
                    'response': response.get('result')
                })
            else:
                error_msg = response.get('error', {}).get('message', 'Unknown error')
                logger.error(f"      ❌ Failed: {error_msg}")
                results.append({
                    'wallet': wallet_addr,
                    'success': False,
                    'error': error_msg
                })
                
        except Exception as e:
            logger.error(f"      ❌ Exception: {str(e)}")
            results.append({
                'wallet': wallet_addr,
                'success': False,
                'error': str(e)
            })
    
    successful = sum(1 for r in results if r['success'])
    logger.info(f"✅ SVM SELL: Completed {successful}/{len(wallets)} transactions")
    
    return {
        'success': successful > 0,
        'results': results,
        'summary': {
            'total': len(wallets),
            'successful': successful,
            'failed': len(wallets) - successful
        }
    }


async def batch_transfer_sol(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    recipient: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch SOL transfer transactions.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallets: List of wallet dicts with 'address' key
        recipient: Recipient wallet address
        amount: Amount in lamports per wallet
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Private routes only)
        chain: Chain identifier
        
    Returns:
        dict: Combined results from all transactions
    """
    results = []
    
    logger.info(f"💸 SVM TRANSFER SOL: Starting batch transfer for {len(wallets)} wallets")
    logger.info(f"   Recipient: {recipient[:8]}..., Amount: {amount} lamports")
    
    for idx, wallet in enumerate(wallets, 1):
        wallet_addr = wallet['address']
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}...")
        
        try:
            response = await get_transfer_sol_transaction(
                chainworks_client=chainworks_client,
                wallet_address=wallet_addr,
                recipient=recipient,
                amount=amount,
                prio_fees=prio_fees,
                bribe_fees=bribe_fees,
                chain=chain
            )
            
            if response.get('success'):
                logger.info(f"      ✅ Got transaction for wallet {wallet_addr[:8]}")
                results.append({
                    'wallet': wallet_addr,
                    'success': True,
                    'response': response.get('result')
                })
            else:
                error_msg = response.get('error', {}).get('message', 'Unknown error')
                logger.error(f"      ❌ Failed: {error_msg}")
                results.append({
                    'wallet': wallet_addr,
                    'success': False,
                    'error': error_msg
                })
                
        except Exception as e:
            logger.error(f"      ❌ Exception: {str(e)}")
            results.append({
                'wallet': wallet_addr,
                'success': False,
                'error': str(e)
            })
    
    successful = sum(1 for r in results if r['success'])
    logger.info(f"✅ SVM TRANSFER SOL: Completed {successful}/{len(wallets)} transactions")
    
    return {
        'success': successful > 0,
        'results': results,
        'summary': {
            'total': len(wallets),
            'successful': successful,
            'failed': len(wallets) - successful
        }
    }


async def batch_transfer_token(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    recipient: str,
    token_address: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch token transfer transactions.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallets: List of wallet dicts with 'address' key
        recipient: Recipient wallet address
        token_address: Token mint address
        amount: Amount in token's smallest unit per wallet
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Private routes only)
        chain: Chain identifier
        
    Returns:
        dict: Combined results from all transactions
    """
    results = []
    
    logger.info(f"💸 SVM TRANSFER TOKEN: Starting batch transfer for {len(wallets)} wallets")
    logger.info(f"   Token: {token_address[:8]}..., Recipient: {recipient[:8]}..., Amount: {amount}")
    
    for idx, wallet in enumerate(wallets, 1):
        wallet_addr = wallet['address']
        logger.info(f"   [{idx}/{len(wallets)}] Processing wallet {wallet_addr[:8]}...")
        
        try:
            response = await get_transfer_token_transaction(
                chainworks_client=chainworks_client,
                wallet_address=wallet_addr,
                recipient=recipient,
                token_address=token_address,
                amount=amount,
                prio_fees=prio_fees,
                bribe_fees=bribe_fees,
                chain=chain
            )
            
            if response.get('success'):
                logger.info(f"      ✅ Got transaction for wallet {wallet_addr[:8]}")
                results.append({
                    'wallet': wallet_addr,
                    'success': True,
                    'response': response.get('result')
                })
            else:
                error_msg = response.get('error', {}).get('message', 'Unknown error')
                logger.error(f"      ❌ Failed: {error_msg}")
                results.append({
                    'wallet': wallet_addr,
                    'success': False,
                    'error': error_msg
                })
                
        except Exception as e:
            logger.error(f"      ❌ Exception: {str(e)}")
            results.append({
                'wallet': wallet_addr,
                'success': False,
                'error': str(e)
            })
    
    successful = sum(1 for r in results if r['success'])
    logger.info(f"✅ SVM TRANSFER TOKEN: Completed {successful}/{len(wallets)} transactions")
    
    return {
        'success': successful > 0,
        'results': results,
        'summary': {
            'total': len(wallets),
            'successful': successful,
            'failed': len(wallets) - successful
        }
    }


# Utility functions
def lamports_to_sol(lamports: int) -> float:
    """Convert lamports to SOL."""
    return lamports / 1_000_000_000


def sol_to_lamports(sol: float) -> int:
    """Convert SOL to lamports."""
    return int(sol * 1_000_000_000)


def format_token_amount(amount: int, decimals: int) -> float:
    """Format token amount with decimals."""
    return amount / (10 ** decimals)


async def get_sell_quote(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    token_address: str,
    amount_in: str,
    slippage_bps: int = 1000,
    pool: Optional[str] = None,
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Get a sell quote for a Solana token (without executing transaction).
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Wallet public key
        token_address: Token mint address to sell
        amount_in: Amount of tokens to sell (in token's smallest unit)
        slippage_bps: Slippage in basis points
        pool: Optional pool address to restrict quoting to a specific pool
        chain: Chain identifier (default: 'sol')
        
    Returns:
        dict: Quote response with expectedAmountOut
    """
    await chainworks_client.ensure_connected()
    
    payload = {
        "chain": chain,
        "token": token_address,
        "wallet": wallet_address,
        "amountIn": amount_in,
        "slippageBps": slippage_bps,
        "swapMode": "ExactIn",
        "prioFees": "0",
        "verify": False,  # Don't verify, just get quote
        "sendRoute": "Public",
        "feeRecipient": FEE_RECIPIENT_SOL,
        "feeBps": 0  # 1% fee
    }
    
    if pool is not None:
        payload["pool"] = pool
    
    response = await chainworks_client.sio.call('/svm/sell/transaction', payload)
    chainworks_client._mark_request_successful()
    
    # Extract quote from response - return the quote as-is (expectedAmountOut is hex)
    if response.get('success') and response.get('result'):
        quote = response['result'].get('quote', {})
        return {
            'success': True,
            'expectedAmountOut': quote.get('expectedAmountOut', '0x0'),
            'quote': quote
        }
    
    # Log error - use debug level for simulation failures (expected for 0 balance)
    error_msg = response.get('error') or response.get('message') or 'Unknown error'
    error_code = error_msg.get('code') if isinstance(error_msg, dict) else str(error_msg)
    
    if 'TRANSACTION_SIMULATION_FAILED' in str(error_code) or 'simulation' in str(error_msg).lower():
        logger.debug(f"SVM sell quote simulation failed for {token_address[:16]}...")
    elif error_msg == 'Unknown error':
        # Unknown errors are common for rugged/no-liquidity tokens - use debug level to avoid spam
        logger.debug(f"SVM sell quote failed for {token_address[:16]}...: {error_msg}")
    else:
        logger.warning(f"SVM sell quote failed for {token_address[:16]}...: {error_msg}")
    
    return {'success': False, 'expectedAmountOut': '0x0', 'error': error_msg}


async def batch_get_sell_quotes(
    chainworks_client: ChainworksClient,
    quotes_data: list,
    slippage_bps: int = 1000,
    chain: str = DEFAULT_CHAIN,
    max_batch_size: int = 20,
) -> dict:
    """
    Get multiple sell quotes for Solana tokens using the /batch endpoint.
    
    Args:
        chainworks_client: ChainworksClient instance
        quotes_data: List of dicts with 'token', 'amountIn', 'wallet' keys
        slippage_bps: Slippage in basis points
        chain: Chain identifier (default: 'sol')
        max_batch_size: Max requests per batch call
        
    Returns:
        dict: Batch quotes response with 'success' and 'result' list
    """
    if not quotes_data:
        return {'success': False, 'result': []}

    # Build batch requests — same payload as get_sell_quote but via /batch
    batch_requests = []
    for qd in quotes_data:
        batch_requests.append({
            "path": "/svm/sell/transaction",
            "arg": {
                "chain": chain,
                "token": qd.get('token', ''),
                "wallet": qd.get('wallet', ''),
                "amountIn": qd.get('amountIn', '0'),
                "slippageBps": slippage_bps,
                "swapMode": "ExactIn",
                "prioFees": "0",
                "verify": False,
                "sendRoute": "Public",
                "feeRecipient": FEE_RECIPIENT_SOL,
                "feeBps": 0,
            }
        })

    try:
        # Send in chunks
        all_raw_results = []
        for chunk_start in range(0, len(batch_requests), max_batch_size):
            chunk = batch_requests[chunk_start : chunk_start + max_batch_size]
            resp = await chainworks_client.batch_requests(chunk)
            chunk_results = resp.get("result", []) or resp.get("partialResult", [])
            all_raw_results.extend(chunk_results)

        # Parse each raw response into the quote format callers expect
        results = []
        for i, raw in enumerate(all_raw_results):
            if not raw:
                results.append({'success': False, 'expectedAmountOut': '0x0'})
                continue

            # raw may be the full response dict with success/result or just the result
            if isinstance(raw, dict) and raw.get('success') and raw.get('result'):
                quote = raw['result'].get('quote', {})
                results.append({
                    'success': True,
                    'expectedAmountOut': quote.get('expectedAmountOut', '0x0'),
                    'quote': quote,
                })
            elif isinstance(raw, dict) and raw.get('quote'):
                quote = raw['quote']
                results.append({
                    'success': True,
                    'expectedAmountOut': quote.get('expectedAmountOut', '0x0'),
                    'quote': quote,
                })
            else:
                results.append({'success': False, 'expectedAmountOut': '0x0'})

        return {
            'success': any(r.get('success') for r in results),
            'result': results,
        }

    except Exception as e:
        logger.error(f"SVM batch sell quotes failed: {e}")
        # Fallback to sequential if batch fails
        logger.warning("Falling back to sequential SVM sell quotes")
        results = []
        for quote_req in quotes_data:
            try:
                quote = await get_sell_quote(
                    chainworks_client=chainworks_client,
                    wallet_address=quote_req.get('wallet', ''),
                    token_address=quote_req.get('token', ''),
                    amount_in=quote_req.get('amountIn', '0'),
                    slippage_bps=slippage_bps,
                    chain=chain
                )
                results.append(quote)
            except Exception as inner_e:
                logger.error(f"Sequential fallback quote error for {quote_req.get('token', '?')}: {inner_e}")
                results.append({'success': False, 'expectedAmountOut': '0x0'})
        
        return {
            'success': any(r.get('success') for r in results),
            'result': results,
        }


# ============================================================================
# TRANSACTION BUILDING, SIGNING, AND SENDING
# ============================================================================


def keypair_from_private_key(private_key: str) -> 'Keypair':
    """
    Create a Keypair from a private key string.
    
    Args:
        private_key: Base58 encoded private key or raw bytes
        
    Returns:
        Keypair object
    """
    if not SOLANA_AVAILABLE:
        raise RuntimeError("solders package required. Install with: pip install solders solana")
    
    # Try to decode as base58
    try:
        key_bytes = base58.b58decode(private_key)
        return Keypair.from_bytes(key_bytes)
    except:
        pass
    
    # Try as raw bytes (if it's a list or bytes)
    if isinstance(private_key, (list, bytes)):
        return Keypair.from_bytes(bytes(private_key))
    
    raise ValueError("Invalid private key format")


def build_instruction_from_api(instruction_data: dict) -> 'Instruction':
    """
    Build a Solders Instruction from API response instruction data.
    
    Args:
        instruction_data: Instruction dict from API with keys, data, programAddress
        
    Returns:
        Instruction object
    """
    if not SOLANA_AVAILABLE:
        raise RuntimeError("solders package required")
    
    # Parse program address
    program_id = Pubkey.from_string(instruction_data['programAddress'])
    
    # Parse account keys
    accounts = []
    for key in instruction_data['keys']:
        accounts.append(AccountMeta(
            pubkey=Pubkey.from_string(key['address']),
            is_signer=key['isSigner'],
            is_writable=key['isWritable']
        ))
    
    # Parse instruction data
    data_obj = instruction_data['data']
    if data_obj['encoding'] == 'base64':
        data = base64.b64decode(data_obj['encoded'])
    else:
        data = bytes.fromhex(data_obj['encoded'])
    
    return Instruction(program_id, data, accounts)


async def build_and_sign_transaction(
    instructions: List[dict],
    recent_blockhash: str,
    payer: 'Keypair'
) -> 'VersionedTransaction':
    """
    Build and sign a Solana transaction from API instructions.
    
    Args:
        instructions: List of instruction dicts from API
        recent_blockhash: Recent blockhash string
        payer: Keypair to sign the transaction
        
    Returns:
        Signed VersionedTransaction
    """
    if not SOLANA_AVAILABLE:
        raise RuntimeError("solders package required")
    
    # Convert instructions
    ix_list = [build_instruction_from_api(ix) for ix in instructions]
    
    # Parse blockhash
    blockhash = Hash.from_string(recent_blockhash)
    
    # Build message
    message = MessageV0.try_compile(
        payer=payer.pubkey(),
        instructions=ix_list,
        address_lookup_table_accounts=[],
        recent_blockhash=blockhash
    )
    
    # Create and sign transaction
    tx = VersionedTransaction(message, [payer])
    
    return tx


async def send_signed_transaction_via_api(
    chainworks_client: ChainworksClient,
    raw_transaction_message: dict,
    signature: str,
    routes: List[dict],
    chain: str = DEFAULT_CHAIN,
    simulate_before_send: bool = False
) -> dict:
    """
    Send a signed transaction via Chainworks API.
    
    Args:
        chainworks_client: ChainworksClient instance
        raw_transaction_message: The rawTransactionMessage from get_*_transaction response
        signature: Base64 encoded signature of the transaction
        routes: List of route dicts with 'id' field
        chain: Chain identifier (default: 'sol')
        simulate_before_send: Whether to simulate before sending
        
    Returns:
        dict: Transaction result with signature
    """
    await chainworks_client.ensure_connected()
    
    payload = {
        "chain": chain,
        "simulateBeforeSend": simulate_before_send,
        "signedTransactions": [{
            "rawTransactionMessage": raw_transaction_message,
            "signature": {
                "encoded": signature,
                "encoding": "base64"
            },
            "routes": [{"id": r["id"]} for r in routes]
        }]
    }
    
    response = await chainworks_client.sio.call('/svm/send-transaction', payload)
    
    chainworks_client._mark_request_successful()
    return response


def sign_transaction_message(raw_message_b64: str, private_key: str) -> str:
    """
    Sign a raw transaction message with a private key.
    
    Args:
        raw_message_b64: Base64 encoded raw transaction message
        private_key: Base58 encoded private key
        
    Returns:
        Base64 encoded signature
    """
    if not SOLANA_AVAILABLE:
        raise ImportError("solders library required for signing")
    
    # Decode the raw message
    message_bytes = base64.b64decode(raw_message_b64)
    
    # Get keypair from private key
    keypair = keypair_from_private_key(private_key)
    
    # Sign the message
    signature = keypair.sign_message(message_bytes)
    
    # Return base64 encoded signature
    return base64.b64encode(bytes(signature)).decode('utf-8')


# ============================================================================
# EXECUTE FUNCTIONS (Build, Sign, Send via API)
# ============================================================================

async def execute_buy(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    private_key: str,
    token_address: str,
    amount: str,
    slippage_bps: int = 1000,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute a buy transaction: get tx, sign, send via API.
    
    Args:
        chainworks_client: ChainworksClient instance
        wallet_address: Wallet public key
        private_key: Wallet private key (base58)
        token_address: Token mint address to buy
        amount: Amount in lamports
        slippage_bps: Slippage in basis points
        prio_fees: Priority fees in lamports for validator priority
        bribe_fees: MEV tip in lamports (Antimev/AntimevWithNonce routes)
        fee_recipient: Optional fee recipient
        fee_bps: Fee in basis points
        send_route: Route type - "Public", "PublicWithNonce", "Antimev", or "AntimevWithNonce"
        chain: Chain identifier
        
    Returns:
        dict: Transaction result
    """
    logger.info(f"🟢 EXECUTE BUY: {wallet_address[:8]}... buying {token_address[:8]}...")
    
    try:
        # Step 1: Get transaction from API
        tx_response = await get_buy_transaction(
            chainworks_client, wallet_address, token_address, amount,
            slippage_bps=slippage_bps, prio_fees=prio_fees, bribe_fees=bribe_fees,
            fee_recipient=fee_recipient, fee_bps=fee_bps, chain=chain
        )
        
        if not tx_response.get('success'):
            error_obj = tx_response.get('error', {})
            error_msg = error_obj.get('message', 'Unknown error')
            logger.error(f"   📋 Full error object: {error_obj}")
            logger.error(f"   📋 Full tx_response: {tx_response}")
            logger.error(f"   ❌ Failed to get transaction: {error_msg}")
            
            # Include simulation logs if available (check partialResult first)
            partial_result = tx_response.get('partialResult', {})
            sim_logs = partial_result.get('logs') or error_obj.get('logs') or tx_response.get('logs')
            if sim_logs:
                logger.error(f"   📋 Simulation logs (last 10):")
                for log in sim_logs[-10:]:
                    logger.error(f"      {log}")
            
            # Check for specific Pump.fun error - bonding curve complete
            if '6005' in error_msg or 'BondingCurveComplete' in str(sim_logs):
                #error_msg = "Token has graduated from Pump.fun to Raydium. Retrying with Raydium routing..."
                logger.warning(f"   ⚠️ {error_msg}")
            
            return {'success': False, 'error': error_msg, 'logs': sim_logs, 'stage': 'get_transaction', 'error_code': error_obj.get('code')}
        
        result = tx_response['result']
        transactions = result.get('transactions', [])
        
        if not transactions:
            logger.error(f"   ❌ No transactions in response")
            return {'success': False, 'error': 'No transactions in response', 'stage': 'get_transaction'}
        
        # Use first transaction
        unsigned_tx = transactions[0]
        raw_msg = unsigned_tx['rawTransactionMessage']
        routes = unsigned_tx['routes']
        
        # Filter routes by send_route preference
        if send_route == "Public":
            routes = [r for r in routes if not r.get('isPrivate', False)]
        elif send_route in ("Antimev", "AntimevWithNonce"):
            routes = [r for r in routes if r.get('isPrivate', False)]
        # "PublicWithNonce" and others use all routes
        
        if not routes:
            logger.error(f"   ❌ No routes available for {send_route}")
            return {'success': False, 'error': f'No {send_route} routes available', 'stage': 'get_transaction'}
        
        logger.info(f"   ✅ Got transaction with {len(routes)} route(s)")
        
        # Step 2: Sign the raw message
        signature = sign_transaction_message(raw_msg['encoded'], private_key)
        logger.info(f"   ✅ Transaction signed")
        
        # Step 3: Send via API
        send_response = await send_signed_transaction_via_api(
            chainworks_client, raw_msg, signature, routes, chain=chain
        )
        
        if send_response.get('success'):
            send_result = send_response.get('result', [])
            tx_signature = ''
            tx_log_id = ''
            if send_result and len(send_result) > 0:
                first_result = send_result[0]
                tx_log_id = first_result.get('transactionLogId', '')
                sent_txs = first_result.get('sentTransactions', [])
                if sent_txs:
                    tx_signature = sent_txs[0].get('transactionSignature', '')
            
            logger.info(f"   ✅ Sent: {tx_signature[:16] if tx_signature else 'N/A'}... (logId: {tx_log_id[:16] if tx_log_id else 'N/A'})")
            return {
                'success': True,
                'signature': tx_signature,
                'transactionLogId': tx_log_id,
                'explorer_url': f"https://solscan.io/tx/{tx_signature}" if tx_signature else '',
                'quote': result.get('quote'),
                'api_response': send_response
            }
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"   ❌ Send failed: {error_msg}")
            return {'success': False, 'error': error_msg, 'stage': 'send_transaction'}
        
    except Exception as e:
        logger.error(f"   ❌ Exception: {str(e)}")
        return {'success': False, 'error': str(e), 'stage': 'exception'}


async def execute_sell(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    private_key: str,
    token_address: str,
    amount_in: str,
    slippage_bps: int = 1000,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute a sell transaction: get tx, sign, send via API.
    """
    logger.info(f"🔴 EXECUTE SELL: {wallet_address[:8]}... selling {token_address[:8]}...")
    
    try:
        tx_response = await get_sell_transaction(
            chainworks_client, wallet_address, token_address, amount_in,
            slippage_bps=slippage_bps, prio_fees=prio_fees, bribe_fees=bribe_fees,
            fee_recipient=fee_recipient, fee_bps=fee_bps, chain=chain
        )
        
        if not tx_response.get('success'):
            error_obj = tx_response.get('error', {})
            error_msg = error_obj.get('message', 'Unknown error')
            logger.error(f"   ❌ Failed to get transaction: {error_msg}")
            
            # Include simulation logs if available
            sim_logs = error_obj.get('logs') or error_obj.get('simulationLogs') or tx_response.get('logs')
            if sim_logs:
                logger.error(f"   📋 Simulation logs:")
                for log in sim_logs[-10:]:  # Last 10 logs
                    logger.error(f"      {log}")
            
            return {'success': False, 'error': error_msg, 'logs': sim_logs, 'stage': 'get_transaction'}
        
        result = tx_response['result']
        transactions = result.get('transactions', [])
        
        if not transactions:
            logger.error(f"   ❌ No transactions in response")
            return {'success': False, 'error': 'No transactions in response', 'stage': 'get_transaction'}
        
        unsigned_tx = transactions[0]
        raw_msg = unsigned_tx['rawTransactionMessage']
        routes = unsigned_tx['routes']
        
        # Filter routes
        if send_route == "Public":
            routes = [r for r in routes if not r.get('isPrivate', False)]
        elif send_route in ("Antimev", "AntimevWithNonce"):
            routes = [r for r in routes if r.get('isPrivate', False)]
        # "PublicWithNonce" and others use all routes
        
        if not routes:
            return {'success': False, 'error': f'No {send_route} routes available', 'stage': 'get_transaction'}
        
        logger.info(f"   ✅ Got transaction with {len(routes)} route(s)")
        
        signature = sign_transaction_message(raw_msg['encoded'], private_key)
        logger.info(f"   ✅ Transaction signed")
        
        send_response = await send_signed_transaction_via_api(
            chainworks_client, raw_msg, signature, routes, chain=chain
        )
        
        if send_response.get('success'):
            send_result = send_response.get('result', [])
            tx_signature = ''
            tx_log_id = ''
            if send_result and len(send_result) > 0:
                first_result = send_result[0]
                tx_log_id = first_result.get('transactionLogId', '')
                sent_txs = first_result.get('sentTransactions', [])
                if sent_txs:
                    tx_signature = sent_txs[0].get('transactionSignature', '')
            
            logger.info(f"   ✅ Sent: {tx_signature[:16] if tx_signature else 'N/A'}... (logId: {tx_log_id[:16] if tx_log_id else 'N/A'})")
            return {
                'success': True,
                'signature': tx_signature,
                'transactionLogId': tx_log_id,
                'explorer_url': f"https://solscan.io/tx/{tx_signature}" if tx_signature else '',
                'quote': result.get('quote'),
                'api_response': send_response
            }
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"   ❌ Send failed: {error_msg}")
            
            # Debug: log full response and partialResult
            partial_result = send_response.get('partialResult', {})
            logger.debug(f"   📋 SELL send_response keys: {send_response.keys()}")
            logger.debug(f"   📋 SELL error object: {send_response.get('error', {})}")
            logger.debug(f"   📋 SELL partialResult: {partial_result}")
            
            if partial_result:
                failed_txs = partial_result.get('sendFailedTransactions', [])
                for idx, tx in enumerate(failed_txs):
                    tx_error = tx.get('error', {}) if isinstance(tx, dict) else tx
                    sent_txs = tx.get('sentTransactions', []) if isinstance(tx, dict) else []
                    logger.warning(f"   📋 SELL failed_tx[{idx}]: error={tx_error}")
                    for sent in sent_txs:
                        routes = sent.get('routes', [])
                        for route in routes:
                            if not route.get('success'):
                                route_error = route.get('error', {})
                                logger.warning(f"      Route {route.get('id')}: {route_error.get('message', 'Unknown')}")
            
            return {'success': False, 'error': error_msg, 'stage': 'send_transaction', 'partialResult': partial_result}
        
    except Exception as e:
        logger.error(f"   ❌ Exception: {str(e)}")
        return {'success': False, 'error': str(e), 'stage': 'exception'}


async def execute_transfer_sol(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    private_key: str,
    recipient: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute a SOL transfer transaction via API.
    """
    logger.info(f"💸 EXECUTE TRANSFER SOL: {wallet_address[:8]}... → {recipient[:8]}...")
    
    try:
        tx_response = await get_transfer_sol_transaction(
            chainworks_client, wallet_address, recipient, amount,
            prio_fees=prio_fees, bribe_fees=bribe_fees, chain=chain
        )
        
        if not tx_response.get('success'):
            error_msg = tx_response.get('error', {}).get('message', 'Unknown error')
            return {'success': False, 'error': error_msg, 'stage': 'get_transaction'}
        
        result = tx_response['result']
        transactions = result.get('transactions', [])
        
        if not transactions:
            return {'success': False, 'error': 'No transactions in response', 'stage': 'get_transaction'}
        
        unsigned_tx = transactions[0]
        raw_msg = unsigned_tx['rawTransactionMessage']
        routes = unsigned_tx['routes']
        
        if send_route == "Public":
            routes = [r for r in routes if not r.get('isPrivate', False)]
        elif send_route in ("Antimev", "AntimevWithNonce"):
            routes = [r for r in routes if r.get('isPrivate', False)]
        # "PublicWithNonce" and others use all routes
        
        if not routes:
            return {'success': False, 'error': f'No {send_route} routes available', 'stage': 'get_transaction'}
        
        signature = sign_transaction_message(raw_msg['encoded'], private_key)
        
        send_response = await send_signed_transaction_via_api(
            chainworks_client, raw_msg, signature, routes, chain=chain
        )
        
        if send_response.get('success'):
            send_result = send_response.get('result', [])
            tx_signature = ''
            tx_log_id = ''
            if send_result and len(send_result) > 0:
                first_result = send_result[0]
                tx_log_id = first_result.get('transactionLogId', '')
                sent_txs = first_result.get('sentTransactions', [])
                if sent_txs:
                    tx_signature = sent_txs[0].get('transactionSignature', '')
            
            logger.info(f"   ✅ Sent: {tx_signature[:16] if tx_signature else 'N/A'}... (logId: {tx_log_id[:16] if tx_log_id else 'N/A'})")
            return {
                'success': True,
                'signature': tx_signature,
                'transactionLogId': tx_log_id,
                'explorer_url': f"https://solscan.io/tx/{tx_signature}" if tx_signature else '',
                'api_response': send_response
            }
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"   ❌ Send failed: {error_msg}")
            return {'success': False, 'error': error_msg, 'stage': 'send_transaction'}
        
    except Exception as e:
        logger.error(f"   ❌ Exception: {str(e)}")
        return {'success': False, 'error': str(e), 'stage': 'exception'}


async def execute_transfer_token(
    chainworks_client: ChainworksClient,
    wallet_address: str,
    private_key: str,
    recipient: str,
    token_address: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute a token transfer transaction via API.
    """
    logger.info(f"💸 EXECUTE TRANSFER TOKEN: {wallet_address[:8]}... → {recipient[:8]}...")
    
    try:
        tx_response = await get_transfer_token_transaction(
            chainworks_client, wallet_address, recipient, token_address, amount,
            prio_fees=prio_fees, bribe_fees=bribe_fees, chain=chain
        )
        
        if not tx_response.get('success'):
            error_msg = tx_response.get('error', {}).get('message', 'Unknown error')
            return {'success': False, 'error': error_msg, 'stage': 'get_transaction'}
        
        result = tx_response['result']
        transactions = result.get('transactions', [])
        
        if not transactions:
            return {'success': False, 'error': 'No transactions in response', 'stage': 'get_transaction'}
        
        unsigned_tx = transactions[0]
        raw_msg = unsigned_tx['rawTransactionMessage']
        routes = unsigned_tx['routes']
        
        if send_route == "Public":
            routes = [r for r in routes if not r.get('isPrivate', False)]
        elif send_route in ("Antimev", "AntimevWithNonce"):
            routes = [r for r in routes if r.get('isPrivate', False)]
        # "PublicWithNonce" and others use all routes
        
        if not routes:
            return {'success': False, 'error': f'No {send_route} routes available', 'stage': 'get_transaction'}
        
        signature = sign_transaction_message(raw_msg['encoded'], private_key)
        
        send_response = await send_signed_transaction_via_api(
            chainworks_client, raw_msg, signature, routes, chain=chain
        )
        
        if send_response.get('success'):
            send_result = send_response.get('result', [])
            tx_signature = ''
            tx_log_id = ''
            if send_result and len(send_result) > 0:
                first_result = send_result[0]
                tx_log_id = first_result.get('transactionLogId', '')
                sent_txs = first_result.get('sentTransactions', [])
                if sent_txs:
                    tx_signature = sent_txs[0].get('transactionSignature', '')
            logger.info(f"   ✅ Sent: {tx_signature[:16] if tx_signature else 'N/A'}... (logId: {tx_log_id[:16] if tx_log_id else 'N/A'})")
            return {
                'success': True,
                'signature': tx_signature,
                'transactionLogId': tx_log_id,
                'explorer_url': f"https://solscan.io/tx/{tx_signature}" if tx_signature else '',
                'api_response': send_response
            }
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            logger.error(f"   ❌ Send failed: {error_msg}")
            return {'success': False, 'error': error_msg, 'stage': 'send_transaction'}
        
    except Exception as e:
        logger.error(f"   ❌ Exception: {str(e)}")
        return {'success': False, 'error': str(e), 'stage': 'exception'}


# ============================================================================
# BATCH EXECUTE FUNCTIONS
# ============================================================================

async def batch_execute_buy(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    token_address: str,
    amount: str,
    slippage_bps: int = 1000,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch buy transactions for multiple wallets via API.
    
    Uses batch endpoint to get all transactions at once, signs them, then sends in one batch.
    
    Args:
        wallets: List of wallet dicts with 'address' and 'private_key'
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    logger.info(f"🟢 BATCH BUY: Starting for {len(wallets)} wallets on {chain}")
    logger.info(f"   Token: {token_address[:16]}..., Amount: {amount}, Slippage: {slippage_bps}bps")
    
    # Step 1: Build batch request for all wallets
    batch_requests = []
    for wallet in wallets:
        payload = {
            "chain": chain,
            "token": token_address,
            "wallet": wallet['address'],
            "slippageBps": slippage_bps,
            "swapMode": "ExactIn",
            "amountIn": amount,
            "prioFees": prio_fees,
            "bribeFees": bribe_fees,
            "verify": True,
            "sendRoute": send_route
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
            payload["feeBps"] = fee_bps
        
        batch_requests.append({
            "path": "/svm/buy/transaction",
            "arg": payload
        })
    
    logger.info(f"   📤 Fetching {len(batch_requests)} buy transactions via batch...")
    
    try:
        batch_response = await chainworks_client.batch_requests(batch_requests)
    except Exception as e:
        logger.error(f"   ❌ Batch request failed: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': [],
            'wallet_results': [],
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    # Process batch response
    if not batch_response.get('success'):
        logger.error(f"   ❌ Batch failed: {batch_response.get('error', {})}")
    
    batch_results = batch_response.get('result', []) if batch_response.get('success') else batch_response.get('partialResult', [])
    
    logger.info(f"   ✅ Got {len(batch_results)} responses")
    
    # Step 2: Sign transactions from each response
    for idx, (wallet, tx_response) in enumerate(zip(wallets, batch_results)):
        try:
            # Batch responses can be: {success, result, error} OR direct result object
            if not tx_response:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No response', 'signed_transactions': []})
                continue
            
            # Check for error
            if tx_response.get('error'):
                error = tx_response['error']
                error_msg = error.get('message', str(error)) if isinstance(error, dict) else str(error)
                logger.error(f"      ❌ {wallet['address'][:8]}: {error_msg}")
                wallet_transaction_map.append({'wallet': wallet, 'error': error_msg, 'signed_transactions': []})
                continue
            
            # Get result - could be nested or direct
            if 'result' in tx_response:
                result = tx_response['result']
            elif 'transactions' in tx_response:
                result = tx_response  # Direct result without wrapper
            else:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'Invalid response format', 'signed_transactions': []})
                continue
            
            transactions = result.get('transactions', [])
            quote = result.get('quote', {})
            
            # Log raw API response details for this wallet
            logger.info(f"   [API_RX_BUY] W{idx} {wallet['address'][:10]}: {len(transactions)} tx(s) from API")
            if quote:
                logger.info(f"   [API_RX_BUY] W{idx} quote: amountIn={quote.get('amountIn')} expectedOut={quote.get('expectedAmountOut')} minOut={quote.get('minAmountOut')} priceImpact={quote.get('priceImpact')}")
            for ti, tx in enumerate(transactions):
                raw_msg = tx.get('rawTransactionMessage', {})
                tx_routes = tx.get('routes', [])
                msg_size = len(raw_msg.get('encoded', '')) if raw_msg else 0
                route_ids = [r.get('id', '?')[:16] for r in tx_routes]
                logger.info(f"   [API_RX_BUY] W{idx} tx[{ti}]: {len(tx_routes)} routes={route_ids}, msgSize={msg_size}")
            
            if not transactions:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No transactions', 'signed_transactions': []})
                continue
            
            wallet_signed_txs = []
            all_routes_info = []
            for tx in transactions:
                raw_msg = tx['rawTransactionMessage']
                routes = tx['routes']
                original_route_count = len(routes)
                
                if send_route == "Public":
                    routes = [r for r in routes if not r.get('isPrivate', False)]
                elif send_route in ("Antimev", "AntimevWithNonce"):
                    routes = [r for r in routes if r.get('isPrivate', False)]
                # "PublicWithNonce" and others use all routes
                
                all_routes_info.append(f"{len(routes)}/{original_route_count} routes (ids: {[r.get('id', '?')[:12] for r in routes]})")
                
                if not routes:
                    continue
                
                signature = sign_transaction_message(raw_msg['encoded'], wallet['private_key'])
                signed_tx = {
                    'rawTransactionMessage': raw_msg,
                    'signature': {'encoded': signature, 'encoding': 'base64'},
                    'routes': [{'id': r['id']} for r in routes]
                }
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            logger.info(f"   W{idx} {wallet['address'][:10]}: {len(wallet_signed_txs)} signed txs, sendRoute={send_route}, routes={all_routes_info}")
            
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': None,
                'signed_transactions': wallet_signed_txs,
                'quote': quote
            })
            
        except Exception as e:
            logger.error(f"   ❌ Error processing wallet {wallet['address'][:8]}: {str(e)}")
            wallet_transaction_map.append({'wallet': wallet, 'error': str(e), 'signed_transactions': []})
    
    # Build results array for backwards compatibility
    results = []
    for wm in wallet_transaction_map:
        results.append({
            'wallet': wm['wallet']['address'],
            'success': wm.get('error') is None and len(wm.get('signed_transactions', [])) > 0,
            'error': wm.get('error'),
            'quote': wm.get('quote')
        })
    
    # Log summary of all transactions being sent
    logger.info(f"📦 BATCH BUY SUMMARY: {len(all_signed_transactions)} total signed txs from {len([wm for wm in wallet_transaction_map if wm.get('signed_transactions')])} wallets")
    
    # Step 3: Send all signed transactions in one batch
    if not all_signed_transactions:
        logger.error(f"❌ BATCH BUY: No transactions were successfully signed")
        return {
            'success': False,
            'error': {'message': 'No transactions were successfully signed'},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    logger.info(f"📤 BATCH BUY: Sending {len(all_signed_transactions)} signed transaction(s)...")
    
    # Build transactionIndex -> wallet_index mapping
    # Transactions are added in order: wallet0's txs, then wallet1's txs, etc.
    tx_index_to_wallet = {}
    tx_idx = 0
    for wallet_idx, wm in enumerate(wallet_transaction_map):
        for _ in wm.get('signed_transactions', []):
            tx_index_to_wallet[tx_idx] = wallet_idx
            tx_idx += 1
    
    try:
        await chainworks_client.ensure_connected()
        
        payload = {
            "chain": chain,
            "simulateBeforeSend": False,
            "signedTransactions": all_signed_transactions
        }
        
        send_response = await chainworks_client.sio.call('/svm/send-transaction', payload)
        chainworks_client._mark_request_successful()
        
        # Log raw send response structure
        resp_success = send_response.get('success')
        resp_keys = list(send_response.keys()) if isinstance(send_response, dict) else 'N/A'
        logger.info(f"[SEND_BUY] Raw response: success={resp_success}, keys={resp_keys}")
        if not resp_success:
            partial = send_response.get('partialResult', {})
            if isinstance(partial, dict):
                logger.info(f"[SEND_BUY] partialResult keys={list(partial.keys())}, successTxs={len(partial.get('successfullySentTransactions', []))}, failedTxs={len(partial.get('sendFailedTransactions', []))}")
        
        if send_response.get('success'):
            logger.info(f"✅ BATCH BUY: Transactions sent successfully!")
            
            # Extract transaction log IDs for waiting
            send_result = send_response.get('result', [])
            transaction_log_ids = []
            for idx_r, result in enumerate(send_result):
                if isinstance(result, dict):
                    tx_log_id = result.get('transactionLogId')
                    sent_txs = result.get('sentTransactions', [])
                    logger.info(f"[SEND_BUY] result[{idx_r}]: logId={tx_log_id[:16] if tx_log_id else 'None'}..., sentTxs={len(sent_txs)}, sigs={[s.get('transactionSignature', '?')[:16] for s in sent_txs]}")
                    if tx_log_id:
                        transaction_log_ids.append(tx_log_id)
            
            successful = len([w for w in wallet_transaction_map if w.get('signed_transactions')])
            
            # Update results with signatures
            for i, wm in enumerate(wallet_transaction_map):
                if wm.get('signed_transactions') and i < len(send_result):
                    sent = send_result[i].get('sentTransactions', []) if isinstance(send_result[i], dict) else []
                    if sent:
                        results[i]['signature'] = sent[0].get('transactionSignature', '')
                        results[i]['transactionLogId'] = send_result[i].get('transactionLogId', '')
            
            send_response['results'] = results
            send_response['wallet_results'] = wallet_transaction_map
            send_response['transaction_log_ids'] = transaction_log_ids
            send_response['summary'] = {
                'total': len(wallets),
                'successful': successful,
                'failed': len(wallets) - successful
            }
            return send_response
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            
            # Check for partial success - some transactions may have succeeded
            partial_result = send_response.get('partialResult', {})
            successful_txs = partial_result.get('successfullySentTransactions', [])
            failed_txs = partial_result.get('sendFailedTransactions', [])
            
            # Debug logging to understand response structure
            logger.debug(f"   📋 partialResult keys: {partial_result.keys() if isinstance(partial_result, dict) else type(partial_result)}")
            logger.debug(f"   📋 successful_txs: {successful_txs}")
            logger.debug(f"   📋 failed_txs: {failed_txs}")
            logger.debug(f"   📋 wallet_transaction_map wallets: {[wm.get('wallet', {}).get('address', '')[:10] for wm in wallet_transaction_map]}")
            
            if successful_txs:
                logger.warning(f"⚠️ BATCH BUY: Partial success - {len(successful_txs)} succeeded, {len(failed_txs)} failed")
                
                # Debug: log full structure
                for idx, tx in enumerate(successful_txs):
                    logger.debug(f"   📋 BUY successful_tx[{idx}] keys: {tx.keys() if isinstance(tx, dict) else type(tx)}")
                    logger.debug(f"   📋 BUY successful_tx[{idx}] full: {tx}")
                
                # Extract transaction log IDs and match to wallets using transactionIndex
                transaction_log_ids = []
                wallets_updated = set()
                
                for tx in successful_txs:
                    if isinstance(tx, dict):
                        tx_log_id = tx.get('transactionLogId')
                        if tx_log_id:
                            transaction_log_ids.append(tx_log_id)
                        
                        # Update results with signatures from successful txs
                        sent = tx.get('sentTransactions', [])
                        if sent:
                            # Use transactionIndex to find which wallet this belongs to
                            tx_index = sent[0].get('transactionIndex')
                            tx_sig = sent[0].get('transactionSignature', '')
                            
                            if tx_index is not None and tx_index in tx_index_to_wallet:
                                wallet_idx = tx_index_to_wallet[tx_index]
                                if wallet_idx not in wallets_updated:
                                    results[wallet_idx]['success'] = True
                                    results[wallet_idx]['signature'] = tx_sig
                                    results[wallet_idx]['transactionLogId'] = tx_log_id or ''
                                    wallets_updated.add(wallet_idx)
                                    logger.debug(f"   ✅ BUY MATCHED: tx_index {tx_index} -> wallet[{wallet_idx}]")
                            else:
                                logger.warning(f"   ⚠️ BUY: Unknown transactionIndex {tx_index}")
                
                # Mark failed transactions (only if wallet wasn't already marked as success)
                for tx in failed_txs:
                    if isinstance(tx, dict):
                        failed_sent = tx.get('sentTransactions', [])
                        if failed_sent:
                            tx_index = failed_sent[0].get('transactionIndex')
                            error = tx.get('error', {}).get('message', 'Send failed')
                            
                            if tx_index is not None and tx_index in tx_index_to_wallet:
                                wallet_idx = tx_index_to_wallet[tx_index]
                                # Only mark as failed if not already marked as success
                                if wallet_idx not in wallets_updated:
                                    results[wallet_idx]['success'] = False
                                    results[wallet_idx]['error'] = error
                                    logger.debug(f"   ❌ BUY FAILED: tx_index {tx_index} -> wallet[{wallet_idx}]")
                
                send_response['success'] = True  # Mark as success since some worked
                send_response['results'] = results
                send_response['wallet_results'] = wallet_transaction_map
                send_response['transaction_log_ids'] = transaction_log_ids
                send_response['summary'] = {
                    'total': len(wallets),
                    'successful': len(wallets_updated),
                    'failed': len(wallets) - len(wallets_updated)
                }
                return send_response
            else:
                logger.error(f"❌ BATCH BUY: Failed to send: {error_msg}")
                
                send_response['results'] = results
                send_response['wallet_results'] = wallet_transaction_map
                send_response['summary'] = {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
                return send_response
            
    except Exception as e:
        logger.error(f"❌ BATCH BUY: Exception sending: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }


async def batch_execute_sell(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    token_address: str,
    amount: Optional[str] = None,
    wallet_amounts: Optional[Dict[str, str]] = None,
    slippage_bps: int = 1000,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    fee_recipient: Optional[str] = FEE_RECIPIENT_SOL,
    fee_bps: int = 0,
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch sell transactions for multiple wallets via API.
    
    Uses batch endpoint to get all transactions at once, signs them, then sends in one batch.
    
    Args:
        wallets: List of wallet dicts with 'address' and 'private_key'
        wallet_amounts: Optional dict mapping wallet address to amount
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    logger.info(f"🔴 BATCH SELL: Starting for {len(wallets)} wallets on {chain}")
    logger.info(f"   Token: {token_address[:16]}..., Slippage: {slippage_bps}bps")
    
    # Step 1: Build batch request for all wallets
    batch_requests = []
    for wallet in wallets:
        wallet_amount = wallet_amounts.get(wallet['address'], amount) if wallet_amounts else amount
        payload = {
            "chain": chain,
            "token": token_address,
            "wallet": wallet['address'],
            "amountIn": wallet_amount,
            "slippageBps": slippage_bps,
            "swapMode": "ExactIn",
            "prioFees": prio_fees,
            "bribeFees": bribe_fees,
            "verify": True,
            "sendRoute": send_route
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
            payload["feeBps"] = fee_bps
        
        batch_requests.append({
            "path": "/svm/sell/transaction",
            "arg": payload
        })
    
    logger.info(f"   📤 Fetching {len(batch_requests)} sell transactions via batch...")
    
    try:
        batch_response = await chainworks_client.batch_requests(batch_requests)
    except Exception as e:
        logger.error(f"   ❌ Batch request failed: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': [],
            'wallet_results': [],
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    # Process batch response
    batch_results = batch_response.get('result', []) if batch_response.get('success') else batch_response.get('partialResult', [])
    
    logger.info(f"   ✅ Got {len(batch_results)} responses")
    
    # Step 2: Sign transactions from each response
    for idx, (wallet, tx_response) in enumerate(zip(wallets, batch_results)):
        try:
            # Batch responses can be: {success, result, error} OR direct result object
            if not tx_response:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No response', 'signed_transactions': []})
                continue
            
            # Check for error
            if tx_response.get('error'):
                error = tx_response['error']
                error_msg = error.get('message', str(error)) if isinstance(error, dict) else str(error)
                wallet_transaction_map.append({'wallet': wallet, 'error': error_msg, 'signed_transactions': []})
                continue
            
            # Get result - could be nested or direct
            if 'result' in tx_response:
                result = tx_response['result']
            elif 'transactions' in tx_response:
                result = tx_response  # Direct result without wrapper
            else:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'Invalid response format', 'signed_transactions': []})
                continue
            
            transactions = result.get('transactions', [])
            quote = result.get('quote', {})
            
            # Log raw API response details for this wallet
            logger.info(f"   [API_RX_SELL] W{idx} {wallet['address'][:10]}: {len(transactions)} tx(s) from API")
            if quote:
                logger.info(f"   [API_RX_SELL] W{idx} quote: amountIn={quote.get('amountIn')} expectedOut={quote.get('expectedAmountOut')} minOut={quote.get('minAmountOut')} priceImpact={quote.get('priceImpact')}")
            for ti, tx in enumerate(transactions):
                raw_msg = tx.get('rawTransactionMessage', {})
                tx_routes = tx.get('routes', [])
                msg_size = len(raw_msg.get('encoded', '')) if raw_msg else 0
                route_ids = [r.get('id', '?')[:16] for r in tx_routes]
                logger.info(f"   [API_RX_SELL] W{idx} tx[{ti}]: {len(tx_routes)} routes={route_ids}, msgSize={msg_size}")
            
            if not transactions:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No transactions', 'signed_transactions': []})
                continue
            
            wallet_signed_txs = []
            all_routes_info = []
            for tx in transactions:
                raw_msg = tx['rawTransactionMessage']
                routes = tx['routes']
                original_route_count = len(routes)
                
                if send_route == "Public":
                    routes = [r for r in routes if not r.get('isPrivate', False)]
                elif send_route in ("Antimev", "AntimevWithNonce"):
                    routes = [r for r in routes if r.get('isPrivate', False)]
                # "PublicWithNonce" and others use all routes
                
                all_routes_info.append(f"{len(routes)}/{original_route_count} routes (ids: {[r.get('id', '?')[:12] for r in routes]})")
                
                if not routes:
                    continue
                
                signature = sign_transaction_message(raw_msg['encoded'], wallet['private_key'])
                signed_tx = {
                    'rawTransactionMessage': raw_msg,
                    'signature': {'encoded': signature, 'encoding': 'base64'},
                    'routes': [{'id': r['id']} for r in routes]
                }
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            logger.info(f"   W{idx} {wallet['address'][:10]}: {len(wallet_signed_txs)} signed txs, sendRoute={send_route}, routes={all_routes_info}")
            
            wallet_transaction_map.append({
                'wallet': wallet,
                'error': None,
                'signed_transactions': wallet_signed_txs,
                'quote': quote
            })
            
        except Exception as e:
            logger.error(f"   ❌ Error processing wallet {wallet['address'][:8]}: {str(e)}")
            wallet_transaction_map.append({'wallet': wallet, 'error': str(e), 'signed_transactions': []})
    
    # Build results array for backwards compatibility
    results = []
    for wm in wallet_transaction_map:
        results.append({
            'wallet': wm['wallet']['address'],
            'success': wm.get('error') is None and len(wm.get('signed_transactions', [])) > 0,
            'error': wm.get('error'),
            'quote': wm.get('quote')
        })
    
    # Log summary of all transactions being sent
    logger.info(f"📦 BATCH SELL SUMMARY: {len(all_signed_transactions)} total signed txs from {len([wm for wm in wallet_transaction_map if wm.get('signed_transactions')])} wallets")
    
    # Step 3: Send all signed transactions in one batch
    if not all_signed_transactions:
        logger.error(f"❌ BATCH SELL: No transactions were successfully signed")
        return {
            'success': False,
            'error': {'message': 'No transactions were successfully signed'},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    logger.info(f"📤 BATCH SELL: Sending {len(all_signed_transactions)} signed transaction(s)...")
    
    # Build transactionIndex -> wallet_index mapping
    tx_index_to_wallet = {}
    tx_idx = 0
    for wallet_idx, wm in enumerate(wallet_transaction_map):
        for _ in wm.get('signed_transactions', []):
            tx_index_to_wallet[tx_idx] = wallet_idx
            tx_idx += 1
    
    try:
        await chainworks_client.ensure_connected()
        
        payload = {
            "chain": chain,
            "simulateBeforeSend": False,
            "signedTransactions": all_signed_transactions
        }
        
        send_response = await chainworks_client.sio.call('/svm/send-transaction', payload)
        chainworks_client._mark_request_successful()
        
        # Log raw send response structure
        resp_success = send_response.get('success')
        resp_keys = list(send_response.keys()) if isinstance(send_response, dict) else 'N/A'
        logger.info(f"[SEND_SELL] Raw response: success={resp_success}, keys={resp_keys}")
        if not resp_success:
            partial = send_response.get('partialResult', {})
            if isinstance(partial, dict):
                logger.info(f"[SEND_SELL] partialResult keys={list(partial.keys())}, successTxs={len(partial.get('successfullySentTransactions', []))}, failedTxs={len(partial.get('sendFailedTransactions', []))}")
        
        if send_response.get('success'):
            logger.info(f"✅ BATCH SELL: Transactions sent successfully!")
            
            send_result = send_response.get('result', [])
            transaction_log_ids = []
            for idx_r, result in enumerate(send_result):
                if isinstance(result, dict):
                    tx_log_id = result.get('transactionLogId')
                    sent_txs = result.get('sentTransactions', [])
                    logger.info(f"[SEND_SELL] result[{idx_r}]: logId={tx_log_id[:16] if tx_log_id else 'None'}..., sentTxs={len(sent_txs)}, sigs={[s.get('transactionSignature', '?')[:16] for s in sent_txs]}")
                    if tx_log_id:
                        transaction_log_ids.append(tx_log_id)
            
            successful = len([w for w in wallet_transaction_map if w.get('signed_transactions')])
            
            # Update results with signatures
            for i, wm in enumerate(wallet_transaction_map):
                if wm.get('signed_transactions') and i < len(send_result):
                    sent = send_result[i].get('sentTransactions', []) if isinstance(send_result[i], dict) else []
                    if sent:
                        results[i]['signature'] = sent[0].get('transactionSignature', '')
                        results[i]['transactionLogId'] = send_result[i].get('transactionLogId', '')
            
            send_response['results'] = results
            send_response['wallet_results'] = wallet_transaction_map
            send_response['transaction_log_ids'] = transaction_log_ids
            send_response['summary'] = {
                'total': len(wallets),
                'successful': successful,
                'failed': len(wallets) - successful
            }
            return send_response
        else:
            error_msg = send_response.get('error', {}).get('message', 'Unknown error')
            
            # Check for partial success - some transactions may have succeeded
            partial_result = send_response.get('partialResult', {})
            successful_txs = partial_result.get('successfullySentTransactions', [])
            failed_txs = partial_result.get('sendFailedTransactions', [])
            
            if successful_txs:
                logger.warning(f"⚠️ BATCH SELL: Partial success - {len(successful_txs)} succeeded, {len(failed_txs)} failed")
                
                # Extract transaction log IDs and match to wallets using transactionIndex
                transaction_log_ids = []
                wallets_updated = set()
                
                for tx in successful_txs:
                    if isinstance(tx, dict):
                        tx_log_id = tx.get('transactionLogId')
                        if tx_log_id:
                            transaction_log_ids.append(tx_log_id)
                        
                        # Update results with signatures from successful txs
                        sent = tx.get('sentTransactions', [])
                        if sent:
                            tx_index = sent[0].get('transactionIndex')
                            tx_sig = sent[0].get('transactionSignature', '')
                            
                            if tx_index is not None and tx_index in tx_index_to_wallet:
                                wallet_idx = tx_index_to_wallet[tx_index]
                                if wallet_idx not in wallets_updated:
                                    results[wallet_idx]['success'] = True
                                    results[wallet_idx]['signature'] = tx_sig
                                    results[wallet_idx]['transactionLogId'] = tx_log_id or ''
                                    wallets_updated.add(wallet_idx)
                                    logger.debug(f"   ✅ SELL MATCHED: tx_index {tx_index} -> wallet[{wallet_idx}]")
                
                # Mark failed transactions (only if wallet wasn't already marked as success)
                for tx in failed_txs:
                    if isinstance(tx, dict):
                        failed_sent = tx.get('sentTransactions', [])
                        if failed_sent:
                            tx_index = failed_sent[0].get('transactionIndex')
                            error = tx.get('error', {}).get('message', 'Send failed')
                            
                            if tx_index is not None and tx_index in tx_index_to_wallet:
                                wallet_idx = tx_index_to_wallet[tx_index]
                                if wallet_idx not in wallets_updated:
                                    results[wallet_idx]['success'] = False
                                    results[wallet_idx]['error'] = error
                
                send_response['success'] = True  # Mark as success since some worked
                send_response['results'] = results
                send_response['wallet_results'] = wallet_transaction_map
                send_response['transaction_log_ids'] = transaction_log_ids
                send_response['summary'] = {
                    'total': len(wallets),
                    'successful': len(wallets_updated),
                    'failed': len(wallets) - len(wallets_updated)
                }
                return send_response
            else:
                logger.error(f"❌ BATCH SELL: Failed to send: {error_msg}")
                
                send_response['results'] = results
                send_response['wallet_results'] = wallet_transaction_map
                send_response['summary'] = {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
                return send_response
            
    except Exception as e:
        logger.error(f"❌ BATCH SELL: Exception sending: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }


async def batch_execute_transfer_sol(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    recipient: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch SOL transfer transactions via API.
    
    Uses batch endpoint to get all transactions at once, signs them, then sends in one batch.
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    logger.info(f"💸 BATCH TRANSFER SOL: {len(wallets)} wallets → {recipient[:8]}...")
    
    # Step 1: Build batch request for all wallets
    batch_requests = []
    for wallet in wallets:
        batch_requests.append({
            "path": "/svm/transfer/transaction",
            "arg": {
                "chain": chain,
                "wallet": wallet['address'],
                "recipient": recipient,
                "amount": amount,
                "prioFees": prio_fees,
                "bribeFees": bribe_fees,
                "sendRoute": send_route
            }
        })
    
    logger.info(f"   📤 Fetching {len(batch_requests)} SOL transfer transactions via batch...")
    
    try:
        batch_response = await chainworks_client.batch_requests(batch_requests)
    except Exception as e:
        logger.error(f"   ❌ Batch request failed: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': [],
            'wallet_results': [],
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    batch_results = batch_response.get('result', []) if batch_response.get('success') else batch_response.get('partialResult', [])
    logger.info(f"   ✅ Got {len(batch_results)} responses")
    
    # Step 2: Sign transactions from each response
    for wallet, tx_response in zip(wallets, batch_results):
        try:
            # Batch responses can be: {success, result, error} OR direct result object
            if not tx_response:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No response', 'signed_transactions': []})
                continue
            
            # Check for error
            if tx_response.get('error'):
                error = tx_response['error']
                error_msg = error.get('message', str(error)) if isinstance(error, dict) else str(error)
                wallet_transaction_map.append({'wallet': wallet, 'error': error_msg, 'signed_transactions': []})
                continue
            
            # Get result - could be nested or direct
            if 'result' in tx_response:
                result = tx_response['result']
            elif 'transactions' in tx_response:
                result = tx_response
            else:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'Invalid response format', 'signed_transactions': []})
                continue
            
            transactions = result.get('transactions', [])
            
            if not transactions:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No transactions', 'signed_transactions': []})
                continue
            
            wallet_signed_txs = []
            for tx in transactions:
                raw_msg = tx['rawTransactionMessage']
                routes = tx['routes']
                
                if send_route == "Public":
                    routes = [r for r in routes if not r.get('isPrivate', False)]
                elif send_route in ("Antimev", "AntimevWithNonce"):
                    routes = [r for r in routes if r.get('isPrivate', False)]
                # "PublicWithNonce" and others use all routes
                
                if not routes:
                    continue
                
                signature = sign_transaction_message(raw_msg['encoded'], wallet['private_key'])
                signed_tx = {
                    'rawTransactionMessage': raw_msg,
                    'signature': {'encoded': signature, 'encoding': 'base64'},
                    'routes': [{'id': r['id']} for r in routes]
                }
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            wallet_transaction_map.append({'wallet': wallet, 'error': None, 'signed_transactions': wallet_signed_txs})
            
        except Exception as e:
            wallet_transaction_map.append({'wallet': wallet, 'error': str(e), 'signed_transactions': []})
    
    # Build results array for backwards compatibility
    results = []
    for wm in wallet_transaction_map:
        results.append({
            'wallet': wm['wallet']['address'],
            'success': wm.get('error') is None and len(wm.get('signed_transactions', [])) > 0,
            'error': wm.get('error')
        })
    
    # Step 3: Send all in one batch
    if not all_signed_transactions:
        return {
            'success': False,
            'error': {'message': 'No transactions were successfully signed'},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    logger.info(f"📤 BATCH TRANSFER SOL: Sending {len(all_signed_transactions)} transaction(s)...")
    
    try:
        await chainworks_client.ensure_connected()
        payload = {"chain": chain, "simulateBeforeSend": False, "signedTransactions": all_signed_transactions}
        send_response = await chainworks_client.sio.call('/svm/send-transaction', payload)
        chainworks_client._mark_request_successful()
        
        successful = len([w for w in wallet_transaction_map if w.get('signed_transactions')])
        
        if send_response.get('success'):
            logger.info(f"✅ BATCH TRANSFER SOL: Sent successfully!")
            send_result = send_response.get('result', [])
            # Update results with signatures
            for i, wm in enumerate(wallet_transaction_map):
                if wm.get('signed_transactions') and i < len(send_result):
                    sent = send_result[i].get('sentTransactions', []) if isinstance(send_result[i], dict) else []
                    if sent:
                        results[i]['signature'] = sent[0].get('transactionSignature', '')
                        results[i]['transactionLogId'] = send_result[i].get('transactionLogId', '')
            send_response['transaction_log_ids'] = [r.get('transactionLogId') for r in send_result if isinstance(r, dict) and r.get('transactionLogId')]
        
        send_response['results'] = results
        send_response['wallet_results'] = wallet_transaction_map
        send_response['summary'] = {'total': len(wallets), 'successful': successful, 'failed': len(wallets) - successful}
        return send_response
        
    except Exception as e:
        logger.error(f"❌ BATCH TRANSFER SOL: Exception: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }


async def batch_execute_transfer_token(
    chainworks_client: ChainworksClient,
    wallets: List[Dict[str, Any]],
    recipient: str,
    token_address: str,
    amount: str,
    prio_fees: str = "0",
    bribe_fees: str = "1000000",
    send_route: str = "Public",
    chain: str = DEFAULT_CHAIN
) -> dict:
    """
    Execute batch token transfer transactions.
    
    Uses batch endpoint to get all transactions at once, signs them, then sends in one batch.
    """
    all_signed_transactions = []
    wallet_transaction_map = []
    
    logger.info(f"💸 BATCH TRANSFER TOKEN: {len(wallets)} wallets, token: {token_address[:16]}...")
    
    # Step 1: Build batch request for all wallets
    batch_requests = []
    for wallet in wallets:
        batch_requests.append({
            "path": "/svm/transfer-token/transaction",
            "arg": {
                "chain": chain,
                "wallet": wallet['address'],
                "recipient": recipient,
                "token": token_address,
                "amount": amount,
                "prioFees": prio_fees,
                "bribeFees": bribe_fees,
                "sendRoute": send_route
            }
        })
    
    logger.info(f"   📤 Fetching {len(batch_requests)} token transfer transactions via batch...")
    
    try:
        batch_response = await chainworks_client.batch_requests(batch_requests)
    except Exception as e:
        logger.error(f"   ❌ Batch request failed: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': [],
            'wallet_results': [],
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    batch_results = batch_response.get('result', []) if batch_response.get('success') else batch_response.get('partialResult', [])
    logger.info(f"   ✅ Got {len(batch_results)} responses")
    
    # Step 2: Sign transactions from each response
    for wallet, tx_response in zip(wallets, batch_results):
        try:
            # Batch responses can be: {success, result, error} OR direct result object
            if not tx_response:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No response', 'signed_transactions': []})
                continue
            
            # Check for error
            if tx_response.get('error'):
                error = tx_response['error']
                error_msg = error.get('message', str(error)) if isinstance(error, dict) else str(error)
                wallet_transaction_map.append({'wallet': wallet, 'error': error_msg, 'signed_transactions': []})
                continue
            
            # Get result - could be nested or direct
            if 'result' in tx_response:
                result = tx_response['result']
            elif 'transactions' in tx_response:
                result = tx_response
            else:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'Invalid response format', 'signed_transactions': []})
                continue
            
            transactions = result.get('transactions', [])
            
            if not transactions:
                wallet_transaction_map.append({'wallet': wallet, 'error': 'No transactions', 'signed_transactions': []})
                continue
            
            wallet_signed_txs = []
            for tx in transactions:
                raw_msg = tx['rawTransactionMessage']
                routes = tx['routes']
                
                if send_route == "Public":
                    routes = [r for r in routes if not r.get('isPrivate', False)]
                elif send_route in ("Antimev", "AntimevWithNonce"):
                    routes = [r for r in routes if r.get('isPrivate', False)]
                # "PublicWithNonce" and others use all routes
                
                if not routes:
                    continue
                
                signature = sign_transaction_message(raw_msg['encoded'], wallet['private_key'])
                signed_tx = {
                    'rawTransactionMessage': raw_msg,
                    'signature': {'encoded': signature, 'encoding': 'base64'},
                    'routes': [{'id': r['id']} for r in routes]
                }
                all_signed_transactions.append(signed_tx)
                wallet_signed_txs.append(signed_tx)
            
            wallet_transaction_map.append({'wallet': wallet, 'error': None, 'signed_transactions': wallet_signed_txs})
            
        except Exception as e:
            wallet_transaction_map.append({'wallet': wallet, 'error': str(e), 'signed_transactions': []})
    
    # Build results array for backwards compatibility
    results = []
    for wm in wallet_transaction_map:
        results.append({
            'wallet': wm['wallet']['address'],
            'success': wm.get('error') is None and len(wm.get('signed_transactions', [])) > 0,
            'error': wm.get('error')
        })
    
    # Step 3: Send all in one batch
    if not all_signed_transactions:
        return {
            'success': False,
            'error': {'message': 'No transactions were successfully signed'},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
    
    logger.info(f"📤 BATCH TRANSFER TOKEN: Sending {len(all_signed_transactions)} transaction(s)...")
    
    try:
        await chainworks_client.ensure_connected()
        payload = {"chain": chain, "simulateBeforeSend": False, "signedTransactions": all_signed_transactions}
        send_response = await chainworks_client.sio.call('/svm/send-transaction', payload)
        chainworks_client._mark_request_successful()
        
        successful = len([w for w in wallet_transaction_map if w.get('signed_transactions')])
        
        if send_response.get('success'):
            logger.info(f"✅ BATCH TRANSFER TOKEN: Sent successfully!")
            send_result = send_response.get('result', [])
            # Update results with signatures
            for i, wm in enumerate(wallet_transaction_map):
                if wm.get('signed_transactions') and i < len(send_result):
                    sent = send_result[i].get('sentTransactions', []) if isinstance(send_result[i], dict) else []
                    if sent:
                        results[i]['signature'] = sent[0].get('transactionSignature', '')
                        results[i]['transactionLogId'] = send_result[i].get('transactionLogId', '')
            send_response['transaction_log_ids'] = [r.get('transactionLogId') for r in send_result if isinstance(r, dict) and r.get('transactionLogId')]
        
        send_response['results'] = results
        send_response['wallet_results'] = wallet_transaction_map
        send_response['summary'] = {'total': len(wallets), 'successful': successful, 'failed': len(wallets) - successful}
        return send_response
        
    except Exception as e:
        logger.error(f"❌ BATCH TRANSFER TOKEN: Exception: {str(e)}")
        return {
            'success': False,
            'error': {'message': str(e)},
            'results': results,
            'wallet_results': wallet_transaction_map,
            'summary': {'total': len(wallets), 'successful': 0, 'failed': len(wallets)}
        }
