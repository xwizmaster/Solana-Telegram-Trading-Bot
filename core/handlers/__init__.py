"""
Handler modules for the bot.
Each module contains related callback handlers and message handlers.
"""

from aiogram import Router

# Main router that includes all sub-routers
main_router = Router(name="main")


def setup_routers():
    """
    Import and include all handler routers.
    Called during bot initialization.
    
    Order matters! More specific handlers should be registered before catch-all handlers.
    The scan router has a catch-all message handler and must be registered last.
    """
    from . import start, wallet, settings, transfer, trading, admin, scan

    # Register routers in order of specificity
    main_router.include_router(start.router)
    main_router.include_router(wallet.router)
    main_router.include_router(settings.router)
    main_router.include_router(transfer.router)
    main_router.include_router(trading.router)
    main_router.include_router(admin.router)
    
    # Scan router must be last - it has a catch-all message handler
    main_router.include_router(scan.router)
    
    return main_router
