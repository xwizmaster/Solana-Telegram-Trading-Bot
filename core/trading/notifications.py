"""
Telegram notification builder for transaction status updates.
"""

import logging
from typing import Callable

from config import CHAIN_NATIVE_DECIMALS, CHAIN_NATIVE_SYMBOL
from core.trading.helpers import get_explorer_urls, format_address, convert_wei_to_native
from core.ui.style import (
    SEP, DOT, OK, FAIL, WARN, WAIT, NET, WALL, TOKEN, MONEY, BLOCK,
)

logger = logging.getLogger(__name__)


async def create_telegram_notification_callback(
    send_message_func: Callable,
) -> Callable:
    """
    Create a callback for sending Telegram notifications when transactions are mined.
    """

    async def telegram_callback(
        tx_log_id: str,
        status: str,
        tx_hash: str,
        block_number: int,
        error: dict,
        user_data: dict,
    ):
        try:
            user_id = user_data.get("user_id")
            chat_id = user_data.get("chat_id")
            request_metadata = user_data.get("request_metadata", {})

            if not user_id or not chat_id:
                return

            operation = request_metadata.get("operation", "unknown")
            chain = request_metadata.get("chain", "unknown")

            wallet = request_metadata.get("wallet", "Unknown")
            if isinstance(wallet, dict):
                wallet_address = wallet.get("address", "Unknown")
            else:
                wallet_address = wallet

            explorer = get_explorer_urls(chain)
            formatted_wallet = format_address(wallet_address, 12)

            if status == "succeeded":
                message = _build_success_message(
                    operation, chain, wallet_address, formatted_wallet,
                    explorer, tx_hash, block_number, request_metadata,
                )
            elif status in ("failed", "error", "timedout"):
                message = _build_failure_message(
                    operation, chain, wallet_address, formatted_wallet,
                    explorer, tx_hash, error, status,
                )
            else:
                return

            await send_message_func(chat_id, message, parse_mode="HTML", disable_web_page_preview=True)

        except Exception as exc:
            logger.error(f"Error sending Telegram notification for transaction {tx_log_id}: {exc}")

    return telegram_callback


# ---------------------------------------------------------------------------
# Private builders
# ---------------------------------------------------------------------------

_OP_TITLES = {
    "approve": "Approval Confirmed",
    "buy": "Buy Executed",
    "sell": "Sell Executed",
    "transfer_token": "Token Sent",
    "transfer_eth": "Transfer Sent",
}


