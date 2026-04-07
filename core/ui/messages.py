from config import CHAINS_WALLETS, CHAIN_NATIVE_SYMBOL, CHAIN_NATIVE_DECIMALS
from core.ui.style import (
    SEP, DOT, OK, FAIL, WARN, INFO, WAIT, NET, ADDR, KEY, WALL, TOKEN,
    MONEY, GAS, SLIP, LIQ, INACT, HOLD, DATA, POOL, SETT, SEND, EDIT, WELCOME, BULL, BEAR,
)


start_message = f"{WELCOME} <b>Welcome</b>\n\nSelect an option below to begin."


def get_wallet_creation_message(chain, address, private_key):
    return (
        f"{OK} <b>Wallet Created</b>\n\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{ADDR} <b>Address:</b>\n<code>{address}</code>\n\n"
        f"{KEY} <b>Private Key:</b>\n<code>{private_key}</code>\n\n"
        f"{WARN} <b>Security Notice</b>\n"
        f"<i>Save this key now. It will not be displayed again.\n"
        f"Never share it. This key controls your funds.</i>"
    )


def wallets_message(wallets, wallet_balances=None):
    """
    Show all wallets grouped by chain.
    wallet_balances: dict with wallet addresses as keys and balance info as values
    """
    header = f"{WALL} <b>Your Wallets</b>\n\n"
    message = header
    for chain in CHAINS_WALLETS:
        chain_wallets = [w for w in wallets if w['chain'] == chain]
        if chain_wallets:
            message += f"{NET} <b>{chain.upper()}</b>\n"
            for wallet in chain_wallets:
                status = LIQ if wallet.get('is_active', False) else INACT
                message += f"{status} <code>{wallet['wallet_name']}</code>\n"
                message += f"   <code>{wallet['address']}</code>\n"

                if wallet_balances and wallet['address'] in wallet_balances:
                    balance = wallet_balances[wallet['address']]
                    symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())
                    message += f"   {MONEY} <code>{balance:.4f} {symbol}</code>\n"
                else:
                    message += f"   {MONEY} <code>Loading...</code>\n"
                message += "\n"
    return message if message != header else f"{WALL} <b>No wallets yet</b>\n\nCreate your first wallet to begin."


def wallets_message_per_chain(wallets, chain, wallet_balances=None):
    """
    Show wallets only for a specific chain.
    """
    message = f"{WALL} <b>{chain.upper()} Wallets</b>\n\n"
    chain_wallets = sorted([w for w in wallets if w['chain'] == chain], key=lambda x: x['created_at'])

    if not chain_wallets:
        return f"{WALL} <b>{chain.upper()} Wallets</b>\n\nNo wallets on this chain yet."

    symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())

    for wallet in chain_wallets:
        status = LIQ if wallet.get('is_active', False) else INACT
        message += f"{status} <b>{wallet['wallet_name']}</b>\n"
        message += f"<code>{wallet['address']}</code>\n"

        if wallet_balances and wallet['address'] in wallet_balances:
            balance = wallet_balances[wallet['address']]
            if balance is None:
                message += f"{MONEY} <b>Balance:</b> <code>Failed to fetch</code>\n\n"
            else:
                message += f"{MONEY} <b>Balance:</b> <code>{balance:.4f} {symbol}</code>\n\n"
        else:
            message += f"{MONEY} <b>Balance:</b> <code>Loading...</code>\n\n"

    return message


def wallets_chain_message():
    return f"{NET} <b>Select Network</b>\n\nChoose a chain to manage wallets."


def wallet_message(wallet, balance=None):
    chain = wallet.get('chain', 'UNKNOWN').upper()
    address = wallet.get('address', 'Not available')
    name = wallet.get('wallet_name', 'Unnamed')
    active_status = f"{LIQ} <b>Active</b>" if wallet.get('is_active', False) else f"{INACT} <b>Inactive</b>"
    symbol = CHAIN_NATIVE_SYMBOL.get(chain.lower(), chain)

    balance_text = f"<code>{balance:.4f} {symbol}</code>" if balance is not None else "<code>Loading...</code>"

    return (
        f"{WALL} <b>{name}</b>\n"
        f"{NET} <b>Network:</b> {chain}\n"
        f"{DATA} <b>Status:</b> {active_status}\n"
        f"{MONEY} <b>Balance:</b> {balance_text}\n\n"
        f"{ADDR} <b>Address:</b>\n<code>{address}</code>"
    )


def settings_chain_message():
    return f"{SETT} <b>Trading Settings</b>\n\nSelect a network to configure."


def chain_settings_message(chain):
    return f"{SETT} <b>{chain.upper()} Settings</b>\n\nSelect a parameter group."


