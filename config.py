FEE_RECIPIENT = "0xe0D2C11BE641188A8b417749d6A0566be2A4BD93"
FEE_RECIPIENT_SOL = "4dKFuJ4VwP6SayuHiN6ojf8Ec6KhyiNPL2PsHCHhuNBg"
EXPLORER_TX_LINKS={
    "eth": "https://etherscan.io/tx/",
    "sol": "https://solscan.io/tx/",
    "bsc": "https://bscscan.com/tx/",
    "base": "https://basescan.org/tx/",
}

EXPLORER_ADDRESS_LINKS={
    "eth": "https://etherscan.io/address/",
    "sol": "https://solscan.io/account/",
    "bsc": "https://bscscan.com/address/",
    "base": "https://basescan.org/address/",
}

EXPLORER_TOKEN_LINKS={
    "eth": "https://etherscan.io/token/",
    "sol": "https://solscan.io/token/",
    "bsc": "https://bscscan.com/token/",
    "base": "https://basescan.org/token/",
}

DEXSCREENER_CHART_LINKS={
    "eth": "https://dexscreener.com/ethereum/",
    "bsc": "https://dexscreener.com/bsc/",
    "base": "https://dexscreener.com/base/",
    "sol": "https://dexscreener.com/solana/"
}

ADMIN_IDS = [285319950]

CHAINS_WALLETS = {
    "eth": "evm",
    "sol": "svm",
    "base": "evm",
    "bsc": "evm"

    }

MAX_WALLETS_PER_CHAIN = 5


# Default settings for user configurations per chain
DEFAULT_SETTINGS = {
    'eth': {
        'buy': {
            'min_liquidity': 500.0,
            'max_market_cap': 500000.0,
            'max_buy_tax': 50.0,
            'gas_price_1': 3,
            'gas_price_2': 5,
            'gas_price_3': 10,
            'slippage': 5.0,
            'buy_amount_1': 0.01,
            'buy_amount_2': 0.025,
            'buy_amount_3': 0.05,
            'buy_amount_4': 0.1,
            'buy_amount_5': 0.25,
            'buy_amount_6': 0.5,
            'buy_amount_7': 1.0
        },
        'sell': {
            'min_liquidity': 500.0,
            'max_market_cap': 500000.0,
            'max_sell_tax': 2.0,
            'slippage': 5.0,
            'gas_price_1': 3,
            'gas_price_2': 5,
            'gas_price_3': 10,
            'buy_amount_1': 0.25,
            'buy_amount_2': 0.5,
            'buy_amount_3': 0.75,
            'buy_amount_4': 1.0,
        }
    },
    'base': {
        'buy': {
            'min_liquidity': 500.0,
            'max_market_cap': 500000.0,
            'max_buy_tax': 50.0,
            'gas_price_1': 0.1,
            'gas_price_2': 0.2,
            'gas_price_3': 0.5,
            'slippage': 5.0,
            'buy_amount_1': 0.01,
            'buy_amount_2': 0.025,
            'buy_amount_3': 0.05,
            'buy_amount_4': 0.1,
            'buy_amount_5': 0.25,
            'buy_amount_6': 0.5,
            'buy_amount_7': 1.0
        },
        'sell': {
            'min_liquidity': 500.0,
            'max_market_cap': 500000.0,
            'max_sell_tax': 2.0,
            'slippage': 5.0,
            'gas_price_1': 0.1,
            'gas_price_2': 0.2,
            'gas_price_3': 0.5,
            'buy_amount_1': 0.25,
            'buy_amount_2': 0.5,
            'buy_amount_3': 0.75,
            'buy_amount_4': 1.0,
        }
    },
    'bsc': {
        'buy': {
            'min_liquidity': 500.0,
            'max_market_cap': 500000.0,
            'max_buy_tax': 50.0,
            'gas_price_1': 1,
            'gas_price_2': 2,
            'gas_price_3': 3,
            'slippage': 5.0,
            'buy_amount_1': 0.01,
            'buy_amount_2': 0.025,
            'buy_amount_3': 0.05,
            'buy_amount_4': 0.1,
            'buy_amount_5': 0.25,
            'buy_amount_6': 0.5,
            'buy_amount_7': 1.0
        },
        'sell': {
            'min_liquidity': 500.0,
            'max_market_cap': 500000.0,
            'max_sell_tax': 2.0,
            'slippage': 5.0,
            'gas_price_1': 1,
            'gas_price_2': 2,
            'gas_price_3': 3,
            'buy_amount_1': 0.25,
            'buy_amount_2': 0.5,
            'buy_amount_3': 0.75,
            'buy_amount_4': 1.0,
        }
    },
    'sol': {
        'buy': {
            'min_liquidity': 300.0,
            'max_market_cap': 300000.0,
            'gas_price_1': 0.001,
            'gas_price_2': 0.005,
            'gas_price_3': 0.01,
            'buy_amount_1': 0.01,
            'buy_amount_2': 0.025,
            'buy_amount_3': 0.05,
            'buy_amount_4': 0.1,
            'buy_amount_5': 0.25,
            'buy_amount_6': 0.5,
            'buy_amount_7': 1.0,
            'slippage': 5.0
        },
        'sell': {
            'min_liquidity': 300.0,
            'max_market_cap': 300000.0,
            'gas_price_1': 0.001,
            'gas_price_2': 0.005,
            'gas_price_3': 0.01,
            'slippage': 5.0
        }
    }
}

