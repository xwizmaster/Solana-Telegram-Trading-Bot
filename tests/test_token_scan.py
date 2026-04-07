"""
Test script for SVM Token Scan

Run this to test the token scanning functionality for Solana tokens
Usage: python test_token_scan.py
"""

import asyncio
import sys
import os
import json

# Add parent directory to path for imports
parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, parent_dir)
os.chdir(parent_dir)

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from api_interfaces.chainworks import ChainworksEngine
from core.tx.svm import get_token_report as svm_get_token_report
from core.scanning.scans import get_svm_scan


async def test_token_scan(token_address: str):
    """Test token scan with real data"""
    
    print(f"🧪 Testing SVM Token Scan...")
    print(f"📍 Token Address: {token_address}")
    print("=" * 60)
    
    # Initialize the engine
    api_url = os.getenv('CHAINWORKS_API_URL', '')
    auth_token = os.getenv('CHAINWORKS_API_AUTH_TOKEN', '')
    chainworks_client = ChainworksEngine(api_url=api_url, auth_token=auth_token)
    await chainworks_client.connect()
    chain = 'sol'
    
    try:
        # Get token report
        print("\n📡 Fetching token report from API...")
        response = await svm_get_token_report(chainworks_client, token_address, chain)
        
        print("\n📦 Raw API Response:")
        print("-" * 60)
        print(json.dumps(response, indent=2, default=str))
        print("-" * 60)
        
        if not response.get('success'):
            error_msg = response.get('error', {})
            if isinstance(error_msg, dict):
                error_text = error_msg.get('message', 'Unknown error')
            else:
                error_text = str(error_msg)
            print(f"\n❌ Scan failed: {error_text}")
            return
        
        scan_data = response.get('result')
        if not scan_data:
            print("\n❌ No data returned from scan")
            return
        
        # Parse and display key information
        print("\n✅ Scan Successful! Parsed Data:")
        print("=" * 60)
        
        # Basic token info
        token_addr = scan_data.get('token', scan_data.get('address', ''))
        name = scan_data.get('name', 'Unknown').strip() or 'Unknown'
        symbol = scan_data.get('symbol', '').strip() or 'TOKEN'
        decimals = int(scan_data.get('decimals', 6))
        
        print(f"\n📌 Token Info:")
        print(f"   Name: {name}")
        print(f"   Symbol: ${symbol}")
        print(f"   Decimals: {decimals}")
        print(f"   Address: {token_addr}")
        
        # Supply info
        total_supply_raw = scan_data.get('totalSupply', '0')
        if isinstance(total_supply_raw, str):
            if total_supply_raw.startswith('0x'):
                total_supply = int(total_supply_raw, 16)
            else:
                total_supply = int(total_supply_raw) if total_supply_raw.isdigit() else 0
        else:
            total_supply = int(total_supply_raw) if total_supply_raw else 0
        
        total_supply_formatted = total_supply / (10 ** decimals)
        print(f"\n📊 Supply:")
        print(f"   Total Supply Raw: {total_supply_raw}")
        print(f"   Total Supply: {total_supply_formatted:,.2f}")
        
        # Market data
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
        
        print(f"\n💰 Market Data:")
        print(f"   Market Cap: ${mcap:,.2f}")
        print(f"   Price USD: ${price_usd:.10f}")
        
        # Liquidity data
        liquidity = scan_data.get('liquidity') or {}
        deepest_pool = liquidity.get('deepestPool') or {}
        
        liq_raw = deepest_pool.get('backingReserve', '0')
        if isinstance(liq_raw, str):
            if liq_raw.startswith('0x'):
                liq_lamports = int(liq_raw, 16)
            else:
                liq_lamports = int(liq_raw) if liq_raw.isdigit() else 0
        else:
            liq_lamports = int(liq_raw) if liq_raw else 0
        
        pool_type = deepest_pool.get('type', 'Unknown')
        lp_address = deepest_pool.get('lp', '')
        
        print(f"\n🏊 Liquidity Info:")
        print(f"   Pool Type: {pool_type}")
        print(f"   LP Address: {lp_address}")
        print(f"   Backing Reserve (lamports): {liq_lamports}")
        print(f"   Backing Reserve (SOL): {liq_lamports / 10**9:.4f}")
        
        # Other pools
        other_pools = liquidity.get('otherPools', [])
        if other_pools:
            print(f"\n🔄 Other Pools ({len(other_pools)}):")
            for i, pool in enumerate(other_pools[:5], 1):  # Show first 5
                print(f"   {i}. Type: {pool.get('type', 'Unknown')}, LP: {pool.get('lp', '')[:20]}...")
        
        # Additional fields
        print(f"\n📋 Additional Fields in Response:")
        for key in scan_data.keys():
            if key not in ['token', 'address', 'name', 'symbol', 'decimals', 'totalSupply', 
                          'marketCapUSD', 'priceUSD', 'liquidity']:
                value = scan_data[key]
                if isinstance(value, (dict, list)):
                    print(f"   {key}: {type(value).__name__} ({len(value) if isinstance(value, list) else 'dict'})")
                else:
                    print(f"   {key}: {value}")
        
        print("\n" + "=" * 60)
        print("✅ Test completed successfully!")
        
    except Exception as e:
        print(f"\n🚨 Test Failed: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Clean up connection
        await chainworks_client.disconnect()


async def test_full_scan(token_address: str):
    """Test the full get_svm_scan function (integration test)"""
    
    print(f"\n🔬 Testing Full SVM Scan Function...")
    print(f"📍 Token Address: {token_address}")
    print("=" * 60)
    
    api_url = os.getenv('CHAINWORKS_API_URL', '')
    auth_token = os.getenv('CHAINWORKS_API_AUTH_TOKEN', '')
    chainworks_client = ChainworksEngine(api_url=api_url, auth_token=auth_token)
    await chainworks_client.connect()
    
    # Mock user data for testing
    user_id = 12345
    message_id = 1

    try:
        result = await get_svm_scan(token_address, user_id, message_id, chainworks_client)
        
        # Unpack the result tuple
        scan_report, ca, price, pair, symbol, name, mcap, liq, status, chain, decimals, required_approvals = result
        
        print("\n📋 Scan Function Output:")
        print("-" * 60)
        print(f"Token Address: {ca}")
        print(f"Name: {name}")
        print(f"Symbol: {symbol}")
        print(f"Decimals: {decimals}")
        print(f"Price: {price}")
        print(f"Market Cap: {mcap}")
        print(f"Liquidity: {liq}")
        print(f"Pair/LP: {pair}")
        print(f"Chain: {chain}")
        print(f"Status: {status}")
        print(f"Required Approvals: {required_approvals}")
        print("-" * 60)
        
        print("\n📝 Generated Scan Report:")
        print("-" * 60)
        # Replace HTML tags for console display
        display_report = scan_report.replace('<b>', '').replace('</b>', '')
        display_report = display_report.replace('<u>', '').replace('</u>', '')
        display_report = display_report.replace('<i>', '').replace('</i>', '')
        display_report = display_report.replace('<code>', '').replace('</code>', '')
        import re
        display_report = re.sub(r"<a href='[^']*'>([^<]*)</a>", r'\1', display_report)
        print(display_report)
        print("-" * 60)
        
        # Check if scan would be considered successful by the handler
        scan_successful = (
            price is not None and 
            price > 0 and
            symbol is not None and 
            name is not None and 
            mcap is not None and
            mcap > 0 and
            not scan_report.startswith("Was not able to scan")
        )
        
        print(f"\n🎯 Scan Success Check: {'✅ PASS' if scan_successful else '❌ FAIL (no liquidity/price)'}")
        print("   (This determines if buy/sell keyboard is shown)")
        
        print("\n" + "=" * 60)
        print("✅ Full scan test completed successfully!")
        
    except Exception as e:
        print(f"\n🚨 Full Scan Test Failed: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await chainworks_client.disconnect()


if __name__ == "__main__":
    # Default token to test
    token_address = "CMt4BspuaFdGqg9paZ9zn1S5wKVqoerF1cyTjzuWshvj"
    
    # Allow override from command line
    if len(sys.argv) > 1:
        token_address = sys.argv[1]
    
    # Run both tests
    async def run_all_tests():
        await test_token_scan(token_address)
        await test_full_scan(token_address)
    
    asyncio.run(run_all_tests())
