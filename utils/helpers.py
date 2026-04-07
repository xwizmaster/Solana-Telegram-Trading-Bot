import logging
from typing import Union
from web3 import Account
import nacl.signing
from nacl.bindings import crypto_sign_seed_keypair
import base58
import time
from db import db_handler
from api_interfaces.chainworks import ChainworksEngine as ChainworksClient
from core.tx.svm import get_token_report as svm_get_token_report
from config import WRAPPED_NATIVE_ADDRESSES, USDC_SOL


def parse_hex_int(value: Union[str, int, None], default: int = 0) -> int:
    """Parse a hex string (with or without 0x prefix) or int to int.

    Handles the inconsistent balance/amount formats returned by the
    Chainworks API (sometimes ``"0x1a2b"``, sometimes plain ``"123"``).
    """
    if value is None:
        return default
    if isinstance(value, int):
        return value
    value = str(value).strip()
    if not value:
        return default
    try:
        if value.startswith("0x") or value.startswith("0X"):
            return int(value, 16)
        return int(value)
    except (ValueError, TypeError):
        return default

def format_number(value):
    if abs(value) < 1000:
        return f"{value:.0f}"
    elif abs(value) < 1000000:
        return f"{value / 1000:.2f}K"
    elif abs(value) < 1000000000:
        return f"{value / 1000000:.2f}M"
    elif abs(value) < 1000000000000:
        return f"{value / 1000000000:.2f}B"
    else:
        return f"{value / 1000000000000:.2f}T"
    
def format_number_no_decimals(value):
    if abs(value) < 1000:
        return f"{value:.0f}"
    elif abs(value) < 1000000:
        return f"{value / 1000:.0f}K"
    elif abs(value) < 1000000000:
        return f"{value / 1000000:.0f}M"
    elif abs(value) < 1000000000000:
        return f"{value / 1000000000:.0f}B"
    else:
        return f"{value / 1000000000000:.0f}T"
    
def format_number_one_decimal(value):
    if abs(value) < 1000:
        return f"{value:.1f}"
    elif abs(value) < 1000000:
        return f"{value / 1000:.1f}K"
    elif abs(value) < 1000000000:
        return f"{value / 1000000:.1f}M"
    elif abs(value) < 1000000000000:
        return f"{value / 1000000000:.1f}B"
    else:
        return f"{value / 1000000000000:.1f}T"

def format_number_holders(value):
    if abs(value) < 1000:
        return f"{value:.0f}"
    elif abs(value) < 1000000:
        return f"{value / 1000:.1f}K"
    elif abs(value) < 1000000000:
        return f"{value / 1000000:.1f}M"
    elif abs(value) < 1000000000000:
        return f"{value / 1000000000:.1f}B"
    else:
        return f"{value / 1000000000000:.1f}T"

def format_int(value):
    if abs(value) < 1000:
        return f"{value:.0f}"
    elif abs(value) < 1000000:
        return f"{value / 1000:.1f}K"
    elif abs(value) < 1000000000:
        return f"{value / 1000000:.1f}M"
    elif abs(value) < 1000000000000:
        return f"{value / 1000000000:.1f}B"
    else:
        return f"{value / 1000000000000:.1f}T"

def timestamp_to_ago(timestamp):
    current_time = time.time()
    if not timestamp:
        timestamp = time.time()
    time_diff = current_time - int(timestamp)/1000
    if time_diff < 60:
        return f"{int(time_diff):.0f}s"
    elif time_diff < 3600:
        return f"{int(time_diff / 60):.0f}m"
    elif time_diff < 86400:
        return f"{int(time_diff / 3600):.0f}h"
    else:
        return f"{int(time_diff / 86400):.0f}d"
    

def format_price(num):
    if num >=1:
        return f"{num:.2f}"
        
    # Convert to string without scientific notation
    s = f"{num:.50f}"  # 50 decimal places to be safe, adjust as needed
    # Strip trailing zeros
    s = s.rstrip('0')
    # If it ends with a dot, remove that too
    if s.endswith('.'):
        s = s[:-1]
    
    # If there's no decimal point or the number is integer-like, just return it
    if '.' not in s:
        return s
    
    # Split into integer and fractional parts
    integer_part, fractional_part = s.split('.')
    
    # Find first non-zero digit in fractional part
    idx = None
    for i, ch in enumerate(fractional_part):
        if ch != '0':
            idx = i
            break
    
    # If there's no non-zero digit in the fractional part, just return the integer part
    if idx is None:
        return integer_part
    
    # Determine how many fractional digits to keep
    # We keep up to idx+3 digits total from the fractional part (from the first non-zero digit)
    end_idx = min(idx + 3, len(fractional_part))
    fractional_part = fractional_part[:end_idx]
    
    # Strip trailing zeros again after this trimming
    fractional_part = fractional_part.rstrip('0')
    
    # Reconstruct the number
    if fractional_part:
        return f"{integer_part}.{fractional_part}"
    else:
        return integer_part

