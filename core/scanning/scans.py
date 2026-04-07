import sys
import os
# Append the parent directory to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from api_interfaces.chainworks import ChainworksEngine as ChainworksClient
from config import CHAINS_WALLETS,CHAIN_NATIVE_DECIMALS,CHAIN_NATIVE_SYMBOL,WRAPPED_NATIVE_ADDRESSES
import asyncio
from utils.helpers import format_number, format_number_no_decimals,get_native_price
from db import db_handler
import traceback

from core.ui.style import (
    SEP, DOT, OK, WARN, NET, WALL, MONEY, LIQ, INACT, HOLD, POOL, BULL, WELCOME,
)

from core.tx.svm import get_wallet_balance as svm_get_wallet_balance
from core.tx.svm import get_token_balance as svm_get_token_balance
from core.tx.svm import get_token_report as svm_get_token_report


async def format_scan_data_evm(scan_data:dict,user_id,message_id,native_price,chainworks_client):
    chain = scan_data['chain']
    mcap = scan_data['marketCapUSD']
    decimals = scan_data['decimals']
    
    # Handle liquidity data - updated for new API structure
    deepest_pool = scan_data['liquidity']['deepestPool']
    backing_token = deepest_pool['backingToken']
    
    # Check if backing token is the main wrapped native for this chain
    is_wrapped_native = backing_token.lower() == WRAPPED_NATIVE_ADDRESSES.get(chain, '').lower()
    
    # Use native price only for wrapped native tokens, otherwise treat as $1 (stablecoin)
    price_multiplier = native_price if is_wrapped_native else 1.0
    
    liq = int(deepest_pool['backingReserve'],16)/10**CHAIN_NATIVE_DECIMALS[chain]*price_multiplier
    token_reserve = int(deepest_pool['tokenReserve'],16)/10**decimals
    pair = deepest_pool['pair']
    
    # Handle token data
    burned = int(scan_data['burned'],16)
    total_supply = int(scan_data['totalSupply'],16)
    token_address = scan_data['address']
    name = scan_data['name']
    symbol = scan_data['symbol']
    
    # Format symbol
    if not symbol.startswith('$'):
        symbol = f"${symbol}"
        
    # Helper function to safely parse hex limit values
    def parse_hex_limit(hex_value):
        """Parse hex limit value, handling various data types safely"""
        try:
            if hex_value is None:
                return total_supply
            if isinstance(hex_value, str):
                return int(hex_value, 16)
            elif isinstance(hex_value, int):
                return hex_value
            else:
                return 0
        except (ValueError, TypeError):
            return total_supply  # Default to total supply if parsing fails
    
    # Calculate limits (use defaults for missing fields in new API)
    limits = scan_data.get('limits', {})
    transfer_limit = parse_hex_limit(limits.get('transferUpperLimit', total_supply))/total_supply
    buy_limit = parse_hex_limit(limits.get('buyUpperLimit', total_supply))/total_supply
    sell_limit = parse_hex_limit(limits.get('sellUpperLimit', total_supply))/total_supply
    wallet_limit = parse_hex_limit(limits.get('walletUpperLimit', total_supply))/total_supply
    
    # Calculate taxes with negative hex value handling
    def parse_hex_tax(hex_value):
        """Parse hex tax value, handling negative values like '0x-64'"""
        try:
            if hex_value is None:
                return 0
            if not isinstance(hex_value, str):
                return 0
            if hex_value.startswith('0x-'):
                # Handle negative hex values
                return -int(hex_value[3:], 16) / 100
            else:
                return int(hex_value, 16) / 100
        except (ValueError, TypeError):
            return 0  # Default to 0 if parsing fails
    
    tax = scan_data.get('tax', {})
    buy_tax = parse_hex_tax(tax.get('buyTaxBps', '0x0'))
    sell_tax = parse_hex_tax(tax.get('sellTaxBps', '0x0'))
    transfer_tax = parse_hex_tax(tax.get('transferTaxBps', '0x0'))  # Default to 0 if not provided
    # Scan Report Format (minimal/clean)
    scan_report = f"{WELCOME} <b>{symbol}</b> {DOT} {name}\n"
    scan_report += f"{NET} {chain.upper()} {DOT} <code>{token_address}</code>\n"
    scan_report += f"<a href='https://dexscreener.com/{chain}/{token_address}'>Chart</a>\n"
    scan_report += f"{SEP}\n\n"

    # Market metrics
    scan_report += f"{MONEY} MCap: <u>{format_number(mcap)}</u>\n"
    scan_report += f"{LIQ} Liq: {format_number(liq)} <i>({liq/mcap*100:.1f}%)</i>\n"

    # Price information
    price_usd = scan_data.get('priceUSD', 0)
    if price_usd > 0:
        scan_report += f"Price: ${price_usd:.8f}\n"
    scan_report += "\n"

    # Tax information
    tax_marker = OK if (buy_tax == 0 and sell_tax == 0) else WARN if (buy_tax < 5 and sell_tax < 5) else BULL
    scan_report += f"Tax: {tax_marker} Buy <b>{buy_tax:.1f}%</b> {DOT} Sell <b>{sell_tax:.1f}%</b> {DOT} Xfer <b>{transfer_tax:.1f}%</b>\n\n"

    # Limits
    limit_parts = []
    if buy_limit != 1 or sell_limit != 1 or transfer_limit != 1:
        limit_parts.append(f"Tx B{buy_limit*100:.1f}/S{sell_limit*100:.1f}/X{transfer_limit*100:.1f}%")
    if wallet_limit != 1:
        limit_parts.append(f"Wallet {wallet_limit*100:.1f}%")
    limits_text = f" {DOT} ".join(limit_parts) if limit_parts else "None"
    scan_report += f"Limits: {limits_text}\n\n"
    
    # Wallet Display Section
    wallets = await db_handler.get_wallets_by_user(user_id, chain)
    if wallets:
        wallets.sort(key=lambda x: x['created_at'], reverse=False)

        scan_report += f"{WALL} <b>Wallets</b>\n"

        # Prepare coroutines for all wallet balance fetches
        native_balance_tasks = [
            chainworks_client.get_wallet_balance(wallet['address'], chain)
            for wallet in wallets
        ]
        token_balance_tasks = [
            chainworks_client.get_token_balance(wallet['address'], token_address, chain)
            for wallet in wallets
        ]
        
        # Fetch all balances concurrently
        native_balances, token_balances = await asyncio.gather(
            asyncio.gather(*native_balance_tasks),
            asyncio.gather(*token_balance_tasks)
        )
        
        # Prepare sell quotes for wallets with non-zero token balances
        wallets_with_tokens = []
        sell_quote_data = []
        
        for wallet, token_bal in zip(wallets, token_balances):
            token_balance = int(token_bal['result']['balance'], 16)
            if token_balance > 0:
                wallets_with_tokens.append(wallet)
                sell_quote_data.append({
                    "chain": chain,
                    "token": token_address,
                    "amountIn": str(token_balance),  # Raw token balance in wei
                    "wallet": wallet['address']
                })
        
        # Get sell quotes for wallets with tokens
        sell_quotes = []
        if sell_quote_data:
            try:
                quotes_response = await chainworks_client.batch_get_sell_quotes(sell_quote_data)
                if quotes_response.get('success') and quotes_response.get('result'):
                    sell_quotes = quotes_response['result']
                elif quotes_response.get('partialResult'):
                    sell_quotes = quotes_response['partialResult']
            except Exception as e:
                sell_quotes = []
        
        # Create a mapping of wallet address to sell quote
        quote_map = {}
        for i, wallet in enumerate(wallets_with_tokens):
            if i < len(sell_quotes) and sell_quotes[i]:
                # The sell_quotes are already the result objects, not wrapped in success/result
                quote_map[wallet['address']] = sell_quotes[i]
        
        for i, (wallet, native_bal, token_bal) in enumerate(zip(wallets, native_balances, token_balances), 1):
            native_balance = int(native_bal['result']['balance'], 16)/10**CHAIN_NATIVE_DECIMALS[chain]
            token_balance = int(token_bal['result']['balance'], 16)/10**decimals
            
            # Calculate token value in native currency using sell quotes
            token_value_native = 0
            
            if token_balance > 0 and wallet['address'] in quote_map:
                quote = quote_map[wallet['address']]
                if quote and quote.get('expectedAmountOut'):
                    # Convert expected ETH/BNB output to decimal (hex to int)
                    token_value_native = int(quote['expectedAmountOut'], 16) / 10**CHAIN_NATIVE_DECIMALS[chain]
            
            # Calculate percentage of total supply (as before)
            token_balance_percentage = (token_balance / (total_supply/10**decimals)) * 100
            
            # Format percentage display based on rules
            if token_balance_percentage > 1:
                percentage_str = f"{token_balance_percentage:.3f}%"  # Up to 3 decimals if >1%
            else:
                percentage_str = f"{token_balance_percentage:.2f}%"  # 2 decimals if ≤1%
            
            # Wallet line formatting
            balance_marker = HOLD if token_balance > 0 else INACT

            if token_balance > 0:
                if token_value_native > 0:
                    scan_report += f"  {balance_marker} <b>W{i}:</b> {native_balance:.3f} {CHAIN_NATIVE_SYMBOL[chain]} {DOT} <i>{token_value_native:.3f} {CHAIN_NATIVE_SYMBOL[chain]} ({percentage_str})</i>\n"
                else:
                    scan_report += f"  {balance_marker} <b>W{i}:</b> {native_balance:.3f} {CHAIN_NATIVE_SYMBOL[chain]} {DOT} <i>{percentage_str} {symbol}</i>\n"
            else:
                scan_report += f"  {balance_marker} <b>W{i}:</b> {native_balance:.3f} {CHAIN_NATIVE_SYMBOL[chain]} {DOT} <i>0 {symbol}</i>\n"

        scan_report += "\n"
    
    # Calculate price - updated for new API structure
    deepest_pool = scan_data['liquidity']['deepestPool']
    liq_type = deepest_pool['type']
    
    price = None
    if liq_type == 1:
        # Uniswap V2 style calculation
        price = liq/token_reserve
    elif liq_type == 2:
        # Uniswap V3 style calculation
        Q96 = 2**96
        sqrt_price = int(deepest_pool['sqrtPriceX96'],16)
        is_token0 = deepest_pool['isToken0']
        if is_token0:
            price = ((sqrt_price / Q96) ** 2) * native_price
        else:
            price = 1/((sqrt_price / Q96) ** 2) * native_price
    elif liq_type == 3:
        # Type 3 pool (custom DEX) - use V2-style calculation
        price = liq/token_reserve
    else:
        # Fallback for unknown pool types - use V2-style calculation
        price = liq/token_reserve if token_reserve > 0 else None
    
    # Pool information
    scan_report += f"{POOL} <b>Pool</b>\n"
    pool_type_name = {1: 'Uniswap V2', 2: 'Uniswap V3', 3: 'PreBond'}.get(liq_type, f'Type {liq_type}')
    scan_report += f"  {pool_type_name} {DOT} <code>{pair}</code>\n"

    other_pools = scan_data['liquidity'].get('otherPools', [])
    if other_pools:
        scan_report += f"  +{len(other_pools)} pools\n"

    status = 'manual'
    
    # Extract required approvals from deepest pool
    required_approvals = deepest_pool.get('requiredApprovals', [])
    
    # Also include possibleApprovals (includes Permit2 for V3 pools)
    possible_approvals = deepest_pool.get('possibleApprovals', [])
    if possible_approvals:
        # Merge possible approvals, avoiding duplicates
        existing_spenders = {a.get('spender', '').lower() for a in required_approvals}
        for pa in possible_approvals:
            if pa.get('spender', '').lower() not in existing_spenders:
                required_approvals.append(pa)
    
    return scan_report, token_address, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals

