"""Submit one limit order and cancel it through the adapter on TWS Paper."""

import asyncio
from decimal import Decimal
from uuid import uuid4

from ib_insync import IB, Trade, OrderStatus, Future

from investiq.refactoring.contracts.commands.orders import CancelOrder, SubmitOrder
from investiq.refactoring.contracts.identities import CommandId, OrderId
from investiq.refactoring.contracts.orders.execution import Limit
from investiq.refactoring.contracts.orders.specifications import OrderSpec
from investiq.refactoring.contracts.orders.types import Side, TimeInForce
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


PORT = 7497
CLIENT_ID = 1
SYMBOL = "MNQ"
LIMIT_PRICE = Decimal("25000")  # Adjust below the current ask in TWS Paper.
TIMEOUT = 30
paper_account = environ["INVESTIQ_IBKR_PAPER_ACCOUNT"]


async def main() -> None:

    order_id = OrderId(uuid4().hex)
    registry = IBKROrderRegistry()

    submitted = asyncio.Event()
    done = asyncio.Event()

    def on_status(trade: Trade) -> None:
        status = trade.orderStatus.status
        print(f"orderId={trade.order.orderId} status={status}")

        if status in {OrderStatus.PreSubmitted, OrderStatus.Submitted}:
            submitted.set()

        elif trade.isDone() or status == OrderStatus.Inactive:
            done.set()
            submitted.set()

    ib = IB()
    ib.errorEvent += print

    try:
        await ib.connectAsync("127.0.0.1", PORT, clientId=CLIENT_ID)
        if paper_account not in ib.managedAccounts():
            raise RuntimeError("Le compte Paper attendu est absent de la session TWS")

        adapter = IBKRExecutionAdapter(
            ib,
            instruments=IBKRInstruments({SYMBOL: Future(symbol=SYMBOL, localSymbol="MNQZ6", exchange="CME", currency="USD")}),
            registry=registry,
            account=paper_account,
            on_order_status=on_status,
            on_fill=print,
            on_commission_report=print,
        )

        submit = SubmitOrder(
            command_id=CommandId(uuid4().hex),
            order_id=order_id,
            spec=OrderSpec(
                symbol=SYMBOL,
                side=Side.BUY,
                quantity=Decimal("1"),
                execution=Limit(LIMIT_PRICE),
                time_in_force=TimeInForce.DAY,
            ),
        )

        # Simulate the canonical thread handing off the submission.
        await asyncio.to_thread(adapter.dispatch, submit)
        await asyncio.wait_for(submitted.wait(), timeout=TIMEOUT)

        trade = registry.get_trade(order_id)
        if done.is_set():
            raise RuntimeError(f"Ordre déjà terminé : {trade.orderStatus.status}")

        await asyncio.sleep(5)


        # Target the same canonical order with a new command ID.
        cancel = CancelOrder(command_id=CommandId(uuid4().hex), order_id=order_id)
        await asyncio.to_thread(adapter.dispatch, cancel)
        await asyncio.wait_for(done.wait(), timeout=TIMEOUT)

        status = trade.orderStatus.status
        if status not in {"Cancelled", "ApiCancelled"}:
            raise RuntimeError(f"Annulation non confirmée : {status}")

        print(f"Annulation observée pour orderId={trade.order.orderId}")

    except TimeoutError as exc:
        raise RuntimeError("Délai dépassé. Vérifie l’ordre dans TWS avant de relancer.") from exc

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
