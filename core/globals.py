"""
Global shared instances for the bot application.
This module provides centralized access to bot, dispatcher, and API clients
to avoid circular imports when handlers are split into separate modules.
"""

from typing import Optional

from aiogram import Bot
from api_interfaces.chainworks import ChainworksEngine

# ---- Single bot instance (set once at startup) ----
_bot: Optional[Bot] = None

# ChainworksEngine — single shared instance, created in bot.py main()
_engine: Optional[ChainworksEngine] = None


def set_engine(engine: ChainworksEngine):
    """Set the shared ChainworksEngine instance. Called once at startup."""
    global _engine
    _engine = engine


def get_engine() -> ChainworksEngine:
    """Get the shared ChainworksEngine instance."""
    return _engine


def set_bot(bot_instance: Bot):
    """Set the bot instance. Called once at startup."""
    global _bot
    _bot = bot_instance


def get_bot() -> Bot:
    """Get the bot instance."""
    return _bot


# ---- Backwards-compat alias ----
def get_chainworks_client() -> ChainworksEngine:
    """Get the Chainworks engine (backwards-compat alias for get_engine)."""
    return _engine


def __getattr__(name):
    if name == "chainworks_client":
        return _engine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Callback registry for avoiding circular imports
_callbacks = {}


def register_callback(name: str, func):
    """Register a callback function by name."""
    _callbacks[name] = func


async def call_callback(name: str, *args, **kwargs):
    """Call a registered callback by name."""
    if name in _callbacks:
        return await _callbacks[name](*args, **kwargs)
    return None
