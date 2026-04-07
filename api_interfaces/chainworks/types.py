"""
Type definitions and error classes for the Chainworks API integration.
"""

from typing import Any, Dict, List, Optional, Union


class ChainworksError(Exception):
    """Custom exception for Chainworks API errors."""

    def __init__(self, message: str, code: str = None, partial_results: Any = None):
        super().__init__(message)
        self.code = code
        self.partial_results = partial_results

    @classmethod
    def from_response(cls, response: dict) -> "ChainworksError":
        """Create ChainworksError from an API error response."""
        error = response.get("error", {})
        if isinstance(error, dict):
            msg = error.get("message", "Unknown error")
            code = error.get("code")
        else:
            msg = str(error) if error else "Unknown error"
            code = None
        return cls(
            message=msg,
            code=code,
            partial_results=response.get("partialResult"),
        )


# ---------------------------------------------------------------------------
# Lightweight type aliases (kept simple — no runtime cost)
# ---------------------------------------------------------------------------

# Raw dict coming back from sio.call()
ApiResponse = Dict[str, Any]

# A single item inside a batch result list
BatchItem = Dict[str, Any]

# Wallet dict as stored in the DB and passed around by callers
WalletDict = Dict[str, Any]

# Route filtering modes accepted by the API
SendRoute = str  # "Public", "Private", "Both", "PublicWithNonce", "Antimev", "AntimevWithNonce"
