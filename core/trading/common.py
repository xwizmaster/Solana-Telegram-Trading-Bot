"""
Common trading helper functions shared between EVM and SVM trading modules.
"""

import asyncio
import logging

from config import CHAIN_NATIVE_DECIMALS, CHAIN_NATIVE_SYMBOL
from db import db_handler
from core.globals import get_chainworks_client as _get_engine
from utils.helpers import parse_hex_int


def _engine():
    return _get_engine()


async def filter_wallets_by_balance(
    wallets: list,
    amount_in_wei: int,
    chain: str
) -> tuple[list, list]:
    """
    Filter wallets that have sufficient balance for the transaction.
    Uses parallel fetching for faster balance checks.
    
    Returns:
        tuple: (active_wallets, skipped_wallets_messages)
    """
    active_wallets, skipped_wallets = [], []
    
    # Filter to only active wallets first
    candidate_wallets = [w for w in wallets if w.get('is_active')]
    if not candidate_wallets:
        return active_wallets, skipped_wallets
    
    # Fetch all balances in parallel
    async def fetch_balance(wallet):
        try:
            balance_res = await _engine().get_wallet_balance(wallet['address'], chain)
            balance = parse_hex_int(balance_res['result']['balance'])
            return wallet, balance, None
        except Exception as e:
            return wallet, None, str(e)
    
    results = await asyncio.gather(*[fetch_balance(w) for w in candidate_wallets])
    
    for wallet, balance, error in results:
        addr = wallet['address']
        if error:
            skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: Failed to fetch balance ({error})")
        elif balance >= amount_in_wei:
            active_wallets.append(wallet)
        else:
            skipped_wallets.append(f"Wallet {addr[:6]}...{addr[-4:]}: Insufficient balance")
    
    return active_wallets, skipped_wallets


async def get_wallet_balances_snapshot(
    wallets: list,
    token_address: str,
    chain: str,
    native_decimals: int,
    token_decimals: int,
    original_wallets: list = None
) -> list:
    """
    Get current native and token balances for a list of wallets.
    
    Args:
        wallets: List of wallets to get balances for
        token_address: Token contract address
        chain: Chain identifier
        native_decimals: Decimals for native token
        token_decimals: Decimals for the token
        original_wallets: Optional original wallet list for correct indexing
    
    Returns:
        list: Balance snapshots with index, address, native_balance, token_balance
    """
    wallet_addresses = [w['address'] for w in wallets]
    native_response, token_response = await _engine().batch_get_balances(
        wallet_addresses, token_address, chain
    )
    native_balances = native_response.get('result', [])
    token_balances = token_response.get('result', [])

    # Build address to original index map if original_wallets provided
    if original_wallets:
        wallet_original_index = {w['address']: i for i, w in enumerate(original_wallets)}
    else:
        wallet_original_index = None

    return [
        {
            'index': wallet_original_index.get(wallet['address'], i) if wallet_original_index else i,
            'address': wallet['address'],
            'native_balance': parse_hex_int(native_bal['balance']) / (10 ** native_decimals),
            'token_balance': parse_hex_int(token_bal['balance']) / (10 ** token_decimals)
        }
        for i, (wallet, native_bal, token_bal) in enumerate(
            zip(wallets, native_balances, token_balances)
        )
    ]


def extract_tx_results(results: dict) -> tuple[list, bool]:
    """
    Extract transaction results from API response, handling both success and partial results.
    
    Returns:
        tuple: (tx_results_list, has_any_success)
    """
    if results.get('success') is True and results.get('result'):
        tx_results = results.get('result')
        logging.info(f"Buy - Using 'result' field: {len(tx_results)} items")
        return tx_results, True
    
    if results.get('success') is False and results.get('partialResult'):
        partial = results.get('partialResult', {})
        logging.info(f"Buy - Using 'partialResult' field: {partial}")
        
        successful_txs = partial.get('successfullySentTransactions', [])
        failed_txs = partial.get('sendFailedTransactions', [])
        logging.info(f"Buy partial results - Successful: {len(successful_txs)}, Failed: {len(failed_txs)}")
        
        return successful_txs + failed_txs, bool(successful_txs)
    
    return [], False


def process_tx_results(
    tx_results: list,
    active_wallets: list
) -> tuple[int, list, list]:
    """
    Process transaction results to count successes and collect errors.
    
    Returns:
        tuple: (success_count, error_messages, successful_wallets)
    """
    success_count, error_messages, successful_wallets = 0, [], []
    
    for i, result in enumerate(tx_results):
        if isinstance(result, dict) and (result.get('transactionHash') or result.get('transactionLogId')):
            success_count += 1
            if i < len(active_wallets):
                successful_wallets.append(active_wallets[i])
        else:
            error = result.get('error') or result.get('message') or 'Transaction failed'
            error_messages.append(f"W{i+1}: {error}")
    
    return success_count, error_messages, successful_wallets