# Settings structure per chain
CHAIN_SETTINGS_STRUCTURE = {
    'eth': {
        'buy': ['gas_price_1', 'gas_price_2', 'gas_price_3', 'slippage', 'buy_amount_1', 'buy_amount_2', 'buy_amount_3', 'buy_amount_4', 'buy_amount_5', 'buy_amount_6', 'buy_amount_7'],
    },
    'sol': {
        'buy': ['gas_price_1', 'gas_price_2', 'gas_price_3', 'slippage', 'buy_amount_1', 'buy_amount_2', 'buy_amount_3', 'buy_amount_4', 'buy_amount_5', 'buy_amount_6', 'buy_amount_7'],
        #'sell': ['slippage', 'gas_price_1', 'gas_price_2', 'gas_price_3']
    },
    'base': {
        'buy': ['gas_price_1', 'gas_price_2', 'gas_price_3', 'slippage', 'buy_amount_1', 'buy_amount_2', 'buy_amount_3', 'buy_amount_4', 'buy_amount_5', 'buy_amount_6', 'buy_amount_7'],
    },
    'bsc': {
        'buy': ['gas_price_1', 'gas_price_2', 'gas_price_3', 'slippage', 'buy_amount_1', 'buy_amount_2', 'buy_amount_3', 'buy_amount_4', 'buy_amount_5', 'buy_amount_6', 'buy_amount_7'],
    },
}

CHAIN_NATIVE_DECIMALS = {
    "eth": 18,
    "sol": 9,
    "bsc": 18,
    "base": 18
}

CHAIN_NATIVE_SYMBOL = {
    "eth": "ETH",
    "sol": "SOL",
    "bsc": "BNB",
    "base": "ETH"
}

PUBLIC_PRIVATE_MAP={
    "eth": "Private",
    "bsc": "Private",
    "base": "Public",
    "sol": "Antimev"
}

MAX_APPROVAL_AMOUNT = str(2**256-1)

SPENDER_ADDRESS = {
    "eth": "0x80a64c6D7f12C47B7c66c5B4E20E72bc1FCd5d9e",
    "base": "0x013bb8a204499523ddF717e0aBAA14E6dC849060",
    "bsc": "0x80a64c6D7f12C47B7c66c5B4E20E72bc1FCd5d9e"  # BSC spender address
}

WRAPPED_NATIVE_ADDRESSES = {
    "eth": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",  # WETH
    "bsc": "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c",  # WBNB
    "base": "0x4200000000000000000000000000000000000006",  # WETH on Base
}

USDC_SOL = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"