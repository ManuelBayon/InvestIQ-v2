import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import Mock

import pytest
from eventkit import Event
from ib_insync import CommissionReport, Execution, Fill, IB, Stock, Trade
from ib_insync.util import UNSET_DOUBLE

from investiq.refactoring.contracts.identities import OrderId
from investiq.refactoring.contracts.inputs.broker import ExecutionCommissionReceived
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


def _commission_scenario(
    report: CommissionReport,
    published: list[ExecutionCommissionReceived],
) -> tuple[IBKRExecutionAdapter, Trade, Fill]:

    contract = Stock("AAPL", "SMART", "USD")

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
        publish_execution=Mock(),
        publish_commission=published.append,
    )

    trade = Trade(contract=contract)
    timestamp = datetime.now(timezone.utc)
    execution = Execution(execId=report.execId, time=timestamp)
    fill = Fill(contract, execution, report, timestamp)
    return adapter, trade, fill


def test_ibkr_commission_event_publishes_canonical_commission() -> None:

    async def scenario() -> None:
        published: list[ExecutionCommissionReceived] = []
        report = CommissionReport(execId="exec-2", commission=0.35, currency=" usd ")
        adapter, trade, fill = _commission_scenario(report, published)
        adapter._subscribe_to_trade(trade, OrderId("tp-1"), "AAPL")

        trade.commissionReportEvent.emit(trade, fill, report)

        assert published == [
            ExecutionCommissionReceived(
                execution_id="exec-2",
                commission=Decimal("0.35"),
                currency="USD",
            )
        ]

    asyncio.run(scenario())


def test_ibkr_commission_callback_rejects_unset_amount() -> None:
    async def scenario() -> None:
        published: list[ExecutionCommissionReceived] = []
        report = CommissionReport(
            execId="exec-2", commission=UNSET_DOUBLE, currency="USD"
        )
        adapter, trade, fill = _commission_scenario(report, published)

        with pytest.raises(ValueError, match="commission amount is unset"):
            adapter._on_commission_report(trade, fill, report)

        assert published == []

    asyncio.run(scenario())
