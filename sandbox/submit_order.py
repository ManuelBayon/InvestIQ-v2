import asyncio
from decimal import Decimal
from os import environ
from uuid import uuid4

from ib_insync import IB, Stock

from investiq.refactoring.contracts.commands.orders import SubmitOrder
from investiq.refactoring.contracts.identities import CommandId, OrderId
from investiq.refactoring.contracts.inputs.broker import OrderStatusReceived
from investiq.refactoring.contracts.orders.execution import Market
from investiq.refactoring.contracts.orders.specifications import OrderSpec
from investiq.refactoring.contracts.orders.types import Side, TimeInForce
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


PAPER_ACCOUNT = environ["INVESTIQ_IBKR_PAPER_ACCOUNT"]
PORT = 7497
CLIENT_ID = 1
SYMBOL = "AAPL"
LIMIT_PRICE = 25000


def on_status(event: OrderStatusReceived) -> None:
    print(f"orderId={event.order_id} status={event.status}")


async def main() -> None:
    command = SubmitOrder(
        command_id=CommandId(uuid4().hex),
        order_id=OrderId(uuid4().hex),
        spec=OrderSpec(
            symbol=SYMBOL,
            side=Side.BUY,
            quantity=Decimal("1"),
            execution=Market(),
            time_in_force=TimeInForce.DAY,
        ),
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
            publish_execution=print,
            publish_commission=print,
            publish_request_rejected=print,
        )

        await asyncio.to_thread(adapter.dispatch, command)
        await asyncio.sleep(5)

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