def extract_tx_hash(result: dict) -> str:
    """
    Extract transaction hash from a result dict, checking multiple formats.
    """
    if not isinstance(result, dict):
        return 'unknown'
    
    # Try nested sentTransactions first (new API format)
    sent_txs = result.get('sentTransactions', [])
    if sent_txs and isinstance(sent_txs, list) and sent_txs:
        if isinstance(sent_txs[0], dict):
            tx_hash = sent_txs[0].get('transactionHash')
            if tx_hash:
                return tx_hash
    
    # Fallback to direct hash fields
    return result.get('transactionHash') or result.get('hash') or 'unknown'


async def record_buy_transaction(
    user_id: int,
    chain: str,
    token_address: str,
    native_spent: float,
    tokens_received: float,
    native_price: float,
    transaction_hash: str
) -> bool:
    """
    Record a buy transaction in the database with validation.
    
    Returns:
        bool: True if recorded successfully, False if skipped or failed
    """
    if native_spent <= 0:
        return False
    
    dollar_spent = native_spent * native_price
    
    # Validation: Prevent astronomical amounts
    MAX_REASONABLE_NATIVE = 1000000  # 1M native tokens max
    MAX_REASONABLE_USD = 10000000    # 10M USD max
    
    if native_spent > MAX_REASONABLE_NATIVE or dollar_spent > MAX_REASONABLE_USD or native_price <= 0:
        logging.error(
            f"Suspicious buy transaction - User: {user_id}, "
            f"Native: {native_spent}, USD: {dollar_spent}, Price: {native_price}"
        )
        return False
    
    try:
        await db_handler.insert_transaction(
            user_id=user_id,
            chain=chain,
            tx_type='buy',
            token=token_address,
            native_amount=float(native_spent),
            dollar_amount=float(dollar_spent),
            token_amount=float(tokens_received),
            transaction_hash=transaction_hash
        )
        logging.info(f"Recorded buy tx: {transaction_hash} - {native_spent:.4f} {CHAIN_NATIVE_SYMBOL[chain]}")
        return True
    except Exception as db_error:
        logging.error(f"Error recording buy transaction: {db_error}")
        return False


async def check_wallet_needs_approval(
    wallet: dict,
    required_approvals: list,
    chain: str
) -> bool:
    """
    Check if a wallet needs approval for any of the required spenders.
    
    Returns:
        bool: True if approval is needed, False if already approved
    """
    for approval in required_approvals:
        spender = approval['spender']
        token = approval['token']
        
        existing_approvals = await db_handler.get_token_approvals(
            chain=chain,
            token_address=token,
            wallet_address=wallet['address']
        )
        
        spender_approved = any(
            ea['spender_address'] == spender and ea['status'] == 'approved'
            for ea in existing_approvals
        )
        
        if not spender_approved:
            logging.info(f"[BUY] Wallet {wallet['address'][:10]}... needs approval for {spender[:10]}...")
            return True
    
    return False


def parse_approval_result(res: dict, wallet_address: str) -> tuple[bool, str, str]:
    """
    Parse an approval transaction result.
    
    Returns:
        tuple: (is_successful, tx_hash, error_message)
    """
    if not res:
        return False, None, 'No response received'
    
    # Extract transaction hash
    tx_hash = None
    sent_txs = res.get('sentTransactions', [])
    if sent_txs and isinstance(sent_txs, list) and sent_txs:
        if isinstance(sent_txs[0], dict):
            tx_hash = sent_txs[0].get('transactionHash')
    if not tx_hash:
        tx_hash = res.get('hash') or res.get('transactionHash') or res.get('transactionLogId')
    
    # Check success indicators
    explicit_success = res.get('success') is True
    already_approved = (
        (res.get('message') and 'already approved' in str(res.get('message')).lower()) or
        (res.get('status') and 'approved' in str(res.get('status')).lower()) or
        (res.get('result') and 'approved' in str(res.get('result')).lower()) or
        (res.get('result') is False and not res.get('error')) or
        'approval not needed' in str(res).lower() or
        'sufficient allowance' in str(res).lower()
    )
    no_error = not res.get('error')
    
    is_successful = bool(tx_hash) or explicit_success or already_approved or (no_error and res)
    
    logging.info(f"Approval response for {wallet_address[:10]}...: {res}")
    
    error_message = None
    if res.get('error'):
        error_message = str(res.get('error'))
    elif not is_successful:
        error_message = res.get('message') or 'Unknown approval response format'
    
    return is_successful, tx_hash, error_message