def trade_settings_message(settings, chain, action_type):
    """
    Single text block for buy/sell settings.
    """
    if not settings:
        return f"{SETT} <b>{chain.upper()} {action_type.title()} Settings</b>\n\nNo settings configured yet."

    updated_str = settings['updated_at'].strftime('%Y-%m-%d %H:%M:%S') if settings.get('updated_at') else "N/A"
    return (
        f"{SETT} <b>{chain.upper()} {action_type.title()} Settings</b>\n\n"
        f"{LIQ} <b>Min Liquidity:</b> {settings['min_liquidity']} {chain.upper()}\n"
        f"{DATA} <b>Max Market Cap:</b> {settings['max_market_cap']} {chain.upper()}\n"
        f"{BULL} <b>Max Buy Tax:</b> {settings['max_buy_tax']}%\n"
        f"{BEAR} <b>Max Sell Tax:</b> {settings['max_sell_tax']}%\n"
        f"{GAS} <b>Gas Price:</b> {settings['gas_price']} GWEI\n"
        f"{SLIP} <b>Slippage:</b> {settings['slippage']}%\n\n"
        f"<i>Updated: {updated_str}</i>"
    )


def get_settings_main_text():
    return f"{SETT} <b>Trading Settings</b>\n\nSelect a network to configure."


def get_chain_settings_text(chain: str):
    return f"{SETT} <b>{chain.upper()} Configuration</b>\n\nSelect a parameter group."


def get_settings_parameters_text(chain: str, action_type: str,
                                 settings: dict,
                                 chain_settings_structure: list,
                                 default_settings: dict) -> str:
    """
    Generate the text showing the current values for each relevant setting on a chain.
    """
    msg = f"{SETT} <b>{chain.upper()} {action_type.title()} Configuration</b>\n\n"

    for setting in chain_settings_structure:
        if action_type == 'buy' and setting == 'max_sell_tax':
            continue
        if action_type == 'sell' and setting == 'max_buy_tax':
            continue

        display_name = setting.replace('_', ' ').title()
        value = settings.get(setting, default_settings[chain][action_type][setting])

        icon = {
            'min_liquidity': LIQ,
            'max_market_cap': DATA,
            'max_buy_tax': BULL,
            'max_sell_tax': BEAR,
            'gas_price_1': GAS,
            'gas_price_2': GAS,
            'gas_price_3': GAS,
            'slippage': SLIP,
        }.get(setting, SETT)

        if 'gas_price' in setting:
            is_svm = CHAINS_WALLETS.get(chain) == "svm"
            formatted_value = f"{float(value):.4f}" if is_svm else f"{float(value):.1f}"
        elif 'buy_amount' in setting or 'amount' in setting:
            formatted_value = f"{float(value):.3f}"
        elif setting in ['slippage', 'max_buy_tax', 'max_sell_tax']:
            formatted_value = f"{float(value):.1f}%" if setting != 'slippage' else f"{float(value):.1f}"
        elif setting in ['min_liquidity', 'max_market_cap']:
            formatted_value = f"{float(value):,.0f}"
        else:
            formatted_value = f"{float(value):.3f}"

        msg += f"{icon} <b>{display_name}:</b> <code>{formatted_value}</code>\n"

    msg += "\n<i>Tap a setting to modify.</i>"
    return msg


def get_setting_input_text(setting_name: str, current_value: float) -> str:
    help_text = {
        'min_liquidity': "Enter minimum liquidity in USD (e.g. 500.0)",
        'max_market_cap': "Enter maximum market cap in USD (e.g. 500000.0)",
        'max_buy_tax': "Enter maximum buy tax percentage (0-100)",
        'max_sell_tax': "Enter maximum sell tax percentage (0-100)",
        'gas_price': "Enter gas price in Gwei (e.g. 20)",
        'slippage': "Enter slippage tolerance percentage (0-100)",
    }.get(setting_name, "Enter new value")

    return (
        f"{EDIT} <b>Update {setting_name.replace('_', ' ').title()}</b>\n\n"
        f"{DATA} <b>Current:</b> <code>{current_value}</code>\n\n"
        f"{help_text}\n\n"
        f"Send the new value or use Back to cancel."
    )


def get_settings_error_text():
    return f"{WARN} <b>Settings Error</b>\n\n{FAIL} Unable to process. Please retry."


def get_value_error_text():
    return f"{WARN} <b>Invalid Input</b>\n\nRestart and enter a valid value."


def get_transfer_text():
    return (
        f"{SEND} <b>Transfer Funds</b>\n\n"
        f"Choose a network to begin."
    )


def get_transfer_wallets_text(wallets, chain, wallet_balances=None):
    wallets_str = wallets_message_per_chain(wallets, chain, wallet_balances)
    return (
        f"{SEND} <b>Transfer Funds</b>\n\n"
        f"Select the source wallet:\n\n"
        f"{wallets_str}"
    )


def get_transfer_wallet_text(wallet, chain, balance_decimal=None):
    balance_info = ""
    if balance_decimal is not None:
        native_symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())
        balance_info = f"{MONEY} <b>Balance:</b> {balance_decimal:.6f} {native_symbol}\n"

    return (
        f"{SEND} <b>Transfer Options</b>\n\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{ADDR} <b>Address:</b> <code>{wallet['address'][:12]}...{wallet['address'][-8:]}</code>\n"
        f"{balance_info}\n"
        f"Choose what to transfer:"
    )


