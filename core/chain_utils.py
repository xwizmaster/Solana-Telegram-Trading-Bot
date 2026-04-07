"""
Chain-related utility functions for EVM and SVM chains.
"""

import logging
from config import CHAINS_WALLETS, CHAIN_NATIVE_DECIMALS
from core.globals import get_chainworks_client
from db import db_handler
from utils.helpers import parse_hex_int

logger = logging.getLogger(__name__)


def is_svm_chain(chain: str) -> bool:
    """Check if the chain is an SVM (Solana) type chain."""
    return CHAINS_WALLETS.get(chain) == "svm"


async def fetch_wallet_balances(wallets: list, chain: str) -> dict:
    """
    Fetch native token balances for a list of wallets using batch API.

    Args:
        wallets: List of wallet dictionaries with 'address' key
        chain: Chain identifier

    Returns:
        Dictionary mapping wallet addresses to their balances.
        A value of None means the balance could not be fetched (network error).
    """
    chainworks_client = get_chainworks_client()
    wallet_balances = {}

    if not wallets:
        return wallet_balances

    decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18 if not is_svm_chain(chain) else 9)
    wallet_addresses = [wallet['address'] for wallet in wallets]

    try:
        if is_svm_chain(chain):
            response = await chainworks_client.batch_get_svm_wallet_balances(wallet_addresses, chain)
        else:
            response = await chainworks_client.batch_get_wallet_balances(wallet_addresses, chain)

        if response and 'result' in response:
            results = response['result']
            for i, result in enumerate(results):
                if i >= len(wallet_addresses):
                    break
                address = wallet_addresses[i]
                try:
                    if result and isinstance(result, dict) and 'balance' in result:
                        raw = parse_hex_int(result['balance'])
                        wallet_balances[address] = raw / (10 ** decimals)
                    else:
                        wallet_balances[address] = None
                except Exception as e:
                    logger.error(f"Error processing balance for {address}: {e}")
                    wallet_balances[address] = None
        else:
            logger.warning("Empty response from batch balance fetch")
            for address in wallet_addresses:
                wallet_balances[address] = None

    except Exception as e:
        logger.error(f"Error in batch balance fetch: {e}")
        for address in wallet_addresses:
            wallet_balances[address] = None

    return wallet_balances


async def get_single_wallet_balance(wallet_address: str, chain: str) -> float:
    """
    Fetch the native token balance for a single wallet.
    
    Args:
        wallet_address: The wallet address
        chain: Chain identifier
        
    Returns:
        Balance as a float
    """
    from core.tx.svm import get_wallet_balance as svm_get_wallet_balance
    
    chainworks_client = get_chainworks_client()
    
    try:
        if is_svm_chain(chain):
            # Use SVM endpoint for Solana chains
            response = await svm_get_wallet_balance(chainworks_client, wallet_address, chain)
            if response and response.get('success') and response.get('result'):
                decimals = CHAIN_NATIVE_DECIMALS.get(chain, 9)
                balance_lamports = parse_hex_int(response['result'].get('balance', 0))
                return balance_lamports / (10 ** decimals)
            else:
                return 0.0
        else:
            # Use EVM endpoint for EVM chains
            response = await chainworks_client.get_wallet_balance(wallet_address, chain)
            if response and response.get('result') and 'balance' in response['result']:
                decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18)
                balance_wei = parse_hex_int(response['result']['balance'])
                return balance_wei / (10 ** decimals)
            else:
                return 0.0
    except Exception as e:
        logger.error(f"Error fetching balance for {wallet_address}: {e}")
        return 0.0


async def toggle_wallet_status(wallet_id: int) -> bool:
    """
    Toggle the is_active status of a wallet.

    Args:
        wallet_id: The wallet ID

    Returns:
        True if successful, False otherwise
    """
    wallet_data = await db_handler.get_wallet_by_id(wallet_id)
    if not wallet_data:
        return False

    current_status = wallet_data[0].get('is_active', False)
    new_status = not current_status

    await db_handler.update_wallet(wallet_id, is_active=new_status)
    return True