async def get_evm_scan(token_address:str,user_id,message_id,chainworks_client):
    try:
        chains = list(CHAINS_WALLETS.keys())
        evm_chains = [chain for chain in chains if CHAINS_WALLETS[chain] == 'evm']
        scan_data = None
        found_chain = evm_chains[0] if evm_chains else 'eth'  # Default to eth if no EVM chains found
        
        # Create batch request for all chains
        batch_requests = [
            {
                "path": "/evm/token/report",
                "arg": {"chain": chain, "token": token_address}
            }
            for chain in evm_chains
        ]
        
        # Execute batch request to find token on chains
        response = await chainworks_client.batch_requests(batch_requests)
        
        if not response:
            # Return with default chain to prevent KeyError
            return "Was not able to scan this token, contact an Admin if the problem persists.", token_address, None, None, None, None, None, None, None, found_chain, None
            
        if response.get('success') == False:
            if response.get('partialResult'):
                response = response.get('partialResult')
                for i, result in enumerate(response):
                    if result.get('success') == True:
                        scan_data = result.get('result')
                        found_chain = evm_chains[i] if i < len(evm_chains) else found_chain
                        break
        elif response.get('success'):
            results = response.get('result', [])
            if results:
                # Find first successful result (same logic as partialResult)
                for i, result in enumerate(results):
                    if result and isinstance(result, dict) and result.get('success') == True:
                        scan_data = result.get('result')
                        found_chain = evm_chains[i] if i < len(evm_chains) else found_chain
                        break
            
        if not scan_data:
            # Return with found_chain to prevent KeyError
            return "Was not able to scan this token, contact an Admin if the problem persists.", token_address, None, None, None, None, None, None, None, found_chain, None, []
        print(scan_data,flush=True)
        # Get native price for the found chain
        native_price = await get_native_price(found_chain,chainworks_client)
            
        return await format_scan_data_evm(scan_data,user_id,message_id,native_price,chainworks_client)
    except Exception as e:
        # Always return a valid chain to prevent downstream errors
        default_chain = 'eth'
        traceback.print_exc()
        return f"Was not able to scan this token, contact an Admin if the problem persists.", token_address, None, None, None, None, None, None, None, default_chain, None, []