def get_transfer_recipient_text(wallet, chain):
    return (
        f"{SEND} <b>Transfer Native</b>\n\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n"
        f"{ADDR} <code>{wallet['address'][:12]}...{wallet['address'][-8:]}</code>\n\n"
        f"<b>Enter recipient address:</b>"
    )


def get_transfer_amount_text(wallet, chain, recipient, balance):
    decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18)
    balance_decimal = balance / (10 ** decimals)
    native_symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())

    return (
        f"{SEND} <b>Transfer Amount</b>\n\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n"
        f"{SLIP} <b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n"
        f"{MONEY} <b>Available:</b> <code>{balance_decimal:.6f} {native_symbol}</code>\n\n"
        f"<b>Enter amount:</b>\n"
        f"<i>e.g. 0.1 or 50%</i>"
    )


def get_transfer_confirmation_text(wallet, chain, recipient, amount, balance):
    decimals = CHAIN_NATIVE_DECIMALS.get(chain, 18)
    amount_decimal = amount / (10 ** decimals)
    balance_decimal = balance / (10 ** decimals)
    native_symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())

    percentage = (float(amount) / float(balance)) * 100 if balance > 0 else 0
    return (
        f"{OK} <b>Transfer Submitted</b>\n\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n"
        f"{SLIP} <b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n"
        f"{MONEY} <b>Amount:</b> <code>{amount_decimal:.6f} {native_symbol}</code> ({percentage:.1f}%)\n\n"
        f"<i>Confirmation may take a moment.</i>"
    )


def get_transfer_error_text(error_msg: str):
    return (
        f"{WARN} <b>Transfer Failed</b>\n\n"
        f"{FAIL} {error_msg}\n\n"
        f"<i>Check inputs and retry.</i>"
    )


def get_transfer_token_address_text(wallet: dict, chain: str) -> str:
    return (
        f"{TOKEN} <b>Token Transfer</b>\n\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>Wallet:</b> {wallet['wallet_name']}\n"
        f"{ADDR} <code>{wallet['address'][:12]}...{wallet['address'][-8:]}</code>\n\n"
        f"<b>Enter token contract address:</b>"
    )


def get_transfer_token_recipient_text(wallet: dict, chain: str, token_address: str, token_info: dict) -> str:
    return (
        f"{TOKEN} <b>Token Transfer</b>\n\n"
        f"{TOKEN} <b>Token:</b> {token_info.get('name', 'Unknown')} ({token_info.get('symbol', 'Unknown')})\n"
        f"{ADDR} <b>Contract:</b> <code>{token_address[:10]}...{token_address[-6:]}</code>\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n\n"
        f"<b>Enter recipient address:</b>"
    )


def get_transfer_token_amount_text(wallet: dict, chain: str, token_address: str, token_info: dict, recipient: str, balance: int) -> str:
    decimals = token_info.get('decimals', 18)
    balance_formatted = balance / (10 ** decimals)
    symbol = token_info.get('symbol', 'tokens')

    return (
        f"{TOKEN} <b>Token Transfer Amount</b>\n\n"
        f"{TOKEN} <b>Token:</b> {token_info.get('name', 'Unknown')} ({symbol})\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n"
        f"{SLIP} <b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n"
        f"{MONEY} <b>Available:</b> {balance_formatted:.6f} {symbol}\n\n"
        f"<b>Enter amount:</b>\n"
        f"<i>e.g. 100 or 100%</i>"
    )


def get_transfer_token_confirmation_text(wallet: dict, chain: str, token_address: str, token_info: dict, recipient: str, amount: int, balance: int) -> str:
    decimals = token_info.get('decimals', 18)
    amount_formatted = amount / (10 ** decimals)
    symbol = token_info.get('symbol', 'tokens')
    percentage = (amount / balance) * 100 if balance > 0 else 0

    return (
        f"{OK} <b>Token Transfer Submitted</b>\n\n"
        f"{TOKEN} <b>Token:</b> {token_info.get('name', 'Unknown')} ({symbol})\n"
        f"{NET} <b>Network:</b> {chain.upper()}\n"
        f"{WALL} <b>From:</b> {wallet['wallet_name']}\n"
        f"{SLIP} <b>To:</b> <code>{recipient[:12]}...{recipient[-8:]}</code>\n"
        f"{MONEY} <b>Amount:</b> {amount_formatted:.6f} {symbol} ({percentage:.1f}%)\n\n"
        f"<i>Confirmation may take a moment.</i>"
    )


def get_buy_token_text():
    return (
        f"{WELCOME} <b>Buy Token</b>\n\n"
        f"<b>Enter contract address:</b>\n"
        f"Paste the token address below.\n\n"
        f"<i>Verify the address before proceeding.</i>"
    )
