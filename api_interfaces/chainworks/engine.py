"""
ChainworksEngine — single Socket.IO connection to the Chainworks API.

Responsibilities:
  • Connection lifecycle (connect, disconnect, ensure_connected, graceful termination)
  • All EVM API methods (/evm/*)
  • All SVM API methods (/svm/*)
  • Batch endpoint with chunking + retry
  • Transaction status tracking (pending txs, completion events, delayed fire)

NOT responsible for:
  • Telegram notifications
  • Explorer URLs / address formatting
  • Encryption (legacy, removed)
  • Transaction signing (see signing.py / svm_transaction_helpers.py)
"""

import asyncio
import logging
import time
from typing import Any, Callable, Dict, List, Literal, Optional

import socketio

from .types import ApiResponse, ChainworksError

logger = logging.getLogger(__name__)


class ChainworksEngine:
    """Pure API layer over the Chainworks Socket.IO service."""

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def __init__(self, api_url: str, auth_token: str):
        """
        Args:
            api_url:    Chainworks WebSocket URL (e.g. ``https://chainworks.example.com``)
            auth_token: Bearer-style auth token for the ``authorization`` header
        """
        self.server_url = api_url.rstrip("/")
        self.auth_token = auth_token

        # Socket.IO client — created fresh on every connect()
        self.sio: Optional[socketio.AsyncClient] = None

        # Connection health
        self._connection_healthy = False
        self._last_successful_request = time.time()
        self._connection_timeout = 120
        self._connection_lock = asyncio.Lock()
        self._last_connect_log = 0.0
        self._connect_log_interval = 60

        # Transaction status tracking
        self._pending_transactions: Dict[str, Dict] = {}
        self._tx_callbacks: Dict[str, Dict] = {}

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def _create_new_client(self) -> socketio.AsyncClient:
        """Create a fresh Socket.IO client instance."""
        return socketio.AsyncClient(
            reconnection=True,
            reconnection_attempts=5,
            reconnection_delay=1,
            reconnection_delay_max=5,
            randomization_factor=0.5,
            logger=False,
            engineio_logger=False,
            request_timeout=30,
        )

    def _setup_event_handlers(self):
        """Wire Socket.IO event handlers onto ``self.sio``."""

        @self.sio.event
        async def connect():
            self._connection_healthy = True
            self._last_successful_request = time.time()
            now = time.time()
            if now - self._last_connect_log >= self._connect_log_interval:
                logger.info("Connected to Chainworks API")
                self._last_connect_log = now

        @self.sio.event
        async def disconnect():
            self._connection_healthy = False
            if time.time() - self._last_connect_log < self._connect_log_interval * 2:
                logger.info("Disconnected from Chainworks API")

        @self.sio.event
        async def connect_error(data):
            self._connection_healthy = False
            now = time.time()
            if now - self._last_connect_log >= self._connect_log_interval:
                logger.error(f"Connection Error: {data}")

        @self.sio.event
        async def reconnect(attempt):
            self._connection_healthy = True
            self._last_successful_request = time.time()
            now = time.time()
            if now - self._last_connect_log >= self._connect_log_interval:
                logger.info(f"Reconnected to Chainworks API (attempt {attempt})")
                self._last_connect_log = now

        @self.sio.event
        async def reconnect_error(data):
            self._connection_healthy = False
            logger.error(f"Reconnection Error: {data}")

        @self.sio.event
        async def terminate(data):
            timeout = data.get("timeout", 30)
            reason = data.get("reason", "server rotation")
            await self._handle_graceful_termination(timeout, reason)

        @self.sio.event
        async def transactionStatusUpdate(data):
            await self._handle_transaction_status_update(data)

    # -- helpers for removing handlers / cleaning up clients --

    @staticmethod
    def _remove_event_handlers(client: socketio.AsyncClient):
        if not client:
            return
        try:
            for event in [
                "connect", "disconnect", "connect_error",
                "reconnect", "reconnect_error", "terminate",
                "transactionStatusUpdate",
            ]:
                if hasattr(client, "handlers") and event in client.handlers.get("/", {}):
                    client.handlers["/"][event] = []
        except Exception:
            pass

    async def _cleanup_client(self, client: socketio.AsyncClient):
        """Disconnect + close the underlying aiohttp session."""
        if not client:
            return
        self._remove_event_handlers(client)
        try:
            if client.connected:
                await asyncio.wait_for(client.disconnect(), timeout=3.0)
            try:
                await asyncio.wait_for(client.wait(), timeout=2.0)
            except Exception:
                pass
        except Exception:
            pass
        try:
            http_session = getattr(getattr(client, "eio", None), "http", None)
            if http_session and hasattr(http_session, "close"):
                await asyncio.wait_for(http_session.close(), timeout=2.0)
                await asyncio.sleep(0.1)
        except asyncio.TimeoutError:
            logger.warning("HTTP session close timed out, forcing cleanup")
        except Exception:
            pass

    async def _force_clean_disconnect(self):
        """Force a complete cleanup of the current client."""
        try:
            if hasattr(self, "sio") and self.sio:
                self._remove_event_handlers(self.sio)
                try:
                    if self.sio.connected:
                        await asyncio.wait_for(self.sio.disconnect(), timeout=3.0)
                    await asyncio.wait_for(self.sio.wait(), timeout=2.0)
                    http = getattr(getattr(self.sio, "eio", None), "http", None)
                    if http and hasattr(http, "close"):
                        await http.close()
                        await asyncio.sleep(0.1)
                except (asyncio.TimeoutError, Exception):
                    try:
                        http = getattr(getattr(self.sio, "eio", None), "http", None)
                        if http and hasattr(http, "close"):
                            await http.close()
                    except Exception:
                        pass
            self._connection_healthy = False
        except Exception as exc:
            logger.error(f"Force cleanup failed: {exc}")

    async def _warmup_connection(self):
        """Lightweight test call to verify the connection is usable."""
        try:
            test_data = {"chain": "eth", "token": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"}
            await self.sio.call("/evm/token/report", test_data, timeout=5)
            self._mark_request_successful()
            return True
        except Exception:
            return False

    async def connect(self):
        """Connect to the Chainworks Socket.IO server."""
        max_attempts = 3
        for attempt in range(max_attempts):
            try:
                if hasattr(self, "sio") and self.sio:
                    await self._cleanup_client(self.sio)
                    self.sio = None
                    await asyncio.sleep(0.1)

                self.sio = self._create_new_client()
                self._setup_event_handlers()

                headers = {"authorization": self.auth_token}
                await self.sio.connect(
                    self.server_url,
                    headers=headers,
                    wait_timeout=10,
                    transports=["websocket", "polling"],
                )

                self._connection_healthy = True
                self._last_successful_request = time.time()

                try:
                    await asyncio.sleep(0.2)
                    await self._warmup_connection()
                except Exception:
                    pass

                return  # success
            except Exception as exc:
                logger.error(f"Connection attempt {attempt + 1}/{max_attempts} failed: {exc}")
                self._connection_healthy = False
                try:
                    if self.sio:
                        await self._cleanup_client(self.sio)
                        try:
                            http = getattr(getattr(self.sio, "eio", None), "http", None)
                            if http and hasattr(http, "close"):
                                await http.close()
                        except Exception:
                            pass
                finally:
                    self.sio = None
                    await asyncio.sleep(0.1)

                if attempt == max_attempts - 1:
                    raise

                await asyncio.sleep(2 if "not in a disconnected state" in str(exc) else 1)

    async def disconnect(self):
        """Disconnect and clean up."""
        try:
            if hasattr(self, "sio") and self.sio:
                await self._cleanup_client(self.sio)
        finally:
            self.sio = None
            self._connection_healthy = False

    async def aclose(self):
        """Alias for disconnect (async-context-manager friendly)."""
        await self.disconnect()

    async def ensure_connected(self):
        """Ensure the client is connected before making API calls."""
        # Fast path
        if self.sio and self.sio.connected and self._connection_healthy:
            return

        async with self._connection_lock:
            # Double-check after lock
            if self.sio and self.sio.connected and self._connection_healthy:
                return
            if not self.sio:
                await self.connect()
                return
            needs_connection = not self.sio.connected or not self._connection_healthy
            if needs_connection:
                try:
                    await self._cleanup_client(self.sio)
                    self.sio = None
                    await asyncio.sleep(0.1)
                except Exception:
                    pass
                await self.connect()

    def _mark_request_successful(self):
        self._last_successful_request = time.time()
        if not self._connection_healthy:
            self._connection_healthy = True

    # ------------------------------------------------------------------
    # Graceful termination (server rotation)
    # ------------------------------------------------------------------

    async def _handle_graceful_termination(self, timeout: int, reason: str):
        try:
            substitute_sio = self._create_new_client()
            original_sio = self.sio
            try:
                self.sio = substitute_sio
                self._setup_event_handlers()
            finally:
                self.sio = original_sio

            headers = {"authorization": self.auth_token}
            try:
                await substitute_sio.connect(
                    self.server_url,
                    headers=headers,
                    wait_timeout=max(1, min(timeout - 2, 8)),
                    transports=["websocket", "polling"],
                )
                if substitute_sio.connected:
                    await asyncio.sleep(0.5)
                    old_sio = self.sio
                    self.sio = substitute_sio
                    self._connection_healthy = True
                    self._last_successful_request = time.time()
                    if old_sio is not None:
                        await self._cleanup_client(old_sio)
                else:
                    await self._cleanup_client(substitute_sio)
            except Exception:
                try:
                    await self._cleanup_client(substitute_sio)
                except Exception:
                    pass
                raise
        except Exception:
            logger.info("Falling back to auto-reconnection after terminate")

    # ------------------------------------------------------------------
    # Transaction status tracking
    # ------------------------------------------------------------------

    async def _handle_transaction_status_update(self, data):
        try:
            tx_log_id = data.get("transactionLogId")
            status = data.get("status")
            tx_hash = data.get("hash")
            block_number = data.get("blockNumber")
            error = data.get("error", {})

            is_tracked = tx_log_id in self._pending_transactions if tx_log_id else False
            logger.debug(
                f"[TX_STATUS] logId={tx_log_id[:16] if tx_log_id else 'None'}... "
                f"status={status} hash={tx_hash[:16] if tx_hash else 'None'}... "
                f"block={block_number} tracked={is_tracked}"
            )

            if tx_log_id and tx_log_id in self._pending_transactions:
                tx_info = self._pending_transactions[tx_log_id]
                tx_info.setdefault("update_count", 0)
                tx_info["update_count"] += 1
                tx_info.setdefault("status_history", [])
                tx_info["status_history"].append(
                    {"status": status, "hash": tx_hash, "time": time.time()}
                )

            if not tx_log_id:
                return

            if tx_log_id in self._pending_transactions:
                tx_info = self._pending_transactions[tx_log_id]
                current_status = tx_info.get("final_status")

                # Never downgrade 'succeeded'
                if current_status == "succeeded" and status != "succeeded":
                    return

                tx_info["final_status"] = status
                tx_info["final_data"] = data

                if status in ("succeeded", "failed", "error", "timedout"):
                    completion_event = tx_info.get("completion_event")
                    if completion_event and not completion_event.is_set():
                        if status == "succeeded":
                            completion_event.set()
                        else:
                            existing_task = tx_info.get("_delayed_fire_task")
                            if existing_task:
                                existing_task.cancel()
                            tx_info["_delayed_fire_task"] = asyncio.get_event_loop().create_task(
                                self._delayed_completion_fire(tx_log_id, completion_event, delay=3.0)
                            )

            if tx_log_id in self._tx_callbacks:
                if status in ("succeeded", "failed", "error", "timedout"):
                    cb_info = self._tx_callbacks[tx_log_id]
                    callback = cb_info.get("callback")
                    user_data = cb_info.get("user_data", {})
                    if callback:
                        await callback(tx_log_id, status, tx_hash, block_number, error, user_data)
                    self._tx_callbacks.pop(tx_log_id, None)
        except Exception as exc:
            logger.error(f"Error handling transaction status update: {exc}")

    async def _delayed_completion_fire(self, tx_log_id: str, completion_event: asyncio.Event, delay: float):
        try:
            await asyncio.sleep(delay)
            if not completion_event.is_set():
                completion_event.set()
        except asyncio.CancelledError:
            pass

    def register_transaction_callback(self, tx_log_id: str, callback: Callable, user_data: dict = None):
        """Register a callback for transaction status updates."""
        self._tx_callbacks[tx_log_id] = {"callback": callback, "user_data": user_data or {}}
        self._pending_transactions[tx_log_id] = {
            "registered_at": time.time(),
            "user_data": user_data or {},
            "completion_event": asyncio.Event(),
            "final_status": None,
            "final_data": None,
            "update_count": 0,
            "status_history": [],
        }

    async def wait_for_transactions_completion(
        self, transaction_log_ids: List[str], timeout: int = 300
    ) -> Dict[str, Dict]:
        """Wait for multiple transactions to complete mining."""
        if not transaction_log_ids:
            return {}

        for tx_log_id in transaction_log_ids:
            if tx_log_id not in self._pending_transactions:
                self._pending_transactions[tx_log_id] = {
                    "registered_at": time.time(),
                    "user_data": {},
                    "completion_event": asyncio.Event(),
                    "final_status": None,
                    "final_data": None,
                    "update_count": 0,
                    "status_history": [],
                }

        tasks = [
            self._wait_for_single_transaction(
                tid, self._pending_transactions[tid]["completion_event"], timeout
            )
            for tid in transaction_log_ids
        ]

        try:
            results = await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True), timeout=timeout
            )
            final = {}
            for tid, result in zip(transaction_log_ids, results):
                if isinstance(result, Exception):
                    final[tid] = {"success": False, "status": "error", "error": str(result)}
                else:
                    final[tid] = result
            return final
        except asyncio.TimeoutError:
            return {
                tid: {"success": False, "status": "timeout", "error": f"Timed out after {timeout}s"}
                for tid in transaction_log_ids
            }

    async def _wait_for_single_transaction(
        self, tx_log_id: str, completion_event: asyncio.Event, timeout: int
    ) -> Dict:
        try:
            await completion_event.wait()
            tx_info = self._pending_transactions.get(tx_log_id, {})
            final_status = tx_info.get("final_status")
            final_data = tx_info.get("final_data", {})
            success = final_status == "succeeded"
            return {
                "success": success,
                "status": final_status or "unknown",
                "tx_hash": final_data.get("hash"),
                "block_number": final_data.get("blockNumber"),
                "error": final_data.get("error") if not success else None,
            }
        except Exception as exc:
            return {"success": False, "status": "error", "error": str(exc)}

    # ------------------------------------------------------------------
    # Generic request helper
    # ------------------------------------------------------------------

    async def send_through_socket(self, event_name: str, event_data: dict) -> Any:
        """
        Send request and return ``result`` on success, or raise ``ChainworksError``.
        """
        await self.ensure_connected()
        response = await self.sio.call(event_name, event_data, timeout=30)
        self._mark_request_successful()
        if response.get("success"):
            return response.get("result")
        raise ChainworksError.from_response(response)

    async def _call(self, event: str, data: dict) -> ApiResponse:
        """Low-level call that returns the raw API response dict."""
        await self.ensure_connected()
        response = await self.sio.call(event, data, timeout=30)
        self._mark_request_successful()
        return response

    # ------------------------------------------------------------------
    # Batch endpoint
    # ------------------------------------------------------------------

    async def batch_requests(self, requests: List[Dict[str, Any]], timeout: int = 20) -> dict:
        """Submit multiple requests via ``/batch`` with retry logic."""
        max_retries = 3
        base_delay = 0.5

        def _is_conn_error(msg: str) -> bool:
            m = msg.lower()
            keywords = [
                "namespace", "connect", "disconnect", "timeout", "engineio",
                "websocket", "transport", "session", "closed", " broken ", "eof",
            ]
            return any(k in m for k in keywords)

        last_err: Optional[Exception] = None
        for attempt in range(max_retries):
            try:
                await self.ensure_connected()
                resp = await self.sio.call("/batch", requests, timeout=timeout)
                self._mark_request_successful()
                return resp
            except Exception as exc:
                last_err = exc
                msg = str(exc)
                if _is_conn_error(msg) and attempt < max_retries - 1:
                    try:
                        await self._force_clean_disconnect()
                        self.sio = None
                        await asyncio.sleep(0.2)
                    except Exception:
                        pass
                    try:
                        await self.connect()
                    except Exception as re_exc:
                        logger.warning(f"Reconnect failed during batch retry: {re_exc}")
                    await asyncio.sleep(base_delay)
                    continue
                if attempt < max_retries - 1:
                    await asyncio.sleep(min(base_delay, 5.0))
                    continue
                raise
        raise RuntimeError(f"Batch request failed after {max_retries} retries: {last_err!r}")

    # ==================================================================
    # EVM API METHODS
    # ==================================================================

    # -- Wallet / Token Queries --

    async def evm_get_wallet_balance(self, wallet: str, chain: str) -> ApiResponse:
        """``/evm/wallet/balance``"""
        return await self._call("/evm/wallet/balance", {"chain": chain, "wallet": wallet})

    async def evm_get_token_balance(self, wallet: str, token: str, chain: str) -> ApiResponse:
        """``/evm/wallet/balance/token``"""
        return await self._call(
            "/evm/wallet/balance/token", {"chain": chain, "token": token, "wallet": wallet}
        )

    async def evm_get_token_meta(self, token: str, chain: str) -> ApiResponse:
        """``/evm/token/meta``"""
        return await self._call("/evm/token/meta", {"chain": chain, "token": token})

    async def evm_get_token_report(self, token: str, chain: str) -> ApiResponse:
        """``/evm/token/report`` with 3-attempt retry."""
        data = {"chain": chain, "token": token}
        for attempt in range(3):
            try:
                return await self._call("/evm/token/report", data)
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.5)
                await self.ensure_connected()

    # -- EVM Transactions --

    async def evm_get_buy_transaction(
        self,
        chain: str,
        wallet: str,
        token: str,
        amount_in: str,
        slippage_bps: int,
        fee_bps: int = 0,
        fee_recipient: str = None,
        send_route: str = "Public",
        max_fee_per_gas: int = None,
        max_priority_fee_per_gas: int = None,
        deadline_ms: int = None,
    ) -> ApiResponse:
        """``/evm/buy/transaction``"""
        payload = {
            "chain": chain, "wallet": wallet, "token": token,
            "swapMode": "ExactIn", "amountIn": str(amount_in),
            "slippageBps": slippage_bps, "feeBps": fee_bps,
            "sendRoute": send_route,
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
        if max_fee_per_gas:
            payload["maxFeePerGas"] = str(max_fee_per_gas)
        if max_priority_fee_per_gas:
            payload["maxPriorityFeePerGas"] = str(max_priority_fee_per_gas)
        if deadline_ms:
            payload["deadlineMs"] = deadline_ms
        return await self._call("/evm/buy/transaction", payload)

    async def evm_get_sell_transaction(
        self,
        chain: str,
        wallet: str,
        token: str,
        amount_in: str,
        slippage_bps: int,
        fee_bps: int = 0,
        fee_recipient: str = None,
        send_route: str = "Public",
        max_fee_per_gas: int = None,
        max_priority_fee_per_gas: int = None,
        deadline_ms: int = None,
        permit: str = None,
    ) -> ApiResponse:
        """``/evm/sell/transaction``"""
        payload = {
            "chain": chain, "wallet": wallet, "token": token,
            "swapMode": "ExactIn", "amountIn": str(amount_in),
            "slippageBps": slippage_bps, "feeBps": fee_bps,
            "sendRoute": send_route,
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
        if max_fee_per_gas:
            payload["maxFeePerGas"] = str(max_fee_per_gas)
        if max_priority_fee_per_gas:
            payload["maxPriorityFeePerGas"] = str(max_priority_fee_per_gas)
        if deadline_ms:
            payload["deadlineMs"] = deadline_ms
        if permit:
            payload["permit"] = permit
        return await self._call("/evm/sell/transaction", payload)

    async def evm_get_approve_transaction(
        self,
        chain: str,
        wallet: str,
        token: str,
        spender: str,
        send_route: str = "Public",
        max_fee_per_gas: int = None,
        max_priority_fee_per_gas: int = None,
    ) -> ApiResponse:
        """``/evm/approve/transaction``"""
        payload = {
            "chain": chain, "wallet": wallet,
            "token": token, "spender": spender,
            "sendRoute": send_route,
        }
        if max_fee_per_gas:
            payload["maxFeePerGas"] = str(max_fee_per_gas)
        if max_priority_fee_per_gas:
            payload["maxPriorityFeePerGas"] = str(max_priority_fee_per_gas)
        return await self._call("/evm/approve/transaction", payload)

    async def evm_get_transfer_transaction(
        self,
        chain: str,
        wallet: str,
        recipient: str,
        amount: str,
        send_route: str = "Public",
        max_fee_per_gas: int = None,
        max_priority_fee_per_gas: int = None,
    ) -> ApiResponse:
        """``/evm/transfer/transaction`` — native token transfer."""
        payload = {
            "chain": chain, "wallet": wallet,
            "recipient": recipient, "amount": str(amount),
            "sendRoute": send_route,
        }
        if max_fee_per_gas:
            payload["maxFeePerGas"] = str(max_fee_per_gas)
        if max_priority_fee_per_gas:
            payload["maxPriorityFeePerGas"] = str(max_priority_fee_per_gas)
        return await self._call("/evm/transfer/transaction", payload)

    async def evm_get_transfer_token_transaction(
        self,
        chain: str,
        wallet: str,
        recipient: str,
        token: str,
        amount: str,
        send_route: str = "Public",
        max_fee_per_gas: int = None,
        max_priority_fee_per_gas: int = None,
    ) -> ApiResponse:
        """``/evm/transfer/token/transaction``"""
        payload = {
            "chain": chain, "wallet": wallet,
            "recipient": recipient, "token": token,
            "amount": str(amount), "sendRoute": send_route,
        }
        if max_fee_per_gas:
            payload["maxFeePerGas"] = str(max_fee_per_gas)
        if max_priority_fee_per_gas:
            payload["maxPriorityFeePerGas"] = str(max_priority_fee_per_gas)
        return await self._call("/evm/transfer/token/transaction", payload)

    async def evm_send_signed_transactions(
        self,
        chain: str,
        signed_transactions: List[Dict[str, Any]],
        simulate_before_send: bool = False,
    ) -> ApiResponse:
        """``/evm/send-transaction``"""
        payload = {
            "chain": chain,
            "signedTransactions": signed_transactions,
            "simulateBeforeSend": simulate_before_send,
        }
        return await self._call("/evm/send-transaction", payload)

    async def evm_get_sell_quote(self, quote_data: dict) -> ApiResponse:
        """``/evm/sell/quote``"""
        payload = {**quote_data, "swapMode": "ExactIn"}
        return await self._call("/evm/sell/quote", payload)

    # ==================================================================
    # SVM (Solana) API METHODS
    # ==================================================================

    # -- Wallet / Token Queries --

    async def svm_get_wallet_balance(self, wallet: str, chain: str = "sol") -> ApiResponse:
        """``/svm/wallet/balance``"""
        return await self._call("/svm/wallet/balance", {"chain": chain, "wallet": wallet})

    async def svm_get_token_balance(self, wallet: str, token: str, chain: str = "sol") -> ApiResponse:
        """``/svm/wallet/balance/token``"""
        return await self._call(
            "/svm/wallet/balance/token", {"chain": chain, "token": token, "wallet": wallet}
        )

    async def svm_get_token_meta(self, token: str, chain: str = "sol") -> ApiResponse:
        """``/svm/token/meta``"""
        return await self._call("/svm/token/meta", {"chain": chain, "token": token})

    async def svm_get_token_report(self, token: str, chain: str = "sol") -> ApiResponse:
        """``/svm/token/report`` with 3-attempt retry."""
        data = {"chain": chain, "token": token}
        for attempt in range(3):
            try:
                return await self._call("/svm/token/report", data)
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.5)
                await self.ensure_connected()

    # -- SVM Transactions --

    async def svm_get_buy_transaction(
        self,
        wallet: str,
        token: str,
        amount_in: str,
        slippage_bps: int = 1000,
        prio_fees: str = "0",
        bribe_fees: str = "1000000",
        fee_recipient: Optional[str] = None,
        fee_bps: int = 0,
        send_route: str = "Public",
        chain: str = "sol",
    ) -> ApiResponse:
        """``/svm/buy/transaction``"""
        payload = {
            "chain": chain, "token": token, "wallet": wallet,
            "slippageBps": slippage_bps, "swapMode": "ExactIn",
            "amountIn": str(amount_in), "prioFees": prio_fees,
            "bribeFees": bribe_fees, "verify": True,
            "sendRoute": send_route,
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
            payload["feeBps"] = fee_bps
        return await self._call("/svm/buy/transaction", payload)

    async def svm_get_sell_transaction(
        self,
        wallet: str,
        token: str,
        amount_in: str,
        slippage_bps: int = 1000,
        prio_fees: str = "0",
        bribe_fees: str = "1000000",
        fee_recipient: Optional[str] = None,
        fee_bps: int = 0,
        send_route: str = "Public",
        chain: str = "sol",
    ) -> ApiResponse:
        """``/svm/sell/transaction``"""
        payload = {
            "chain": chain, "token": token, "wallet": wallet,
            "amountIn": str(amount_in), "slippageBps": slippage_bps,
            "swapMode": "ExactIn", "prioFees": prio_fees,
            "bribeFees": bribe_fees, "verify": True,
            "sendRoute": send_route,
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
            payload["feeBps"] = fee_bps
        return await self._call("/svm/sell/transaction", payload)

    async def svm_get_sell_quote(
        self,
        wallet: str,
        token: str,
        amount_in: str,
        slippage_bps: int = 1000,
        fee_recipient: Optional[str] = None,
        fee_bps: int = 0,
        pool: Optional[str] = None,
        chain: str = "sol",
    ) -> ApiResponse:
        """``/svm/sell/transaction`` with ``verify=False`` (quote only)."""
        payload = {
            "chain": chain, "token": token, "wallet": wallet,
            "amountIn": str(amount_in), "slippageBps": slippage_bps,
            "swapMode": "ExactIn", "prioFees": "0",
            "verify": False, "sendRoute": "Public",
        }
        if fee_recipient:
            payload["feeRecipient"] = fee_recipient
            payload["feeBps"] = fee_bps
        if pool is not None:
            payload["pool"] = pool
        return await self._call("/svm/sell/transaction", payload)

    async def svm_get_transfer_sol_transaction(
        self,
        wallet: str,
        recipient: str,
        amount: str,
        prio_fees: str = "0",
        bribe_fees: str = "1000000",
        send_route: str = "Public",
        chain: str = "sol",
    ) -> ApiResponse:
        """``/svm/transfer/transaction``"""
        payload = {
            "chain": chain, "wallet": wallet,
            "recipient": recipient, "amount": str(amount),
            "prioFees": prio_fees, "bribeFees": bribe_fees,
            "sendRoute": send_route,
        }
        return await self._call("/svm/transfer/transaction", payload)

    async def svm_get_transfer_token_transaction(
        self,
        wallet: str,
        recipient: str,
        token: str,
        amount: str,
        prio_fees: str = "0",
        bribe_fees: str = "1000000",
        send_route: str = "Public",
        chain: str = "sol",
    ) -> ApiResponse:
        """``/svm/transfer/token/transaction``"""
        payload = {
            "chain": chain, "wallet": wallet,
            "recipient": recipient, "token": token,
            "amount": str(amount), "prioFees": prio_fees,
            "bribeFees": bribe_fees, "sendRoute": send_route,
        }
        return await self._call("/svm/transfer/token/transaction", payload)

    async def svm_send_signed_transactions(
        self,
        chain: str,
        signed_transactions: List[Dict[str, Any]],
        simulate_before_send: bool = False,
    ) -> ApiResponse:
        """``/svm/send-transaction``"""
        payload = {
            "chain": chain,
            "simulateBeforeSend": simulate_before_send,
            "signedTransactions": signed_transactions,
        }
        return await self._call("/svm/send-transaction", payload)

    # ==================================================================
    # Batch convenience methods
    # ==================================================================

    async def batch_get_wallet_balances(self, wallet_addresses: List[str], chain: str) -> ApiResponse:
        """Batch ``/evm/wallet/balance`` for multiple wallets."""
        reqs = [
            {"path": "/evm/wallet/balance", "arg": {"chain": chain, "wallet": addr}}
            for addr in wallet_addresses
        ]
        return await self.batch_requests(reqs)

    async def batch_get_svm_wallet_balances(self, wallet_addresses: List[str], chain: str = "sol") -> ApiResponse:
        """Batch ``/svm/wallet/balance`` for multiple wallets."""
        reqs = [
            {"path": "/svm/wallet/balance", "arg": {"chain": chain, "wallet": addr}}
            for addr in wallet_addresses
        ]
        return await self.batch_requests(reqs)

    async def batch_get_token_balances(
        self, wallet_addresses: List[str], token: str, chain: str
    ) -> ApiResponse:
        """Batch ``/evm/wallet/balance/token`` for multiple wallets."""
        reqs = [
            {"path": "/evm/wallet/balance/token", "arg": {"chain": chain, "token": token, "wallet": addr}}
            for addr in wallet_addresses
        ]
        return await self.batch_requests(reqs)

    async def batch_get_svm_token_balances(
        self, wallet_addresses: List[str], token: str, chain: str = "sol"
    ) -> ApiResponse:
        """Batch ``/svm/wallet/balance/token`` for multiple wallets."""
        reqs = [
            {"path": "/svm/wallet/balance/token", "arg": {"chain": chain, "token": token, "wallet": addr}}
            for addr in wallet_addresses
        ]
        return await self.batch_requests(reqs)

    async def batch_get_balances(
        self, wallet_addresses: List[str], token: str, chain: str
    ) -> tuple:
        """Get both native and token balances in parallel. Returns (native_resp, token_resp)."""
        is_svm = chain in ("sol", "solana")
        native_resp, token_resp = await asyncio.gather(
            self.batch_get_svm_wallet_balances(wallet_addresses, chain) if is_svm
            else self.batch_get_wallet_balances(wallet_addresses, chain),
            self.batch_get_svm_token_balances(wallet_addresses, token, chain) if is_svm
            else self.batch_get_token_balances(wallet_addresses, token, chain),
        )
        return native_resp, token_resp

    async def batch_get_multi_token_balances(
        self,
        wallet_addresses: List[str],
        token_addresses: List[str],
        chain: str,
        max_batch_size: int = 30,
    ) -> Dict[str, Dict[str, int]]:
        """
        Get token balances for ALL wallet/token combinations, chunked.

        Returns:
            ``{token_address: {wallet_address: raw_balance_int}}``
        """
        if not wallet_addresses or not token_addresses:
            return {}

        is_svm = chain in ("sol", "solana")
        path = "/svm/wallet/balance/token" if is_svm else "/evm/wallet/balance/token"

        requests = []
        request_map: List[tuple] = []
        for token_addr in token_addresses:
            for wallet_addr in wallet_addresses:
                requests.append({
                    "path": path,
                    "arg": {"chain": chain, "token": token_addr, "wallet": wallet_addr},
                })
                request_map.append((token_addr, wallet_addr))

        if not requests:
            return {}

        logger.debug(
            f"[BALANCE_API] Fetching {len(requests)} requests "
            f"({len(token_addresses)} tokens x {len(wallet_addresses)} wallets)"
        )

        balances: Dict[str, Dict[str, int]] = {t: {} for t in token_addresses}

        try:
            all_results: list = []
            for chunk_start in range(0, len(requests), max_batch_size):
                chunk = requests[chunk_start : chunk_start + max_batch_size]
                chunk_results: list = []
                for retry in range(3):
                    resp = await self.batch_requests(chunk)
                    chunk_results = resp.get("result", []) or resp.get("partialResult", [])
                    if chunk_results:
                        break
                    if isinstance(resp, dict):
                        err = resp.get("error", {})
                        if isinstance(err, dict) and err.get("code") == "RATE_LIMIT_EXCEEDED":
                            wait = resp.get("rateLimit", {}).get("retryAfterSeconds", 1.5)
                            await asyncio.sleep(wait)
                            continue
                    break
                all_results.extend(chunk_results)

            # Fallback to individual calls if batch returned nothing
            if not all_results and requests:
                logger.warning("Batch returned 0 results — falling back to individual calls")

                async def _single(req, t_addr, w_addr):
                    try:
                        resp = await self._call(path, req["arg"])
                        bal = None
                        if isinstance(resp, dict):
                            if resp.get("result") and isinstance(resp["result"], dict):
                                bal = resp["result"].get("balance")
                            elif resp.get("balance"):
                                bal = resp["balance"]
                        if bal:
                            return t_addr, w_addr, (
                                int(bal, 16) if isinstance(bal, str) and bal.startswith("0x") else int(bal)
                            )
                    except Exception:
                        pass
                    return t_addr, w_addr, 0

                for i in range(0, len(requests), 20):
                    batch_slice = list(zip(requests[i : i + 20], request_map[i : i + 20]))
                    tasks = [_single(req, tm[0], tm[1]) for req, tm in batch_slice]
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    for r in results:
                        if isinstance(r, Exception):
                            continue
                        t_addr, w_addr, bal_val = r
                        balances[t_addr][w_addr] = bal_val
                return balances

            # Parse batch results
            for i, result in enumerate(all_results):
                if i >= len(request_map):
                    break
                token_addr, wallet_addr = request_map[i]
                try:
                    bal = None
                    if result:
                        bal = result.get("balance")
                        if bal is None and result.get("result"):
                            bal = result["result"].get("balance")
                    if bal:
                        balances[token_addr][wallet_addr] = (
                            int(bal, 16) if isinstance(bal, str) and bal.startswith("0x") else int(bal)
                        )
                    else:
                        balances[token_addr][wallet_addr] = 0
                except Exception:
                    balances[token_addr][wallet_addr] = 0

            return balances
        except Exception as exc:
            logger.error(f"Batch multi-token balance fetch failed: {exc}")
            return {t: {} for t in token_addresses}

    async def batch_get_sell_quotes(
        self, quotes_data: list, max_batch_size: int = 30
    ) -> ApiResponse:
        """Batch ``/evm/sell/quote``."""
        requests = [
            {"path": "/evm/sell/quote", "arg": {**qd, "swapMode": "ExactIn"}}
            for qd in quotes_data
        ]
        if len(requests) <= max_batch_size:
            return await self.batch_requests(requests)
        all_results: list = []
        for chunk_start in range(0, len(requests), max_batch_size):
            chunk = requests[chunk_start : chunk_start + max_batch_size]
            resp = await self.batch_requests(chunk)
            chunk_results = resp.get("result", []) or resp.get("partialResult", [])
            all_results.extend(chunk_results)
        return {"success": bool(all_results), "result": all_results}

    # ==================================================================
    # Backwards-compat aliases (match old ChainworksClient method names)
    # ==================================================================
    # These allow existing consumer code to work with minimal changes
    # during the migration period. They will be removed once all
    # consumers are updated.

    async def get_wallet_balance(self, wallet: str, chain: str) -> ApiResponse:
        return await self.evm_get_wallet_balance(wallet, chain)

    async def get_token_balance(self, wallet: str, token: str, chain: str) -> ApiResponse:
        return await self.evm_get_token_balance(wallet, token, chain)

    async def get_token_meta(self, token: str, chain: str) -> ApiResponse:
        return await self.evm_get_token_meta(token, chain)

    async def get_token_report(self, token: str, chain: str) -> ApiResponse:
        return await self.evm_get_token_report(token, chain)

    async def get_buy_transaction(self, **kwargs) -> ApiResponse:
        return await self.evm_get_buy_transaction(**kwargs)

    async def get_sell_transaction(self, **kwargs) -> ApiResponse:
        return await self.evm_get_sell_transaction(**kwargs)

    async def get_approve_transaction(self, **kwargs) -> ApiResponse:
        return await self.evm_get_approve_transaction(**kwargs)

    async def get_transfer_transaction(self, **kwargs) -> ApiResponse:
        return await self.evm_get_transfer_transaction(**kwargs)

    async def get_transfer_token_transaction(self, **kwargs) -> ApiResponse:
        return await self.evm_get_transfer_token_transaction(**kwargs)

    async def send_signed_transactions(self, **kwargs) -> ApiResponse:
        return await self.evm_send_signed_transactions(**kwargs)

    # Static helpers that used to live on ChainworksClient — kept here as
    # a transitional bridge.  Consumers should migrate to signing.py or
    # core/trading/helpers.py over time.
    @staticmethod
    def sign_transaction(transaction_hash: str, private_key: str) -> str:
        from .signing import sign_evm_transaction
        return sign_evm_transaction(transaction_hash, private_key)
