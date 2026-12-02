import asyncio
from decimal import Decimal
from unittest.mock import Mock

import pytest
from eventkit import Event
from ib_insync import IB, Stock, Trade

from investiq.refactoring.contracts.identities import OrderId
from investiq.refactoring.contracts.inputs.broker import OrderStatusReceived
from investiq.refactoring.contracts.orders.types import OrderStatus
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


def _make_adapter(published: list[OrderStatusReceived]) -> IBKRExecutionAdapter:
    ib = Mock(spec=IB)
    ib.client = Mock()
    ib.client.isReady.return_value = True
    ib.client.clientId = 1
    ib.openOrderEvent = Event("openOrderEvent")
    ib.errorEvent = Event("errorEvent")
    return IBKRExecutionAdapter(
        ib,
        instruments=IBKRInstruments({"AAPL": Stock("AAPL", "SMART", "USD")}),
        registry=IBKROrderRegistry(),
        account="paper-test",
        publish_order_status=published.append,
        publish_order_terms=Mock(),
        publish_request_rejected=Mock(),
        publish_execution=Mock(),
        publish_commission=Mock(),
    )


def test_trade_status_event_uses_each_leg_canonical_id() -> None:
    async def scenario() -> None:
        published: list[OrderStatusReceived] = []
        adapter = _make_adapter(published)
        entry_id = OrderId("entry-1")
        stop_id = OrderId("stop-1")
        entry = Trade()
        stop = Trade()
        adapter._subscribe_to_trade(entry, entry_id, "AAPL")
        adapter._subscribe_to_trade(stop, stop_id, "AAPL")

        entry.orderStatus.status = "Submitted"
        entry.orderStatus.filled = 40
        entry.orderStatus.remaining = 60
        entry.statusEvent.emit(entry)

        stop.orderStatus.status = "PreSubmitted"
        stop.orderStatus.remaining = 40
        stop.statusEvent.emit(stop)

        assert published == [
            OrderStatusReceived(
                order_id=entry_id,
                status=OrderStatus.WORKING,
                filled_quantity=Decimal("40"),
                remaining_quantity=Decimal("60"),
            ),
            OrderStatusReceived(
                order_id=stop_id,
                status=OrderStatus.HELD,
                filled_quantity=Decimal("0"),
                remaining_quantity=Decimal("40"),
            ),
        ]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "ibkr_status, expected_status",
    [
        ("ApiPending", OrderStatus.PENDING_SUBMIT),
        ("PendingSubmit", OrderStatus.PENDING_SUBMIT),
        ("PendingCancel", OrderStatus.PENDING_CANCEL),
        ("Cancelled", OrderStatus.CANCELLED),
        ("ApiCancelled", OrderStatus.CANCELLED),
        ("Filled", OrderStatus.FILLED),
        ("Inactive", OrderStatus.INACTIVE),
    ],
)
def test_ibkr_status_maps_to_canonical_status(
    ibkr_status: str, expected_status: OrderStatus
) -> None:
    async def scenario() -> None:
        published: list[OrderStatusReceived] = []
        adapter = _make_adapter(published)
        order_id = OrderId("order-1")
        trade = Trade()
        adapter._subscribe_to_order_status(trade, order_id)

        trade.orderStatus.status = ibkr_status
        trade.orderStatus.filled = 40
        trade.statusEvent.emit(trade)

        assert published == [
            OrderStatusReceived(
                order_id=order_id,
                status=expected_status,
                filled_quantity=Decimal("40"),
                remaining_quantity=Decimal("0"),
            )
        ]

    asyncio.run(scenario())
