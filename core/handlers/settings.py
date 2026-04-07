"""
Settings management handlers - configure buy/sell settings per chain.
"""

import logging
import traceback

from aiogram import Router
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext

from config import CHAIN_SETTINGS_STRUCTURE, DEFAULT_SETTINGS
from core.globals import get_bot
from core.states import SettingsStates
from core.ui.messages import (
    get_settings_main_text,
    get_chain_settings_text,
    get_settings_parameters_text,
    get_setting_input_text,
    get_settings_error_text,
    get_value_error_text
)
from core.ui.keyboards import (
    get_settings_chains_keyboard,
    get_chain_settings_keyboard,
    get_settings_parameters_keyboard,
    get_back_keyboard
)
from core.settings import (
    get_or_create_user_settings,
    update_user_setting,
    validate_setting_value
)

logger = logging.getLogger(__name__)

router = Router(name="settings")


@router.callback_query(lambda c: c.data == "settings")
async def cb_settings(callback: CallbackQuery):
    """Handle main settings menu."""
    try:
        keyboard = get_settings_chains_keyboard()
        await callback.message.edit_text(
            get_settings_main_text(),
            reply_markup=keyboard
        )
    except Exception as e:
        logging.error(f"Error in cb_settings: {e}")
        await callback.answer("Error. Retry.", show_alert=True)


@router.callback_query(lambda c: c.data and c.data.startswith("settings-"))
async def cb_settings_handler(callback: CallbackQuery, state: FSMContext):
    """
    Handle all settings-related callbacks:
    - settings-[chain]
    - settings-[chain]-[action]
    - settings-[chain]-[action]-[setting]
    """
    try:
        await callback.answer()
        parts = callback.data.split("-")

        # Always clear the previous state so we start fresh
        await state.clear()

        # 1) settings_[chain]
        if len(parts) == 2:
            chain = parts[1]
            keyboard = get_chain_settings_keyboard(chain)
            await callback.message.edit_text(
                get_chain_settings_text(chain),
                reply_markup=keyboard
            )

        # 2) settings_[chain]_[action]  (e.g. settings_eth_buy)
        elif len(parts) == 3:
            chain = parts[1]
            action_type = parts[2]

            try:
                settings = await get_or_create_user_settings(
                    user_id=callback.from_user.id,
                    chain=chain,
                    action_type=action_type
                )

                msg = get_settings_parameters_text(
                    chain=chain,
                    action_type=action_type,
                    settings=settings,
                    chain_settings_structure=CHAIN_SETTINGS_STRUCTURE[chain][action_type],
                    default_settings=DEFAULT_SETTINGS
                )

                keyboard = get_settings_parameters_keyboard(chain, action_type)
                await callback.message.edit_text(msg, reply_markup=keyboard)

            except Exception as e:
                traceback.print_exc()
                logging.error(f"DB error in settings handler: {e}")
                await callback.message.edit_text(
                    get_settings_error_text(),
                    reply_markup=get_back_keyboard("settings")
                )

        # 3) settings_[chain]_[action]_[setting]
        elif len(parts) == 4:
            chain = parts[1]
            action_type = parts[2]
            setting = parts[3]

            # Move user into FSM for next message
            await state.set_state(SettingsStates.waiting_for_value)
            await state.update_data(setting=setting, chain=chain, action_type=action_type, callback_message=callback.message)

            try:
                settings = await get_or_create_user_settings(
                    user_id=callback.from_user.id,
                    chain=chain,
                    action_type=action_type
                )
                current_value = settings.get(setting, DEFAULT_SETTINGS[chain][action_type][setting])

                msg = get_setting_input_text(setting, current_value)
                keyboard = get_back_keyboard(f"settings-{chain}-{action_type}")

                await callback.message.edit_text(msg, reply_markup=keyboard)

            except Exception as e:
                logging.error(f"DB error in set_setting: {e}")
                await state.clear()
                await callback.message.edit_text(
                    get_settings_error_text(),
                    reply_markup=get_back_keyboard(f"settings-{chain}-{action_type}")
                )

    except Exception as e:
        logging.error(f"Error in cb_settings_handler: {e}")
        await callback.answer("Error. Retry.", show_alert=True)


@router.message(SettingsStates.waiting_for_value)
async def process_setting_value(message: Message, state: FSMContext):
    """
    Capture the user's numeric input for the chosen setting
    and update the database.
    """
    bot = get_bot()
    chain = None
    action_type = None

    try:
        data = await state.get_data()
        setting = data['setting']
        chain = data['chain']
        action_type = data['action_type']
        callback_message = data['callback_message']

        # Convert user input to float
        value = float(message.text.strip())
        # Validate
        validate_setting_value(setting, value)

        # Update in DB
        settings = await update_user_setting(
            user_id=message.from_user.id,
            chain=chain,
            action_type=action_type,
            setting=setting,
            value=value
        )

        # Clear the state
        await state.clear()

        # Build updated text & keyboard
        msg = get_settings_parameters_text(
            chain=chain,
            action_type=action_type,
            settings=settings,
            chain_settings_structure=CHAIN_SETTINGS_STRUCTURE[chain][action_type],
            default_settings=DEFAULT_SETTINGS
        )
        keyboard = get_settings_parameters_keyboard(chain, action_type)

        # Remove user input message from chat
        await message.delete()

        # Edit the bot's previous message
        await callback_message.edit_text(
            text=msg,
            reply_markup=keyboard
        )

    except ValueError as e:
        # User typed invalid numeric input - clear state and provide feedback
        data = await state.get_data()
        chain = data.get('chain', 'unknown')
        action_type = data.get('action_type', 'unknown')
        await state.clear()  # Clear state so user can try again

        keyboard = get_back_keyboard(f"settings-{chain}-{action_type}")
        await bot.send_message(
            message.chat.id,
            get_value_error_text(),
            reply_markup=keyboard
        )
        
        # Delete user's invalid input message
        try:
            await message.delete()
        except:
            pass
        
        await state.clear()
    except Exception as e:
        traceback.print_exc()
        logging.error(f"Error in process_setting_value: {e}")
        await state.clear()
        await bot.send_message(
            message.chat.id,
            "Internal error. Retry.",
            reply_markup=get_back_keyboard(f"settings-{chain}-{action_type}")
        )