async def binary_search_sell_amount(
    chainworks_client,
    chain: str,
    token_address: str,
    wallet_address: str,
    token_balance: int,
    target_native: float,
    token_decimals: int,
    max_iterations: int = 8,
    tolerance: float = 0.02
) -> tuple[int, float]:
    """
    Binary search to find the token amount that yields target native output.
    
    AMM pricing has price impact - selling more tokens means worse price per token.
    Simple interpolation doesn't account for this, so we use binary search.
    
    Args:
        target_native: Target amount of native currency to receive
        token_balance: Total token balance (raw)
        tolerance: Acceptable deviation from target (default 2%)
        
    Returns:
        (token_amount_to_sell, expected_native_out)
    """
    from core.chain_utils import is_svm_chain
    from core.tx.svm import batch_get_sell_quotes as svm_batch_get_sell_quotes
    
    is_svm = is_svm_chain(chain)
    native_decimals = CHAIN_NATIVE_DECIMALS[chain]
    
    low = 0
    high = token_balance
    best_amount = token_balance
    best_output = 0.0
    
    for iteration in range(max_iterations):
        mid = (low + high) // 2
        if mid <= 0:
            break
            
        try:
            quote_data = [{
                "chain": chain,
                "token": token_address,
                "amountIn": str(mid),
                "wallet": wallet_address
            }]
            
            if is_svm:
                quote_response = await svm_batch_get_sell_quotes(chainworks_client, quote_data, chain=chain)
            else:
                quote_response = await chainworks_client.batch_get_sell_quotes(quote_data)
            
            quotes = quote_response.get('result', quote_response.get('partialResult', []))
            if not quotes or not quotes[0]:
                break
                
            expected_out = quotes[0].get('expectedAmountOut', 0)
            native_out = parse_hex_int(expected_out) / (10 ** native_decimals)
            
            if native_out >= target_native and (native_out - target_native) / target_native <= tolerance:
                return mid, native_out
            
            if native_out >= target_native and (best_output == 0 or native_out < best_output):
                best_amount = mid
                best_output = native_out
            
            if native_out < target_native:
                low = mid + 1
            else:
                high = mid - 1
                
        except Exception as e:
            logging.warning(f"[BINARY_SEARCH] Quote failed at iteration {iteration}: {e}")
            break
    
    if best_output > 0:
        return best_amount, best_output
    
    return token_balance, 0.0


def _fmt_mcap(value: float) -> str:
    """Format mcap value as human readable string."""
    if value >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    if value >= 1_000_000:
        return f"${value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"${value / 1_000:.1f}K"
    return f"${value:.0f}"


def _fmt_usd(value: float) -> str:
    """Format USD value with sign."""
    if abs(value) >= 1_000_000:
        return f"${value:,.0f}"
    if abs(value) >= 100:
        return f"${value:,.2f}"
    return f"${value:.2f}"


