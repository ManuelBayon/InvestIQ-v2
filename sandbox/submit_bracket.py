import asyncio
from dataclasses import replace
from decimal import Decimal
from os import environ
from uuid import uuid4

from ib_insync import IB, Stock

from investiq.refactoring.contracts.commands.orders import SubmitBracket
from investiq.refactoring.contracts.identities import CommandId, OrderId
from investiq.refactoring.contracts.inputs.broker import (
    ExecutionCommissionReceived,
    ExecutionReceived,
    OrderStatusReceived,
)
from investiq.refactoring.contracts.orders.execution import Limit, StopMarket, Market
from investiq.refactoring.contracts.orders.specifications import OrderSpec, BracketSpec
from investiq.refactoring.contracts.orders.types import Side, TimeInForce
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


PAPER_ACCOUNT = environ["INVESTIQ_IBKR_PAPER_ACCOUNT"]
PORT = 7497
CLIENT_ID = 1
SYMBOL = "AAPL"
QUANTITY = "1"
LIMIT_PRICE = "320"
TP_PRICE = "330"
SL_PRICE = "310"


def on_status(event: OrderStatusReceived) -> None:
    """Display the canonical state and quantities reported for a bracket leg."""
    print(
        f"OnStatus: orderId={event.order_id.value}, status={event.status}, "
        f"filled={event.filled_quantity}, remaining={event.remaining_quantity}"
    )


def on_fill(event: ExecutionReceived) -> None:
    """Display an individual canonical execution for a bracket leg."""
    print(
        f"OnFill: orderId={event.order_id.value}, "
        f"execId={event.execution_id}, side={event.side}, "
        f"quantity={event.quantity}, price={event.price}, "
        f"time={event.timestamp_utc}"
    )


def on_commission_report(event: ExecutionCommissionReceived) -> None:
    """Display the canonical commission associated with an execution."""
    print(event)


async def main() -> None:
    entry = OrderSpec(
        symbol=SYMBOL,
        side=Side.BUY,
        quantity=Decimal(QUANTITY),
        execution=Market(),
        time_in_force=TimeInForce.DAY,
    )

    command = SubmitBracket(
        command_id=CommandId(uuid4().hex),
        entry_id=OrderId(uuid4().hex),
        take_profit_id=OrderId(uuid4().hex),
        stop_loss_id=OrderId(uuid4().hex),
        spec=BracketSpec(
            entry=entry,
            take_profit=replace(entry, side=Side.SELL, execution=Limit(Decimal(TP_PRICE))),
            stop_loss=replace(entry, side=Side.SELL, execution=StopMarket(Decimal(SL_PRICE))),
        )
    )

    ib = IB()
    ib.errorEvent += print

    try:
        await ib.connectAsync("127.0.0.1", PORT, clientId=CLIENT_ID)

        if PAPER_ACCOUNT not in ib.managedAccounts():
            raise RuntimeError("Le compte Paper attendu est absent de la session TWS")

        adapter = IBKRExecutionAdapter(
            ib,
            instruments=IBKRInstruments(
                {SYMBOL: Stock(SYMBOL, "SMART", "USD")}
            ),
            registry=IBKROrderRegistry(),
            account=PAPER_ACCOUNT,
            publish_order_status=on_status,
            publish_order_terms=print,
            publish_execution=on_fill,
            publish_commission=on_commission_report,
            publish_request_rejected=print,
        )

        await asyncio.to_thread(adapter.dispatch, command)
        await asyncio.sleep(5)

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
