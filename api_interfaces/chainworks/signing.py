"""
Transaction signing utilities for EVM (secp256k1).

Solana signing stays in core/svm_transaction_helpers.py since it uses
solders/nacl which are SVM-specific dependencies.
"""

try:
    from eth_account import Account
    ETH_ACCOUNT_AVAILABLE = True
except ImportError:
    ETH_ACCOUNT_AVAILABLE = False


def sign_evm_transaction(transaction_hash: str, private_key: str) -> str:
    """
    Sign an EVM transaction hash with a private key using secp256k1.

    Args:
        transaction_hash: The transaction hash to sign (with or without 0x prefix)
        private_key: The private key to sign with (with or without 0x prefix)

    Returns:
        str: The signature in hex format (0x-prefixed, r+s+v compact)

    Raises:
        RuntimeError: If eth-account is not installed
    """
    if not ETH_ACCOUNT_AVAILABLE:
        raise RuntimeError(
            "eth-account package is required for transaction signing. "
            "Install it with: pip install eth-account"
        )

    # Normalise prefixes
    if transaction_hash.startswith("0x"):
        transaction_hash = transaction_hash[2:]
    if private_key.startswith("0x"):
        private_key = private_key[2:]

    account = Account.from_key("0x" + private_key)

    message_hash = bytes.fromhex(transaction_hash)
    signed_message = account.signHash(message_hash)

    # Compact signature: r (32 bytes) + s (32 bytes) + v (1 byte)
    signature = (
        "0x"
        + signed_message.r.to_bytes(32, "big").hex()
        + signed_message.s.to_bytes(32, "big").hex()
        + hex(signed_message.v)[2:].zfill(2)
    )
    return signature
