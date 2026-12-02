"""Receive IBKR market trades and publish canonical market events."""

from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal

from ib_insync import IB, Contract, TickAttribLast

from investiq.refactoring.contracts.inputs.market import MarketTradeReceived
from investiq.refactoring.ibkr_instruments import IBKRInstruments

TradeCallback = Callable[[int, float, float], None]


class IBKRTickByTickFeed:
    """Route Last ticks for one connected IBKR session.

    Construct once per IB instance on its running event loop.
    All methods and callbacks must execute on that same loop.
    """

    def __init__(self, ib: IB) -> None:
        if not ib.client.isReady():
            raise ConnectionError("IBKR must be ready before feed initialization")

        self._ib = ib
        self._callbacks: dict[int, TradeCallback | None] = {}

        # Preserve the source timestamp before ib_insync replaces it.
        self._previous_tick_handler = ib.wrapper.tickByTickAllLast
        ib.wrapper.tickByTickAllLast = self._on_tick

    def subscribe(self, contract: Contract, on_trade: TradeCallback) -> int:
        """Request live Last ticks and return the allocated request ID.

        Returning an ID means the request was submitted locally.
        Broker acceptance is reported separately through IBKR callbacks.
        """
        if not self._ib.client.isReady():
            raise ConnectionError("The IBKR connection is not ready")

        req_id = self._ib.client.getReqId()
        self._callbacks[req_id] = on_trade

        try:
            self._ib.client.reqTickByTickData(req_id, contract, "Last", 0, False)
        except Exception:
            del self._callbacks[req_id]
            raise

        return req_id

    def cancel(self, req_id: int) -> None:
        """Request cancellation and ignore subsequent ticks for this request."""
        if self._callbacks.get(req_id) is None:
            return

        self._ib.client.cancelTickByTickData(req_id)

        # Keep the ID to recognize and ignore late ticks.
        self._callbacks[req_id] = None

    def _on_tick(
        self,
        req_id: int,
        tick_type: int,
        source_time: int,
        price: float,
        size: float,
        attributes: TickAttribLast,
        exchange: str,
        special_conditions: str,
    ) -> None:
        """Route owned requests and delegate unrelated ones to ib_insync."""
        if req_id not in self._callbacks:
            self._previous_tick_handler(
                req_id,
                tick_type,
                source_time,
                price,
                size,
                attributes,
                exchange,
                special_conditions,
            )
            return

        callback = self._callbacks[req_id]
        if callback is None:
            return

        # Zero-size messages can represent market-status markers.
        if size == 0:
            return

        callback(source_time, price, size)


class IBKRMarketDataAdapter:
    """Publish canonical market trades for one configured instrument.

    Start and stop on the IBKR event loop. The injected publisher runs
    on that loop and must return promptly.
    """

    def __init__(
        self,
        instruments: IBKRInstruments,
        symbol: str,
        *,
        feed: IBKRTickByTickFeed,
        publish_market_trade: Callable[[MarketTradeReceived], None],
    ) -> None:
        self._instruments = instruments
        self._symbol = symbol
        self._feed = feed
        self._publish_market_trade = publish_market_trade
        self._req_id: int | None = None

    def start(self) -> None:
        """Submit one subscription unless this instance already has one."""
        if self._req_id is not None:
            return

        contract = self._instruments.resolve(self._symbol)
        self._req_id = self._feed.subscribe(contract, self._on_trade)

    def stop(self) -> None:
        """Cancel this instance's subscription if one exists."""
        if self._req_id is None:
            return

        self._feed.cancel(self._req_id)
        self._req_id = None

    def _on_trade(self, source_time: int, price: float, size: float) -> None:
        """Normalize one transaction and publish its canonical payload."""
        event = MarketTradeReceived(
            symbol=self._symbol,
            timestamp_utc=datetime.fromtimestamp(
                source_time, tz=timezone.utc
            ),
            price=Decimal(str(price)),
            size=Decimal(str(size)),
        )
        self._publish_market_trade(event)
