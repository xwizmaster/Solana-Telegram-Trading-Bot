"""
Chainworks API integration package.

Usage::

    from api_interfaces.chainworks import ChainworksEngine, ChainworksError

    engine = ChainworksEngine(api_url="https://...", auth_token="...")
    await engine.connect()
"""

from .engine import ChainworksEngine
from .types import ChainworksError
from .signing import sign_evm_transaction

__all__ = ["ChainworksEngine", "ChainworksError", "sign_evm_transaction"]
