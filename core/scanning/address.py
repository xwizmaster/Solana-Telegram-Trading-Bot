"""
Address detection utilities for EVM and SVM chains.
"""

import re
from core.scanning.scans import get_evm_scan, get_svm_scan
from core.ui.keyboards import get_evm_scan_keyboard, get_svm_scan_keyboard


ADDRESS_PATTERNS = [
    {
        'name': 'evm',
        'pattern': re.compile(r'0x[a-fA-F0-9]{40}'),
        'function': get_evm_scan,
        'keyboard_function': get_evm_scan_keyboard
    },
    {
        'name': 'svm',
        'pattern': re.compile(r'[123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz]{41,44}'),
        'function': get_svm_scan,
        'keyboard_function': get_svm_scan_keyboard
    }
]


def detect_address_type(address: str) -> dict | None:
    """
    Detect the address type (EVM or SVM) based on pattern matching.
    
    Args:
        address: The blockchain address to check
        
    Returns:
        Address pattern dict if matched, None otherwise
    """
    for addr in ADDRESS_PATTERNS:
        if addr['pattern'].fullmatch(address):
            return addr
    return None