def generate_evm_wallet():
    account = Account.create()
    return account.address, account._private_key.hex()

def generate_svm_wallet():
    """
    Generates a keypair suitable for Solana/Phantom import without using Solana-specific libraries.
    
    Returns:
    --------
    secret_key_base58 : str
        64-byte secret key (seed + pubkey) in Base58, which Phantom can import directly.
    public_key_base58 : str
        The 32-byte public key in Base58.
    """
    # 1) Generate a random 32-byte seed.
    seed = nacl.utils.random(32)
    
    # 2) Derive the keypair (public and private keys) using the seed.
    public_key, secret_key = crypto_sign_seed_keypair(seed)
    
    # 3) Phantom expects the 64-byte secret key to be [seed || public_key].
    secret_key_combined = seed + public_key  # 64 bytes

    # 4) Encode both the secret and public keys in Base58.
    secret_key_base58 = base58.b58encode(secret_key_combined).decode('utf-8')
    public_key_base58 = base58.b58encode(public_key).decode('utf-8')
    return public_key_base58,secret_key_base58

async def create_wallet(user_id, chain, chain_type, chainworks_client, wallet_name="W1", is_active=True):
    if chain_type == "evm":
        address, private_key = generate_evm_wallet()
    elif chain_type == "svm":
        address, private_key = generate_svm_wallet()
    else:
        raise Exception("Invalid wallet type")
    wallet_id=""
    shard=""
    await db_handler.insert_wallet(user_id, chain, address, private_key, wallet_id, shard, wallet_name, is_active)
    return address, private_key

def get_chart_links_text(token_address):
    dexscreener_link = f"<b><a href='https://dexscreener.com/ethereum/{token_address}'>DS</a></b>"
    dextools_link = f"<b><a href='https://dextools.io/app/{token_address}'>DT</a></b>"
    return " ".join([dexscreener_link, dextools_link])

# TTL cache for native prices — avoids calling get_token_report every second
_native_price_cache = {}  # {chain: (price, timestamp)}
NATIVE_PRICE_TTL = 30  # seconds


async def get_native_price(chain: str = "eth", chainworks_client: ChainworksClient = None):
    """
    Get native token price in USD for the specified chain.
    For EVM chains: returns priceUSD from wrapped native token.
    For Solana: derives from USDC/SOL pool rawPrice * 1000.
    Results are cached for NATIVE_PRICE_TTL seconds.
    """
    cached = _native_price_cache.get(chain)
    if cached and time.time() - cached[1] < NATIVE_PRICE_TTL:
        return cached[0]

    try:
        # Handle Solana - derive from USDC/SOL pool
        if chain == 'sol':
            token_scan = await svm_get_token_report(chainworks_client, USDC_SOL, chain)
            if token_scan.get('success'):
                result = token_scan.get('result', {})
                liquidity = result.get('liquidity', {})
                deepest_pool = liquidity.get('deepestPool', {})
                raw_price = deepest_pool.get('rawPrice', 0)
                if raw_price:
                    # SOL price = rawPrice * 1000 (10^(9-6) decimal adjustment)
                    price = float(raw_price) * 1000
                    _native_price_cache[chain] = (price, time.time())
                    return price
            return 0
        
        # Handle EVM chains - get priceUSD from wrapped native
        wrapped_native_address = WRAPPED_NATIVE_ADDRESSES.get(chain)
        if not wrapped_native_address:
            wrapped_native_address = WRAPPED_NATIVE_ADDRESSES['eth']
            chain = 'eth'
        
        token_scan = await chainworks_client.get_token_report(wrapped_native_address, chain=chain)
        token_data = token_scan.get('result', {})
        price_raw = token_data.get('priceUSD')
        price = float(price_raw) if price_raw else 0
        if price > 0:
            _native_price_cache[chain] = (price, time.time())
        return price
        
    except Exception as e:
        logging.error(f"Failed to get native price for {chain}: {e}")
        return 0