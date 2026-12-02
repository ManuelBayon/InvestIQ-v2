"""Assemble delayed IBKR quotes into canonical events for system testing."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from ib_insync import IB, Contract

from investiq.refactoring.contracts.inputs.market import MarketTradeReceived
from investiq.refactoring.ibkr_instruments import IBKRInstruments


@dataclass(frozen=True, slots=True)
class _QuoteSubscription:
    """Hold the contract and callbacks associated with one quote request."""

    contract: Contract
    on_last: Callable[[float, float], None]
    on_timestamp: Callable[[int], None]
    on_market_data_type: Callable[[int], None]


class IBKRQuoteFeed:
    """Route quote observations for one connected IBKR session.

    Construct once per IB instance. All methods and callbacks run on the
    event loop owning the connection. Preserve normal Ticker processing
    while forwarding source fields to instrument-specific subscribers.
    """

    def __init__(self, ib: IB) -> None:

        if not ib.client.isReady():
            raise ConnectionError("IBKR must be ready before feed initialization")

        self._ib = ib

        self._subscriptions: dict[int, _QuoteSubscription] = {}

        self._previous_price_size = ib.wrapper.priceSizeTick
        self._previous_tick_string = ib.wrapper.tickString
        self._previous_market_data_type = ib.wrapper.marketDataType

        ib.wrapper.priceSizeTick = self._on_price_size
        ib.wrapper.tickString = self._on_tick_string
        ib.wrapper.marketDataType = self._on_market_data_type


    def subscribe(
        self,
        contract: Contract,
        *,
        on_last: Callable[[float, float], None],
        on_timestamp: Callable[[int], None],
        on_market_data_type: Callable[[int], None],
    ) -> int:
        """Request streaming quotes and return the local request ID.

        Forward last price and accompanying size, source Unix timestamp,
        and actual market-data mode separately. Returning an ID does not
        establish broker acceptance.
        """
        if not self._ib.client.isReady():
            raise ConnectionError("The IBKR connection is not ready")

        ticker = self._ib.reqMktData(contract)
        # reqMktData owns allocation and registration of this request.
        req_id = self._ib.wrapper.ticker2ReqId["mktData"][ticker]

        self._subscriptions[req_id] = _QuoteSubscription(
            contract=contract,
            on_last=on_last,
            on_timestamp=on_timestamp,
            on_market_data_type=on_market_data_type,
        )
        return req_id

    def cancel(self, req_id: int) -> None:
        """Request cancellation and stop forwarding this subscription."""
        subscription = self._subscriptions.get(req_id)
        if subscription is None:
            return

        self._ib.cancelMktData(subscription.contract)
        del self._subscriptions[req_id]

    def _on_price_size(
        self, req_id: int, tick_type: int, price: float, size: float
    ) -> None:
        """Preserve Ticker updates and forward live or delayed last prices."""
        self._previous_price_size(req_id, tick_type, price, size)
        subscription = self._subscriptions.get(req_id)
        if subscription is not None and tick_type in (4, 68):
            subscription.on_last(price, size)

    def _on_tick_string(self, req_id: int, tick_type: int, value: str) -> None:
        """Forward live or delayed last-trade timestamps in Unix seconds."""
        self._previous_tick_string(req_id, tick_type, value)
        subscription = self._subscriptions.get(req_id)
        if subscription is not None and tick_type in (45, 88):
            subscription.on_timestamp(int(value))

    def _on_market_data_type(self, req_id: int, market_data_type: int) -> None:
        """Forward the actual data mode while preserving Ticker state."""
        self._previous_market_data_type(req_id, market_data_type)
        subscription = self._subscriptions.get(req_id)
        if subscription is not None:
            subscription.on_market_data_type(market_data_type)


class IBKRDelayedMarketDataAdapter:
    """Publish assembled delayed market events for one instrument.

    Testing convention: pair a reported source timestamp with the next
    last-price update and its accompanying size. Consume that timestamp
    after assembling the event. This approximates individual transactions.

    Start, stop and callbacks run on the IBKR event loop. The injected
    publisher must return promptly. Configure delayed mode on the session
    before starting subscriptions.
    """

    def __init__(
        self,
        instruments: IBKRInstruments,
        symbol: str,
        *,
        feed: IBKRQuoteFeed,
        publish_market_trade: Callable[[MarketTradeReceived], None],
    ) -> None:
        self._instruments = instruments
        self._symbol = symbol
        self._feed = feed
        self._publish_market_trade = publish_market_trade
        self._req_id: int | None = None
        self._pending_time: datetime | None = None
        self._market_data_type: int | None = None

    def start(self) -> None:
        """Submit one subscription and reset its assembly state."""
        if self._req_id is not None:
            return

        contract = self._instruments.resolve(self._symbol)

        self._pending_time = None
        self._market_data_type = None

        self._req_id = self._feed.subscribe(
            contract,
            on_last=self._on_last,
            on_timestamp=self._on_timestamp,
            on_market_data_type=self._on_market_data_type,
        )


    def stop(self) -> None:
        """Cancel the subscription and discard incomplete assembly state."""
        if self._req_id is None:
            return

        self._feed.cancel(self._req_id)
        self._req_id = None
        self._pending_time = None
        self._market_data_type = None


    def _on_market_data_type(self, mode: int) -> None:
        """Require delayed streaming and invalidate state on another mode."""
        self._market_data_type = mode
        if mode != 3:
            self._pending_time = None
            raise ValueError(f"Expected delayed market data, received mode {mode}")


    def _on_timestamp(self, unix_seconds: int) -> None:
        """Store the latest reported source timestamp for the next price."""
        self._pending_time = datetime.fromtimestamp(unix_seconds, tz=timezone.utc)


    def _on_last(self, price: float, size: float) -> None:
        """Publish one assembled event once mode and timestamp are known."""
        if self._market_data_type != 3 or self._pending_time is None:
            return

        event = MarketTradeReceived(
            symbol=self._symbol,
            timestamp_utc=self._pending_time,
            price=Decimal(str(price)),
            size=Decimal(str(size)),
        )
        self._pending_time = None
        self._publish_market_trade(event)
