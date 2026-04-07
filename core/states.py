"""
Consolidated FSM States for all bot handlers.
All StatesGroup classes are defined here to avoid duplication and enable easy imports.
"""

from aiogram.fsm.state import State, StatesGroup


class WalletStates(StatesGroup):
    """States for wallet management operations."""
    waiting_for_wallet_name = State()


class SettingsStates(StatesGroup):
    """States for settings configuration."""
    waiting_for_min_liquidity = State()
    waiting_for_max_mcap = State()
    waiting_for_max_buy_tax = State()
    waiting_for_max_sell_tax = State()
    waiting_for_slippage = State()
    waiting_for_value = State()
    waiting_for_recipient = State()
    waiting_for_amount = State()
    waiting_for_token_address = State()
    waiting_for_token_recipient = State()
    waiting_for_token_amount = State()


class SlippageStates(StatesGroup):
    """States for scan slippage adjustment."""
    waiting_for_slippage = State()


class BuyAmountStates(StatesGroup):
    """States for custom buy amount input."""
    waiting_for_amount = State()


class SellPercentageStates(StatesGroup):
    """States for custom sell percentage input."""
    waiting_for_percentage = State()


