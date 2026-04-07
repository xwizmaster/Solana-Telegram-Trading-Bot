"""Module for handling settings-related database operations."""
from typing import Dict, Any

from config import DEFAULT_SETTINGS
from db import db_handler


async def get_or_create_user_settings(user_id: int, chain: str, action_type: str) -> Dict[str, Any]:
    """
    Get user settings from the DB. If none found, create a new row with default settings.
    Returns a dictionary with settings data (including columns like 'updated_at' if present).
    """
    rows = await db_handler.get_user_settings(
        user_id=user_id,
        chain=chain,
        action_type=action_type
    )

    if rows:
        # Convert the first record to a dict
        row = rows[0]
        settings = dict(row)
    else:
        # Create defaults
        defaults = DEFAULT_SETTINGS[chain][action_type].copy()
        await db_handler.upsert_user_settings(
            user_id=user_id,
            chain=chain,
            action_type=action_type,
            **defaults
        )
        # Fetch again
        rows = await db_handler.get_user_settings(
            user_id=user_id,
            chain=chain,
            action_type=action_type
        )
        row = rows[0]
        settings = dict(row)

    return settings

async def update_user_setting(
    user_id: int,
    chain: str,
    action_type: str,
    setting: str,
    value: float
) -> Dict[str, Any]:
    """
    Update a specific setting for a user, then return the updated row as a dict.
    """
    # Ensure there's a record in the DB
    settings = await get_or_create_user_settings(user_id, chain, action_type)
    settings[setting] = value

    # Remove fields that are not settings values
    settings_copy = settings.copy()
    settings_copy.pop('user_id', None)
    settings_copy.pop('chain', None)
    settings_copy.pop('action_type', None)
    settings_copy.pop('id', None)
    settings_copy.pop('created_at', None)
    settings_copy.pop('updated_at', None)

    await db_handler.upsert_user_settings(
        user_id=user_id,
        chain=chain,
        action_type=action_type,
        **settings_copy
    )

    # Fetch the updated row to return
    rows = await db_handler.get_user_settings(
        user_id=user_id,
        chain=chain,
        action_type=action_type
    )
    if rows:
        return dict(rows[0])
    return settings  # fallback if something unusual happens

def validate_setting_value(setting: str, value: float) -> None:
    """Validate a setting value, raises ValueError if invalid."""
    if setting in ['max_buy_tax', 'max_sell_tax', 'slippage']:
        if value < 0 or value > 100:
            raise ValueError("Percentage must be between 0-100")
    else:
        # For things like min_liquidity, max_market_cap, gas_price, etc.
        if value < 0:
            raise ValueError("Value cannot be negative")