def _build_success_message(
    operation: str,
    chain: str,
    wallet_address: str,
    formatted_wallet: str,
    explorer: dict,
    tx_hash: str,
    block_number: int,
    metadata: dict,
) -> str:
    title = _OP_TITLES.get(operation, "Transaction Confirmed")
    tx_link = (
        f"<a href='{explorer['tx_url']}{tx_hash}'>{format_address(tx_hash, 16)}</a>"
        if tx_hash else "N/A"
    )
    wallet_link = f"<a href='{explorer['address_url']}{wallet_address}'>{formatted_wallet}</a>"

    lines = [
        f"{OK} <b>{title}</b>",
        SEP,
        f"{NET} {chain.upper()} {DOT} {WALL} {wallet_link}",
    ]

    if operation == "approve":
        approval = metadata.get("approval", {})
        token_address = (
            approval.get("token", metadata.get("token_address", "Unknown"))
            if isinstance(approval, dict)
            else metadata.get("token_address", "Unknown")
        )
        formatted_token = format_address(token_address, 14)
        lines.append(
            f"{TOKEN} <a href='{explorer['token_url']}{token_address}'>{formatted_token}</a>"
        )

    elif operation == "buy":
        token_address = metadata.get("token_address", "Unknown")
        amount = metadata.get("amount", "Unknown")
        formatted_token = format_address(token_address, 14)
        native_amount = convert_wei_to_native(str(amount), chain)
        lines.append(
            f"{TOKEN} <a href='{explorer['token_url']}{token_address}'>{formatted_token}</a>"
        )
        lines.append(f"{MONEY} {native_amount}")

    elif operation == "sell":
        token_address = metadata.get("token_address", "Unknown")
        amount = metadata.get("amount", "Unknown")
        native_received = metadata.get("native_received")
        token_decimals = metadata.get("token_decimals", 18)
        formatted_token = format_address(token_address, 14)
        lines.append(
            f"{TOKEN} <a href='{explorer['token_url']}{token_address}'>{formatted_token}</a>"
        )
        sold_line = _format_token_amount(f"{MONEY} Sold:", amount, token_decimals)
        if sold_line:
            lines.append(sold_line.rstrip("\n"))
        if native_received and native_received != "Unknown":
            try:
                lines.append(f"{MONEY} Received: {convert_wei_to_native(str(native_received), chain)}")
            except (ValueError, TypeError):
                native_symbol = CHAIN_NATIVE_SYMBOL.get(chain, chain.upper())
                lines.append(f"{MONEY} Received: {native_received} {native_symbol}")

    elif operation == "transfer_token":
        token_address = metadata.get("token_address", "Unknown")
        recipient = metadata.get("recipient", "Unknown")
        amount = metadata.get("amount", "Unknown")
        token_decimals = metadata.get("token_decimals", 18)
        formatted_token = format_address(token_address, 14)
        formatted_recipient = format_address(recipient, 12)
        lines.append(
            f"{TOKEN} <a href='{explorer['token_url']}{token_address}'>{formatted_token}</a>"
        )
        lines.append(
            f"To: <a href='{explorer['address_url']}{recipient}'>{formatted_recipient}</a>"
        )
        amt_line = _format_token_amount(f"{MONEY} Amount:", amount, token_decimals)
        if amt_line:
            lines.append(amt_line.rstrip("\n"))

    elif operation == "transfer_eth":
        recipient = metadata.get("recipient", "Unknown")
        amount = metadata.get("amount", "Unknown")
        formatted_recipient = format_address(recipient, 12)
        native_amount = convert_wei_to_native(str(amount), chain)
        lines.append(
            f"To: <a href='{explorer['address_url']}{recipient}'>{formatted_recipient}</a>"
        )
        lines.append(f"{MONEY} {native_amount}")

    else:
        lines.append(f"Op: {operation}")

    lines.append(f"{BLOCK} Block {block_number} {DOT} {tx_link}")
    return "\n".join(lines)


def _build_failure_message(
    operation: str,
    chain: str,
    wallet_address: str,
    formatted_wallet: str,
    explorer: dict,
    tx_hash: str,
    error,
    status: str,
) -> str:
    if isinstance(error, dict):
        error_msg = error.get("message", "Unknown error")
    elif error:
        error_msg = str(error)
    else:
        error_msg = "Transaction failed"

    wallet_link = f"<a href='{explorer['address_url']}{wallet_address}'>{formatted_wallet}</a>"
    tx_link = (
        f"<a href='{explorer['tx_url']}{tx_hash}'>{format_address(tx_hash, 16)}</a>"
        if tx_hash else ""
    )

    is_tracking_error = "tracking" in error_msg.lower() or status == "timedout"
    if is_tracking_error and tx_hash:
        return (
            f"{WAIT} <b>Transaction Sent</b>\n"
            f"{SEP}\n"
            f"{NET} {chain.upper()} {DOT} {WALL} {wallet_link}\n"
            f"Op: {operation}\n"
            f"{tx_link}\n"
            f"Status: pending confirmation"
        )

    lines = [
        f"{FAIL} <b>Transaction Failed</b>",
        SEP,
        f"{NET} {chain.upper()} {DOT} {WALL} {wallet_link}",
        f"Op: {operation}",
    ]
    if tx_link:
        lines.append(tx_link)
    lines.append(f"Error: {error_msg}")
    return "\n".join(lines)


def _format_token_amount(label: str, amount, token_decimals: int) -> str:
    """Format a token amount and return a line like ``{label} 1.234567``."""
    try:
        if amount != "Unknown":
            token_float = float(amount) / (10 ** token_decimals)
            if token_float >= 1:
                formatted = f"{token_float:.6f}".rstrip("0").rstrip(".")
            else:
                formatted = f"{token_float:.8f}".rstrip("0").rstrip(".")
            return f"{label} {formatted}\n"
    except (ValueError, TypeError):
        pass
    return f"{label} {amount}\n"