async def get_svm_scan(token_address: str, user_id, message_id, chainworks_client):
    """
    Scan a Solana token and return formatted report.
    Signature matches get_evm_scan for consistency.
    """
    chain = 'sol'  # Default SVM chain
    try:
        
        
        response = await svm_get_token_report(chainworks_client, token_address, chain)
        
        if not response.get('success'):
            error_msg = response.get('error', {})
            if isinstance(error_msg, dict):
                error_text = error_msg.get('message', 'Unknown error')
            else:
                error_text = str(error_msg)
            return f"Was not able to scan this token: {error_text}", token_address, None, None, None, None, None, None, None, chain, None, []
        
        scan_data = response.get('result')
        if not scan_data:
            return "Was not able to scan this token, no data returned.", token_address, None, None, None, None, None, None, None, chain, None, []
        
        # Get SOL price for USD calculations
        native_price = await get_native_price(chain, chainworks_client)
        
        return await format_scan_data_svm(scan_data, user_id, message_id, native_price, chainworks_client)
        
    except Exception as e:
        traceback.print_exc()
        return f"Was not able to scan this token, contact an Admin if the problem persists.", token_address, None, None, None, None, None, None, None, chain, None, []


async def format_scan_data_svm(scan_data: dict, user_id, message_id, native_price, chainworks_client):
    """
    Format SVM token scan data into a beautiful report.
    """
    chain = 'sol'
    
    # Extract basic token info - SVM uses 'token' field not 'address'
    token_address = scan_data.get('token', scan_data.get('address', ''))
    name = scan_data.get('name', 'Unknown').strip() or 'Unknown'
    symbol = scan_data.get('symbol', '').strip() or 'TOKEN'
    decimals = int(scan_data.get('decimals', 6))  # Solana tokens typically use 6 decimals
    
    # Format symbol - ensure we have a valid symbol
    if not symbol.startswith('$'):
        symbol = f"${symbol}"
    
    # Extract supply info - totalSupply is in hex format
    total_supply_raw = scan_data.get('totalSupply', '0')
    if isinstance(total_supply_raw, str):
        if total_supply_raw.startswith('0x'):
            total_supply = int(total_supply_raw, 16)
        else:
            total_supply = int(total_supply_raw) if total_supply_raw.isdigit() else 0
    else:
        total_supply = int(total_supply_raw) if total_supply_raw else 0
    
    # Extract market data - these are direct numbers in SVM response
    mcap = scan_data.get('marketCapUSD', 0)
    if isinstance(mcap, str):
        mcap = float(mcap) if mcap else 0
    else:
        mcap = float(mcap) if mcap else 0
    
    price_usd = scan_data.get('priceUSD', 0)
    if isinstance(price_usd, str):
        price_usd = float(price_usd) if price_usd else 0
    else:
        price_usd = float(price_usd) if price_usd else 0
    
    # Extract liquidity data - handle null liquidity for tokens without pools
    liquidity = scan_data.get('liquidity') or {}
    deepest_pool = liquidity.get('deepestPool') or {}
    
    # Calculate liquidity in USD - backingReserve is hex
    liq_raw = deepest_pool.get('backingReserve', '0')
    if isinstance(liq_raw, str):
        if liq_raw.startswith('0x'):
            liq_lamports = int(liq_raw, 16)
        else:
            liq_lamports = int(liq_raw) if liq_raw.isdigit() else 0
    else:
        liq_lamports = int(liq_raw) if liq_raw else 0
    
    # Handle None native_price gracefully
    if native_price is None:
        native_price = 0
    liq = (liq_lamports / 10**9) * native_price  # Convert lamports to SOL then to USD
    
    # Pool type is a string in SVM (e.g., "MeteoraDLMM", "PumpSwap", "Raydium")
    pool_type = deepest_pool.get('type', 'Unknown')
    lp_address = deepest_pool.get('lp', '')  # Liquidity pool address
    
    # Scan Report Format (minimal/clean)
    scan_report = f"{WELCOME} <b>{symbol}</b> {DOT} {name}\n"
    scan_report += f"{NET} SOLANA {DOT} <code>{token_address}</code>\n"
    scan_report += f"<a href='https://dexscreener.com/solana/{token_address}'>Dex</a> {DOT} <a href='https://birdeye.so/token/{token_address}?chain=solana'>Birdeye</a>\n"
    scan_report += f"{SEP}\n\n"

    # Market metrics
    scan_report += f"{MONEY} MCap: <u>{format_number(mcap)}</u>\n"
    if mcap > 0:
        liq_percentage = (liq / mcap * 100) if mcap > 0 else 0
        scan_report += f"{LIQ} Liq: {format_number(liq)} <i>({liq_percentage:.1f}%)</i>\n"
    else:
        scan_report += f"{LIQ} Liq: {format_number(liq)}\n"

    # Price information
    if price_usd > 0:
        scan_report += f"Price: ${price_usd:.10f}\n"
    scan_report += "\n"

    # Pool information
    scan_report += f"{POOL} <b>Pool</b>\n"
    if lp_address:
        lp_display = f"{lp_address[:16]}..." if len(lp_address) > 16 else lp_address
        scan_report += f"  {pool_type} {DOT} <code>{lp_display}</code>\n"
    else:
        scan_report += f"  {pool_type}\n"

    other_pools = liquidity.get('otherPools') or []
    if other_pools:
        scan_report += f"  +{len(other_pools)} pools\n"
    scan_report += "\n"

    # Wallet Display Section
    wallets = await db_handler.get_wallets_by_user(user_id, chain)
    if wallets:
        wallets.sort(key=lambda x: x['created_at'], reverse=False)

        scan_report += f"{WALL} <b>Wallets</b>\n"

        # Fetch all balances concurrently
        native_balance_tasks = [
            svm_get_wallet_balance(chainworks_client, wallet['address'], chain)
            for wallet in wallets
        ]
        token_balance_tasks = [
            svm_get_token_balance(chainworks_client, wallet['address'], token_address, chain)
            for wallet in wallets
        ]
        
        native_balances, token_balances = await asyncio.gather(
            asyncio.gather(*native_balance_tasks),
            asyncio.gather(*token_balance_tasks)
        )
        
        for i, (wallet, native_bal, token_bal) in enumerate(zip(wallets, native_balances, token_balances), 1):
            # Parse native balance
            native_raw = native_bal.get('result', {}).get('balance', 0)
            if isinstance(native_raw, str):
                if native_raw.startswith('0x'):
                    native_lamports = int(native_raw, 16)
                else:
                    native_lamports = int(native_raw) if native_raw.isdigit() else 0
            else:
                native_lamports = int(native_raw) if native_raw else 0
            native_balance = native_lamports / 10**9  # Convert lamports to SOL
            
            # Parse token balance
            token_raw = token_bal.get('result', {}).get('balance', 0)
            if isinstance(token_raw, str):
                if token_raw.startswith('0x'):
                    token_units = int(token_raw, 16)
                else:
                    token_units = int(token_raw) if token_raw.isdigit() else 0
            else:
                token_units = int(token_raw) if token_raw else 0
            token_balance = token_units / (10 ** decimals)
            
            # Calculate percentage of total supply
            token_balance_percentage = (token_balance / (total_supply / 10**decimals)) * 100 if total_supply > 0 else 0
            
            # Format percentage display
            if token_balance_percentage > 1:
                percentage_str = f"{token_balance_percentage:.3f}%"
            else:
                percentage_str = f"{token_balance_percentage:.2f}%"
            
            # Format token balance in human-readable format (e.g., 1.22M)
            token_balance_formatted = format_number(token_balance)
            
            # Wallet line formatting
            balance_marker = HOLD if token_balance > 0 else INACT

            if token_balance > 0:
                scan_report += f"  {balance_marker} <b>W{i}:</b> {native_balance:.3f} SOL {DOT} <i>{token_balance_formatted} ({percentage_str})</i>\n"
            else:
                scan_report += f"  {balance_marker} <b>W{i}:</b> {native_balance:.3f} SOL {DOT} <i>0 {symbol}</i>\n"

    status = 'manual'
    
    # Required approvals (empty for SVM - no approvals needed)
    required_approvals = []
    
    return scan_report, token_address, price_usd, lp_address, symbol, name, mcap, liq, status, chain, decimals, required_approvals

async def main():
    token_address = "0x7ad16874759348F04B6B6119463D66C07aE54899"
    # Connect before making requests
    evm_scan = await get_evm_scan(token_address,1000,"asdsad",123)
    print(evm_scan)

if __name__ == "__main__":
    asyncio.run(main())