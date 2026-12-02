import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import Mock

from eventkit import Event
from ib_insync import CommissionReport, Execution, Fill, IB, Stock, Trade

from investiq.refactoring.contracts.identities import OrderId
from investiq.refactoring.contracts.inputs.broker import ExecutionReceived
from investiq.refactoring.contracts.orders.types import Side
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


def test_ibkr_fill_event_publishes_canonical_execution() -> None:

    async def scenario() -> None:
        contract = Stock("AAPL", "SMART", "USD")
        order_id = OrderId("tp-1")
        published: list[ExecutionReceived] = []

        ib = Mock(spec=IB)
        ib.client = Mock()
        ib.client.isReady.return_value = True
        ib.client.clientId = 1
        ib.openOrderEvent = Event("openOrderEvent")
        ib.errorEvent = Event("errorEvent")
        adapter = IBKRExecutionAdapter(
            ib,
            instruments=IBKRInstruments({"AAPL": contract}),
            registry=IBKROrderRegistry(),
            account="paper-test",
            publish_order_status=Mock(),
            publish_order_terms=Mock(),
            publish_request_rejected=Mock(),
            publish_execution=published.append,
            publish_commission=Mock(),
        )

        trade = Trade(contract=contract)
        adapter._subscribe_to_trade(trade, order_id, "AAPL")
        timestamp = datetime(2026, 11, 15, 16, 0, tzinfo=timezone.utc)
        execution = Execution(
            execId="exec-2",
            time=timestamp,
            side="SLD",
            shares=40,
            cumQty=80,
            price=353.25,
        )
        fill = Fill(contract, execution, CommissionReport(), timestamp)

        trade.fillEvent.emit(trade, fill)

        assert published == [
            ExecutionReceived(
                order_id=order_id,
                execution_id="exec-2",
                symbol="AAPL",
                timestamp_utc=timestamp,
                side=Side.SELL,
                quantity=Decimal("40"),
                price=Decimal("353.25"),
            )
        ]

    asyncio.run(scenario())
