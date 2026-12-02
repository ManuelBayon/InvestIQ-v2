"""Exercise canonical rejection publication without connecting to TWS."""

import asyncio
from unittest.mock import Mock

from eventkit import Event
from ib_insync import IB, Stock

from investiq.refactoring.contracts.identities import OrderId
from investiq.refactoring.contracts.inputs.broker import OrderRequestRejected
from investiq.refactoring.contracts.orders.types import (
    RejectionReason,
    RequestKind,
)
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


async def main() -> None:
    """Inject an IBKR rejection and inspect the canonical event produced."""
    client_id = 1
    broker_order_id = 352
    order_id = OrderId("order-1")
    contract = Stock("AAPL", "SMART", "USD")
    published: list[OrderRequestRejected] = []

    ib = Mock(spec=IB)
    ib.client = Mock()
    ib.client.isReady.return_value = True
    ib.client.clientId = client_id
    ib.openOrderEvent = Event("openOrderEvent")
    ib.errorEvent = Event("errorEvent")

    registry = IBKROrderRegistry()
    registry.reserve(
        order_id=order_id,
        client_id=client_id,
        broker_order_id=broker_order_id,
    )

    adapter = IBKRExecutionAdapter(
        ib,
        instruments=IBKRInstruments({"AAPL": contract}),
        registry=registry,
        account="paper-test",
        publish_order_status=Mock(),
        publish_order_terms=Mock(),
        publish_execution=Mock(),
        publish_commission=Mock(),
        publish_request_rejected=published.append,
    )

    # Emit the same arguments received through an IBKR error callback.
    ib.errorEvent.emit(
        broker_order_id,
        104,
        "Can't modify a filled order.",
        contract,
    )

    assert published == [
        OrderRequestRejected(
            order_id=order_id,
            request_kind=RequestKind.MODIFY,
            reason=RejectionReason.ORDER_ALREADY_FILLED,
            source_code="104",
            message="Can't modify a filled order.",
        )
    ]

    print(published[0])


if __name__ == "__main__":
    asyncio.run(main())