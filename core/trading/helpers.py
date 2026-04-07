"""
Shared helper utilities for trading modules.

Extracted from ChainworksClient static methods to remove coupling.
"""

from config import CHAIN_NATIVE_DECIMALS, CHAIN_NATIVE_SYMBOL


def get_explorer_urls(chain: str) -> dict:
    """
    Get blockchain explorer URLs for a given chain.

    Returns:
        dict with keys: base_url, tx_url, address_url, token_url, name
    """
    mapping = {
        "eth": {
            "base_url": "https://etherscan.io",
            "tx_url": "https://etherscan.io/tx/",
            "address_url": "https://etherscan.io/address/",
            "token_url": "https://etherscan.io/token/",
            "name": "Etherscan",
        },
        "bsc": {
            "base_url": "https://bscscan.com",
            "tx_url": "https://bscscan.com/tx/",
            "address_url": "https://bscscan.com/address/",
            "token_url": "https://bscscan.com/token/",
            "name": "BSCScan",
        },
        "base": {
            "base_url": "https://basescan.org",
            "tx_url": "https://basescan.org/tx/",
            "address_url": "https://basescan.org/address/",
            "token_url": "https://basescan.org/token/",
            "name": "BaseScan",
        },
        "sol": {
            "base_url": "https://solscan.io",
            "tx_url": "https://solscan.io/tx/",
            "address_url": "https://solscan.io/account/",
            "token_url": "https://solscan.io/token/",
            "name": "Solscan",
        },
    }
    return mapping.get(chain.lower(), {
        "base_url": "#",
        "tx_url": "#",
        "address_url": "#",
        "token_url": "#",
        "name": "Explorer",
    })


def format_address(address: str, length: int = 10) -> str:
    """Format an address for display (first N and last 4 characters)."""
    if not address or len(address) <= length:
        return address or ""
    if length <= 7:
        return f"{address[:3]}...{address[-4:]}"
    prefix_len = (length - 7) // 2 + 3
    return f"{address[:prefix_len]}...{address[-4:]}"


def convert_wei_to_native(amount_wei: str, chain: str) -> str:
    """Convert a wei string to a human-readable native-token amount with symbol."""
    try:
        decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18)
        symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())
        amount_float = float(amount_wei) / (10 ** decimals)
        if amount_float >= 1:
            formatted = f"{amount_float:.6f}".rstrip("0").rstrip(".")
        else:
            formatted = f"{amount_float:.8f}".rstrip("0").rstrip(".")
        return f"{formatted} {symbol}"
    except (ValueError, TypeError):
        return f"{amount_wei} wei"


def parse_hex_balance(raw) -> int:
    """
    Parse a hex-encoded or integer balance value into an int.

    Handles ``'0x1a2b'``, plain int strings, ``None``, and raw ints.
    """
    if raw is None:
        return 0
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        raw = raw.strip()
        if raw.startswith("0x") or raw.startswith("0X"):
            return int(raw, 16)
        if raw == "":
            return 0
        return int(raw)
    return 0
