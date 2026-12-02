import asyncio
from decimal import Decimal
from os import environ
from uuid import uuid4

from ib_insync import IB, Stock, Trade

from investiq.refactoring.contracts.commands.orders import CancelOrder, ModifyOrder, SubmitOrder
from investiq.refactoring.contracts.identities import CommandId, OrderId
from investiq.refactoring.contracts.inputs.broker import OrderStatusReceived
from investiq.refactoring.contracts.orders.execution import Limit
from investiq.refactoring.contracts.orders.specifications import OrderSpec
from investiq.refactoring.contracts.orders.types import OrderStatus, Side, TimeInForce
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


PORT = 7497
CLIENT_ID = 1
SYMBOL = "AAPL"
INITIAL_PRICE = Decimal("320")
NEW_PRICE = Decimal("321")
TIMEOUT = 30


async def main() -> None:
    paper_account = environ["INVESTIQ_IBKR_PAPER_ACCOUNT"]
    order_id = OrderId(uuid4().hex)
    registry = IBKROrderRegistry()

    initial_price_seen = asyncio.Event()
    new_price_seen = asyncio.Event()
    cancelled = asyncio.Event()

    def on_open_order(trade: Trade) -> None:
        try:
            target = registry.get_trade(order_id)
        except (KeyError, RuntimeError):
            return

        if trade is not target:
            return

        price = trade.order.lmtPrice
        if price == INITIAL_PRICE:
            initial_price_seen.set()
            print(f"OpenOrder: InitialPrice orderId={trade.order.orderId} lmtPrice={price}")
        elif price == NEW_PRICE:
            print(f"OpenOrder: NewPrice orderId={trade.order.orderId} lmtPrice={price}")
            new_price_seen.set()


    def on_status(event: OrderStatusReceived) -> None:
        """Observe canonical cancellation of the order being modified."""
        print(f"orderId={event.order_id.value}, status={event.status}")
        if (
            event.order_id == order_id
            and event.status == OrderStatus.CANCELLED
        ):
            cancelled.set()


    ib = IB()
    ib.errorEvent += print

    try:
        await ib.connectAsync("127.0.0.1", PORT, clientId=CLIENT_ID)
        if paper_account not in ib.managedAccounts():
            raise RuntimeError("Le compte Paper attendu est absent de la session TWS")

        ib.openOrderEvent += on_open_order
        adapter = IBKRExecutionAdapter(
            ib,
            instruments=IBKRInstruments({SYMBOL: Stock(SYMBOL, "SMART", "USD")}),
            registry=registry,
            account=paper_account,
            publish_order_status=on_status,
            publish_execution=print,
            publish_commission=print,
        )

        adapter.dispatch(
            SubmitOrder(
                command_id=CommandId(uuid4().hex),
                order_id=order_id,
                spec=OrderSpec(
                    symbol=SYMBOL,
                    side=Side.BUY,
                    quantity=Decimal("1"),
                    execution=Limit(INITIAL_PRICE),
                    time_in_force=TimeInForce.DAY,
                ),
            )
        )
        await asyncio.wait_for(initial_price_seen.wait(), timeout=TIMEOUT)

        adapter.dispatch(
            ModifyOrder(
                command_id=CommandId(uuid4().hex),
                order_id=order_id,
                new_execution=Limit(NEW_PRICE),
            )
        )
        await asyncio.wait_for(new_price_seen.wait(), timeout=TIMEOUT)

        adapter.dispatch(
            CancelOrder(
                command_id=CommandId(uuid4().hex),
                order_id=order_id,
            )
        )
        await asyncio.wait_for(cancelled.wait(), timeout=TIMEOUT)

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
