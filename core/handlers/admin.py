"""
Admin handlers - statistics and debug commands for administrators.
"""

import logging
import traceback

from aiogram import Router
from aiogram.types import Message
from aiogram.filters import Command

from db import db_handler
from config import ADMIN_IDS
from core.globals import get_chainworks_client
from utils.helpers import get_native_price

router = Router(name="admin")

# Stats time period configuration
STATS_PERIODS = {
    None: "All Time",
    'day': "Past 24 Hours",
    'week': "Past 7 Days",
    'month': "Past 30 Days"
}


def format_volume_stats(chain_stats, total_stats, time_period_text):
    """Format volume statistics for display"""
    if not chain_stats and not total_stats:
        return f"**Volume Statistics — {time_period_text}**\n\nNo data."

    msg = f"**Volume Statistics — {time_period_text}**\n\n"

    if total_stats:
        msg += (f"**Global Totals:**\n"
                f"USD Volume: ${total_stats['total_usd_volume']:,.2f}\n"
                f"Transactions: {total_stats['transaction_count']:,}\n"
                f"Unique Users: {total_stats['unique_users']:,}\n\n")

    if chain_stats:
        msg += "**By Chain:**\n"
        for stat in chain_stats:
            msg += (f"**{stat['chain'].upper()}:**\n"
                    f"  ${stat['total_usd_volume']:,.2f} USD\n"
                    f"  {stat['total_native_volume']:.4f} Native\n"
                    f"  {stat['transaction_count']:,} txs\n\n")
    return msg


async def _handle_stats_command(message: Message, period: str = None):
    """Common handler for all stats commands"""
    if message.from_user.id not in ADMIN_IDS:
        await message.reply("Admin only.")
        return
    try:
        chain_stats = await db_handler.get_volume_stats_by_chain(period)
        total_stats = await db_handler.get_total_volume_stats(period)
        stats_msg = format_volume_stats(chain_stats, total_stats, STATS_PERIODS.get(period, "All Time"))
        await message.reply(stats_msg, parse_mode='Markdown')
    except Exception as e:
        logging.error(f"Error in stats command: {e}")
        await message.reply("Stats error.")


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    await _handle_stats_command(message, None)


@router.message(Command("stats_day"))
async def cmd_stats_day(message: Message):
    await _handle_stats_command(message, 'day')


@router.message(Command("stats_week"))
async def cmd_stats_week(message: Message):
    await _handle_stats_command(message, 'week')


@router.message(Command("stats_month"))
async def cmd_stats_month(message: Message):
    await _handle_stats_command(message, 'month')


@router.message(Command("debug_tx"))
async def cmd_debug_transactions(message: Message):
    """Admin-only command to debug suspicious transactions"""
    if message.from_user.id not in ADMIN_IDS:
        await message.reply("Admin only.")
        return
    
    chainworks_client = get_chainworks_client()
    
    try:
        query = """
            SELECT user_id, chain, type, native_amount, dollar_amount, token_amount, timestamp, transaction_hash
            FROM user_transactions 
            WHERE dollar_amount > 1000000 OR native_amount > 1000000
            ORDER BY dollar_amount DESC LIMIT 15
        """
        suspicious_txs = await db_handler.execute_query(query, fetch=True)
        
        msg = "**Suspicious Transactions:**\n\n"

        if suspicious_txs:
            chains_data = {}
            for tx in suspicious_txs:
                chains_data.setdefault(tx['chain'].upper(), []).append(tx)

            for chain, txs in chains_data.items():
                msg += f"**{chain} ({len(txs)}):**\n"
                for tx in txs[:5]:
                    msg += (f"  - User {tx['user_id']} - {tx['type'].upper()}\n"
                            f"    ${tx['dollar_amount']:,.2f} | {tx['native_amount']:.8f}\n"
                            f"    {tx['transaction_hash'][:16]}...\n")
                msg += "\n"
        else:
            msg += "None found.\n\n"

        msg += "**Native Prices:**\n"
        for chain in ['eth', 'base', 'bsc']:
            try:
                price = await get_native_price(chain, chainworks_client)
                msg += f"  - {chain.upper()}: ${price:.2f}\n"
            except:
                msg += f"  - {chain.upper()}: error\n"
        
        await message.reply(msg, parse_mode='Markdown')
    except Exception as e:
        logging.error(f"Error in debug_tx: {e}")
        await message.reply("Debug error.")