async def build_position_summary(
    user_id: int,
    chain: str,
    token_address: str,
    current_mcap: float,
    current_price_usd: float,
    native_price: float,
    is_sell: bool = False,
) -> str:
    """
    Build a position summary block to append to buy/sell completion messages.

    Shows: current mcap, avg entry mcap, total invested, position value, PnL.
    For sells it shows realized PnL; for buys it shows unrealized.

    Returns:
        str: HTML-formatted position summary, or empty string on failure.
    """
    try:
        native_sym = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())
        transactions = await db_handler.get_transactions_by_user(user_id, chain=chain)
        token_txs = [tx for tx in (transactions or []) if tx.get('token') == token_address]

        if not token_txs:
            # No history yet — just show mcap
            if current_mcap > 0:
                return f"\n\n<b><u>Position Info</u></b>\n▦ Mcap: {_fmt_mcap(current_mcap)}"
            return ""

        sorted_txs = sorted(token_txs, key=lambda x: x['timestamp'])

        # FIFO cost basis calculation
        fifo_stack = []  # [token_qty, cost_per_token_usd, native_per_token]
        total_invested_usd = 0.0
        total_invested_native = 0.0
        total_sold_usd = 0.0
        total_sold_native = 0.0
        total_tokens_bought = 0.0
        buy_prices = []  # (price_usd_per_token, weight_usd) for avg entry mcap
        realized_pnl_usd = 0.0

        for tx in sorted_txs:
            tx_type = tx['type']
            native_amt = abs(float(tx.get('native_amount', 0) or 0))
            dollar_amt = abs(float(tx.get('dollar_amount', 0) or 0))
            token_amt = abs(float(tx.get('token_amount', 0) or 0))

            if tx_type == 'buy':
                total_invested_usd += dollar_amt
                total_invested_native += native_amt
                total_tokens_bought += token_amt
                if token_amt > 0 and dollar_amt > 0:
                    cost_per = dollar_amt / token_amt
                    native_per = native_amt / token_amt
                    buy_prices.append((cost_per, dollar_amt))
                    fifo_stack.append([token_amt, cost_per, native_per])

            elif tx_type == 'sell':
                total_sold_usd += dollar_amt
                total_sold_native += native_amt
                remaining = token_amt
                while remaining > 0 and fifo_stack:
                    lot_qty, lot_cost, lot_native = fifo_stack[0]
                    if lot_qty <= remaining:
                        cost_basis_chunk = lot_qty * lot_cost
                        realized_pnl_usd += (dollar_amt * (lot_qty / token_amt) if token_amt > 0 else 0) - cost_basis_chunk
                        remaining -= lot_qty
                        fifo_stack.pop(0)
                    else:
                        cost_basis_chunk = remaining * lot_cost
                        realized_pnl_usd += (dollar_amt * (remaining / token_amt) if token_amt > 0 else 0) - cost_basis_chunk
                        fifo_stack[0][0] = lot_qty - remaining
                        remaining = 0

        # Remaining cost basis (unrealized position)
        remaining_tokens = sum(lot[0] for lot in fifo_stack)
        remaining_cost_usd = sum(lot[0] * lot[1] for lot in fifo_stack)

        # Avg entry mcap: weighted average buy price → ratio to current price → scale current mcap
        avg_entry_mcap = 0.0
        if buy_prices and current_price_usd > 0 and current_mcap > 0:
            total_weight = sum(w for _, w in buy_prices)
            if total_weight > 0:
                weighted_avg_price = sum(p * w for p, w in buy_prices) / total_weight
                price_ratio = weighted_avg_price / current_price_usd
                avg_entry_mcap = price_ratio * current_mcap

        # Current position value (for buys / partial sells)
        position_value_usd = remaining_tokens * current_price_usd if current_price_usd > 0 else 0
        unrealized_pnl_usd = position_value_usd - remaining_cost_usd

        # Build summary lines
        lines = ["\n\n<b><u>Position Info</u></b>"]

        if current_mcap > 0:
            lines.append(f"▦ Mcap: {_fmt_mcap(current_mcap)}")

        if avg_entry_mcap > 0:
            lines.append(f"▹ Avg Entry: {_fmt_mcap(avg_entry_mcap)}")

        if total_invested_usd > 0:
            lines.append(f"↗ Invested: {_fmt_usd(total_invested_usd)} ({total_invested_native:.4f} {native_sym})")

        if is_sell:
            if total_sold_usd > 0:
                lines.append(f"∎ Sold: {_fmt_usd(total_sold_usd)} ({total_sold_native:.4f} {native_sym})")
            if abs(realized_pnl_usd) > 0.001:
                pnl_pct = (realized_pnl_usd / total_invested_usd * 100) if total_invested_usd > 0 else 0
                marker = "▲" if realized_pnl_usd >= 0 else "▼"
                lines.append(f"{marker} Realized PnL: {_fmt_usd(realized_pnl_usd)} ({pnl_pct:+.1f}%)")
            # Show remaining position if partial sell
            if remaining_tokens > 0 and position_value_usd > 0:
                u_pnl_pct = (unrealized_pnl_usd / remaining_cost_usd * 100) if remaining_cost_usd > 0 else 0
                u_marker = "▲" if unrealized_pnl_usd >= 0 else "▼"
                lines.append(f"◆ Remaining: {_fmt_usd(position_value_usd)} ({u_marker} {u_pnl_pct:+.1f}%)")
        else:
            # Buy — show unrealized PnL for total position
            if position_value_usd > 0:
                lines.append(f"◆ Position Value: {_fmt_usd(position_value_usd)}")
            if remaining_cost_usd > 0 and abs(unrealized_pnl_usd) > 0.001:
                pnl_pct = (unrealized_pnl_usd / remaining_cost_usd * 100) if remaining_cost_usd > 0 else 0
                marker = "▲" if unrealized_pnl_usd >= 0 else "▼"
                lines.append(f"{marker} Unrealized PnL: {_fmt_usd(unrealized_pnl_usd)} ({pnl_pct:+.1f}%)")

        if len(lines) <= 1:
            return ""

        return "\n".join(lines)

    except Exception as e:
        logging.debug(f"Failed to build position summary for {token_address[:10]}: {e}")
        return ""
