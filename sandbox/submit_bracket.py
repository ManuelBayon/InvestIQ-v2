import asyncio
from dataclasses import replace
from decimal import Decimal
from os import environ
from uuid import uuid4

from ib_insync import IB, Stock, Trade, Fill, CommissionReport

from investiq.refactoring.contracts.commands.orders import SubmitBracket
from investiq.refactoring.contracts.identities import CommandId, OrderId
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
QUANTITY = "500"
LIMIT_PRICE = "320"
TP_PRICE = "330"
SL_PRICE = "310"


def on_status(trade: Trade) -> None:
    order = trade.order
    status = trade.orderStatus
    print(
        f"OnStatus: orderId={order.orderId}, parentId={order.parentId}, "
        f"type={order.orderType}, status={status.status}, "
        f"totalQuantity={order.totalQuantity}, "
        f"filled={status.filled}, remaining={status.remaining}, "
        f"whyHeld={status.whyHeld!r}"
    )


def on_fill(trade: Trade, fill: Fill) -> None:
    execution = fill.execution
    print(
        f"OnFill: "
        f"orderId={trade.order.orderId}, "
        f"shares={execution.shares}, "
        f"cumQty={execution.cumQty}, "

        f"totalQuantity={trade.order.totalQuantity}, "
        f"filled={trade.orderStatus.filled}, "
        f"remaining={trade.orderStatus.remaining}."
    )


def on_commission_report(trade:Trade, fill:Fill, report:CommissionReport) -> None:
    return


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
            on_order_status=on_status,
            on_fill=on_fill,
            on_commission_report=on_commission_report,
        )

        await asyncio.to_thread(adapter.dispatch, command)
        await asyncio.sleep(5)

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
