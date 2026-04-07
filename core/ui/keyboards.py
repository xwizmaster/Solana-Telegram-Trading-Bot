from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from config import CHAINS_WALLETS, CHAIN_SETTINGS_STRUCTURE,CHAIN_NATIVE_SYMBOL, DEFAULT_SETTINGS
from db import db_handler

def _add_back_button(keyboard: list, callback_data: str) -> None:
    """Add a back button to a keyboard list"""
    keyboard.append([InlineKeyboardButton(text="← Back", callback_data=callback_data)
    , InlineKeyboardButton(text="× Close", callback_data="close")])


def get_start_keyboard():
    """
    Main menu keyboard example.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Buy Token", callback_data="buy_token"),
            ],
            [
                InlineKeyboardButton(text="Settings", callback_data="settings"),
                InlineKeyboardButton(text="Wallets", callback_data="wallets"),
            ],
            [
                InlineKeyboardButton(text="Withdraw", callback_data="transfer"),
                InlineKeyboardButton(text="× Close", callback_data="close"),
            ]
        ]
    )

#region wallet keyboards
def get_wallets_chains_keyboard():
    inline_keyboard = []
    chains = list(CHAINS_WALLETS.keys())  # Convert dictionary keys to list
    for i in range(0, len(chains), 2):
        row = [InlineKeyboardButton(text=f"{chains[i].upper()}", callback_data=f"wallets_{chains[i]}")]
        if i + 1 < len(chains):
            row.append(InlineKeyboardButton(text=f"{chains[i+1].upper()}", callback_data=f"wallets_{chains[i+1]}"))
        inline_keyboard.append(row)
    _add_back_button(inline_keyboard, "mainmenu")  # Return to main menu
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def get_wallets_id_keyboard(wallets):
    inline_keyboard = []
    
    # Sort wallets by creation date to ensure consistent ordering
    wallets = sorted(wallets, key=lambda x: x['created_at'])

    for i in range(0, len(wallets), 2):
        row = [InlineKeyboardButton(
            text=f"{(wallets[i]['wallet_name'] or 'Unnamed').title()}",
            callback_data=f"wallet_{wallets[i]['id']}"
        )]
        if i + 1 < len(wallets):
            row.append(InlineKeyboardButton(
                text=f"{(wallets[i+1]['wallet_name'] or 'Unnamed').title()}",
                callback_data=f"wallet_{wallets[i+1]['id']}"
            ))
        inline_keyboard.append(row)

    # Suppose you allow up to 5 wallets
    if len(wallets) < 5:
        # Use the first wallet's chain or default 'eth' if no wallets
        chain = wallets[0]['chain'] if wallets else 'eth'
        inline_keyboard.append([
            InlineKeyboardButton(
                text="+ New Wallet",
                callback_data=f"generate_wallet_{chain}"
            )
        ])

    _add_back_button(inline_keyboard, "wallets")
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def wallet_management_keyboard(index_id, chain=None):
    keyboard = [
        [
            InlineKeyboardButton(text="Rename", callback_data=f"rename_{index_id}"),
            InlineKeyboardButton(text="Delete", callback_data=f"delete_{index_id}"),
        ]
    ]
    if chain:
        _add_back_button(keyboard, f"wallets_{chain}")
    else:
        _add_back_button(keyboard, "wallets")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

#endregion

#region settings keyboards
def get_back_keyboard(callback_data: str) -> InlineKeyboardMarkup:
    """Keyboard with a single Back button."""
    keyboard = []
    _add_back_button(keyboard, callback_data)
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_settings_chains_keyboard() -> InlineKeyboardMarkup:
    """Get keyboard with chain options for settings."""
    keyboard = []
    chains = list(CHAINS_WALLETS.keys())
    for i in range(0, len(chains), 2):
        row = [InlineKeyboardButton(
            text=f"{chains[i].title()} Settings",
            callback_data=f"settings-{chains[i]}"
        )]
        if i + 1 < len(chains):
            row.append(InlineKeyboardButton(
                text=f"{chains[i+1].title()} Settings",
                callback_data=f"settings-{chains[i+1]}"
            ))
        keyboard.append(row)
    _add_back_button(keyboard, "mainmenu")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_chain_settings_keyboard(chain: str) -> InlineKeyboardMarkup:
    """Keyboard for chain-specific settings based on available configuration."""
    keyboard = []
    
    # Only add buttons for settings types that exist in CHAIN_SETTINGS_STRUCTURE
    if chain in CHAIN_SETTINGS_STRUCTURE:
        settings_config = CHAIN_SETTINGS_STRUCTURE[chain]
        
        if 'buy' in settings_config:
            keyboard.append([InlineKeyboardButton(text="Trade Config", callback_data=f"settings-{chain}-buy")])

        if 'sell' in settings_config:
            keyboard.append([InlineKeyboardButton(text="Sell Config", callback_data=f"settings-{chain}-sell")])
    
    _add_back_button(keyboard, "settings")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_settings_parameters_keyboard(chain: str, action_type: str) -> InlineKeyboardMarkup:
    """Keyboard for adjusting specific parameters (slippage, etc.)."""
    keyboard = []
    settings_structure = CHAIN_SETTINGS_STRUCTURE[chain][action_type]
    filtered_settings = [s for s in settings_structure if not 
                        (action_type == 'buy' and s == 'max_sell_tax') and not
                        (action_type == 'sell' and s == 'max_buy_tax')]

    for i in range(0, len(filtered_settings), 2):
        row = []
        setting = filtered_settings[i]
        display_name = setting.replace('_', ' ').title()
        row.append(InlineKeyboardButton(
            text=display_name,
            callback_data=f"settings-{chain}-{action_type}-{setting}"
        ))

        if i + 1 < len(filtered_settings):
            setting = filtered_settings[i + 1]
            display_name = setting.replace('_', ' ').title()
            row.append(InlineKeyboardButton(
                text=display_name,
                callback_data=f"settings-{chain}-{action_type}-{setting}"
            ))
        keyboard.append(row)

    _add_back_button(keyboard, f"settings-{chain}")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)
#endregion

#region transfer keyboards

def get_transfer_chains_keyboard():
    keyboard = []
    chains = list(CHAINS_WALLETS.keys())
    for i in range(0, len(chains), 2):
        row = [InlineKeyboardButton(
            text=f"{chains[i].upper()}",
            callback_data=f"transfer-chain-{chains[i]}"
        )]
        if i + 1 < len(chains):
            row.append(InlineKeyboardButton(
                text=f"{chains[i+1].upper()}",
                callback_data=f"transfer-chain-{chains[i+1]}"
            ))
        keyboard.append(row)
    _add_back_button(keyboard, "mainmenu")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def get_transfer_wallets_keyboard(wallets, chain):
    keyboard = []
    for i in range(0, len(wallets), 2):
        row = [InlineKeyboardButton(
            text=f"{(wallets[i]['wallet_name'] or 'Unnamed').title()}",
            callback_data=f"transfer-wallet-{wallets[i]['id']}"
        )]
        if i + 1 < len(wallets):
            row.append(InlineKeyboardButton(
                text=f"{(wallets[i+1]['wallet_name'] or 'Unnamed').title()}",
                callback_data=f"transfer-wallet-{wallets[i+1]['id']}"
            ))
        keyboard.append(row)
    _add_back_button(keyboard, "transfer")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def get_transfer_wallet_keyboard(wallet,chain):
    keyboard = []
    # Transfer native and token buttons plus back and close
    keyboard.append([
        InlineKeyboardButton(text="Send Native", callback_data=f"transfer-native-{wallet['id']}"),
        InlineKeyboardButton(text="Send Token", callback_data=f"transfer-token-{wallet['id']}-{chain}")
    ])
    _add_back_button(keyboard, f"transfer-chain-{chain}")
    return InlineKeyboardMarkup(inline_keyboard=keyboard)
#endregion

#region manual scan keyboards

#endregion
async def get_evm_scan_keyboard(user_id, chain, gas_selected = 1):

    # Retrieve wallets (though they are not used directly in the keyboard layout in this design)
    wallets = await db_handler.get_wallets_by_user(user_id, chain)
    wallets.sort(key=lambda x: x['created_at'], reverse=False)
    # Retrieve buy settings
    settings = await db_handler.get_user_settings(user_id, chain, action_type='buy')
    if settings and len(settings) > 0:
        user_setting = settings[0]
        slippage = user_setting.get('slippage', '5%')
        gas_price_1 = user_setting.get('gas_price_1', '10')
        gas_price_2 = user_setting.get('gas_price_2', '20')
        gas_price_3 = user_setting.get('gas_price_3', '30')
        gas_prices = [gas_price_1, gas_price_2, gas_price_3]
        # Expecting buy amounts to be stored as separate keys; provide defaults if not present
        buy_amounts_row1 = [
            user_setting.get('buy_amount_1', '1'),
            user_setting.get('buy_amount_2', '2'),
            user_setting.get('buy_amount_3', '3'),
            user_setting.get('buy_amount_4', '4')
        ]
        buy_amounts_row2 = [
            user_setting.get('buy_amount_5', '5'),
            user_setting.get('buy_amount_6', '6'),
            user_setting.get('buy_amount_7', '7')
        ]
        #sell_percentages = user_setting.get('sell_percentages', ['25%', '50%', '75%', '100%', 'X%'])
        sell_percentages = ['25%', '50%', '75%', '100%', 'X%']
    else:
        # Use default values if no settings found - get from chain-specific defaults
        chain_defaults = DEFAULT_SETTINGS.get(chain, {}).get('buy', {})
        slippage = f"{chain_defaults.get('slippage', 5)}%"
        gas_prices = [
            str(chain_defaults.get('gas_price_1', 10)),
            str(chain_defaults.get('gas_price_2', 20)), 
            str(chain_defaults.get('gas_price_3', 30))
        ]
        buy_amounts_row1 = [
            str(chain_defaults.get('buy_amount_1', 1)),
            str(chain_defaults.get('buy_amount_2', 2)),
            str(chain_defaults.get('buy_amount_3', 3)),
            str(chain_defaults.get('buy_amount_4', 4))
        ]
        buy_amounts_row2 = [
            str(chain_defaults.get('buy_amount_5', 5)),
            str(chain_defaults.get('buy_amount_6', 6)),
            str(chain_defaults.get('buy_amount_7', 7))
        ]
        sell_percentages = ['25%', '50%', '75%', '100%', 'X%']

    # Build keyboard layout
    keyboard = []
    # Row 1: Refresh button +slippage
    keyboard.append([InlineKeyboardButton(text="↻ Refresh", callback_data="refresh")]+[InlineKeyboardButton(text=f"Slip {slippage}%", callback_data="slippage")])

    # Row 3: GAS row
    keyboard.append([InlineKeyboardButton(text="⚡ Gas",callback_data="#")]+[InlineKeyboardButton(text=f"{'●' if (i+1)==gas_selected else ''}{price:.1f}", callback_data=f"gas_{i+1}") for i, price in enumerate(gas_prices)])

    # Row 4: Buy amounts row 1
    keyboard.append([InlineKeyboardButton(text="► BUY", callback_data="#")])
    keyboard.append([InlineKeyboardButton(text=f"{amount:.3f} {CHAIN_NATIVE_SYMBOL[chain]}", callback_data=f"buy_amount_{amount:.3f}") for amount in buy_amounts_row1])

    # Row 5: Buy amounts row 2
    keyboard.append([InlineKeyboardButton(text=f"{amount:.3f} {CHAIN_NATIVE_SYMBOL[chain]}", callback_data=f"buy_amount_{amount:.3f}") for amount in buy_amounts_row2]+[InlineKeyboardButton(text=f"X {CHAIN_NATIVE_SYMBOL[chain]}", callback_data="buy_amount_x")])

    # Row 6: SELL button
    keyboard.append([InlineKeyboardButton(text="◄ SELL", callback_data="#")])

    # Row 7: Sell percentages
    keyboard.append([InlineKeyboardButton(text=percentage, callback_data=f"sell_percentage_{percentage}") for percentage in sell_percentages])

    # Row 8: Wallets with active/inactive status
    wallet_buttons = []
    for idx, wallet in enumerate(wallets, start=1):
        # Assuming 'active' is a boolean field in the wallet dictionary
        is_active = wallet.get('is_active', False)
        status_marker = '●' if is_active else '○'
        wallet_buttons.append(InlineKeyboardButton(
            text=f"W{idx} {status_marker}",
            callback_data=f"toggle_wallet_{wallet['id']}"
        ))
    keyboard.append(wallet_buttons)

    return InlineKeyboardMarkup(inline_keyboard=keyboard)

async def get_svm_scan_keyboard(user_id, chain='sol', gas_selected=1):
    """
    Generate keyboard for SVM (Solana) token scans.
    Similar to EVM keyboard but adapted for Solana.
    """
    # Retrieve wallets
    wallets = await db_handler.get_wallets_by_user(user_id, chain)
    wallets.sort(key=lambda x: x['created_at'], reverse=False)

    # Retrieve buy settings
    settings = await db_handler.get_user_settings(user_id, chain, action_type='buy')
    if settings and len(settings) > 0:
        user_setting = settings[0]
        slippage = user_setting.get('slippage', 5)
        # SVM uses priority fees in SOL, not gwei
        gas_price_1 = user_setting.get('gas_price_1', 0.001)
        gas_price_2 = user_setting.get('gas_price_2', 0.005)
        gas_price_3 = user_setting.get('gas_price_3', 0.01)
        gas_prices = [gas_price_1, gas_price_2, gas_price_3]
        # Buy amounts in SOL
        buy_amounts_row1 = [
            user_setting.get('buy_amount_1', 0.1),
            user_setting.get('buy_amount_2', 0.25),
            user_setting.get('buy_amount_3', 0.5),
            user_setting.get('buy_amount_4', 1.0)
        ]
        buy_amounts_row2 = [
            user_setting.get('buy_amount_5', 2.0),
            user_setting.get('buy_amount_6', 5.0),
            user_setting.get('buy_amount_7', 10.0)
        ]
        sell_percentages = ['25%', '50%', '75%', '100%', 'X%']
    else:
        # Use default values if no settings found
        chain_defaults = DEFAULT_SETTINGS.get(chain, {}).get('buy', {})
        slippage = chain_defaults.get('slippage', 5)
        gas_prices = [
            chain_defaults.get('gas_price_1', 0.001),
            chain_defaults.get('gas_price_2', 0.005),
            chain_defaults.get('gas_price_3', 0.01)
        ]
        buy_amounts_row1 = [
            chain_defaults.get('buy_amount_1', 0.1),
            chain_defaults.get('buy_amount_2', 0.25),
            chain_defaults.get('buy_amount_3', 0.5),
            chain_defaults.get('buy_amount_4', 1.0)
        ]
        buy_amounts_row2 = [
            chain_defaults.get('buy_amount_5', 2.0),
            chain_defaults.get('buy_amount_6', 5.0),
            chain_defaults.get('buy_amount_7', 10.0)
        ]
        sell_percentages = ['25%', '50%', '75%', '100%', 'X%']

    # Build keyboard layout
    keyboard = []
    
    # Row 1: Refresh + Slippage
    keyboard.append([
        InlineKeyboardButton(text="↻ Refresh", callback_data="refresh"),
        InlineKeyboardButton(text=f"Slip {slippage}%", callback_data="slippage")
    ])

    # Row 2: Gas (priority fee for Solana)
    keyboard.append([
        InlineKeyboardButton(text="⚡ Gas", callback_data="#")
    ] + [
        InlineKeyboardButton(
            text=f"{'●' if (i+1)==gas_selected else ''}{price:.3f}",
            callback_data=f"gas_{i+1}"
        ) for i, price in enumerate(gas_prices)
    ])

    # Row 3: Buy label
    keyboard.append([InlineKeyboardButton(text="► BUY", callback_data="#")])
    
    # Row 4: Buy amounts row 1
    keyboard.append([
        InlineKeyboardButton(
            text=f"{float(amount):.3f} SOL",
            callback_data=f"buy_amount_{float(amount):.3f}"
        ) for amount in buy_amounts_row1
    ])

    # Row 5: Buy amounts row 2 + custom
    keyboard.append([
        InlineKeyboardButton(
            text=f"{float(amount):.3f} SOL",
            callback_data=f"buy_amount_{float(amount):.3f}"
        ) for amount in buy_amounts_row2
    ] + [InlineKeyboardButton(text="X SOL", callback_data="buy_amount_x")])

    # Row 6: Sell label
    keyboard.append([InlineKeyboardButton(text="◄ SELL", callback_data="#")])

    # Row 7: Sell percentages
    keyboard.append([
        InlineKeyboardButton(text=percentage, callback_data=f"sell_percentage_{percentage}")
        for percentage in sell_percentages
    ])

    # Row 8: Wallets with active/inactive status
    wallet_buttons = []
    for idx, wallet in enumerate(wallets, start=1):
        is_active = wallet.get('is_active', False)
        status_marker = '●' if is_active else '○'
        wallet_buttons.append(InlineKeyboardButton(
            text=f"W{idx} {status_marker}",
            callback_data=f"toggle_wallet_{wallet['id']}"
        ))
    keyboard.append(wallet_buttons)

    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def get_refresh_scan_keyboard(user_id, message_id):
    return