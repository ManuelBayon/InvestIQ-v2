"""Submit one limit order and cancel it through the adapter on TWS Paper."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from os import environ
from uuid import uuid4

from ib_insync import IB, Future

from investiq.refactoring.contracts.commands.orders import CancelOrder, SubmitBracket
from investiq.refactoring.contracts.identities import CommandId, OrderId
from investiq.refactoring.contracts.inputs.broker import OrderStatusReceived
from investiq.refactoring.contracts.orders.execution import Limit, StopMarket
from investiq.refactoring.contracts.orders.specifications import OrderSpec, BracketSpec
from investiq.refactoring.contracts.orders.types import OrderStatus, Side, TimeInForce
from investiq.refactoring.ibkr_execution_adapter import IBKRExecutionAdapter
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry


PORT = 7497
CLIENT_ID = 1
SYMBOL = "MNQ"
LIMIT_PRICE = Decimal("25000")
TP_PRICE = 35000
SL_PRICE = 30000
TIMEOUT = 30
paper_account = environ["INVESTIQ_IBKR_PAPER_ACCOUNT"]


async def main() -> None:

    order_id = OrderId(uuid4().hex)
    sl_id = OrderId(uuid4().hex)
    tp_id = OrderId(uuid4().hex)
    registry = IBKROrderRegistry()

    submitted = asyncio.Event()
    done = asyncio.Event()

    entry = OrderSpec(
        symbol=SYMBOL,
        side=Side.BUY,
        quantity=Decimal("1"),
        execution=Limit(Decimal(LIMIT_PRICE)),
        time_in_force=TimeInForce.DAY,
    )

    def on_status(event: OrderStatusReceived) -> None:
        """Display every leg and track readiness and completion of the entry."""
        print(
            f"orderId={event.order_id.value}, status={event.status}, "
            f"filled={event.filled_quantity}, remaining={event.remaining_quantity}"
        )
        if event.order_id != order_id:
            return

        if event.status in {OrderStatus.HELD, OrderStatus.WORKING}:
            submitted.set()

        elif event.status in {
            OrderStatus.CANCELLED,
            OrderStatus.FILLED,
            OrderStatus.INACTIVE,
            OrderStatus.REJECTED,
        }:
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
            publish_order_status=on_status,
            publish_order_terms=print,
            publish_request_rejected=print,
            publish_execution=print,
            publish_commission=print,
        )

        submit = SubmitBracket(
            command_id=CommandId(uuid4().hex),
            entry_id=order_id,
            take_profit_id=tp_id,
            stop_loss_id=sl_id,
            spec=BracketSpec(
                entry=entry,
                take_profit=replace(entry, side=Side.SELL, execution=Limit(Decimal(TP_PRICE))),
                stop_loss=replace(entry, side=Side.SELL, execution=StopMarket(Decimal(SL_PRICE))),
            )
        )

        # Simulate the canonical thread handing off the submission.
        await asyncio.to_thread(adapter.dispatch, submit)
        await asyncio.wait_for(submitted.wait(), timeout=TIMEOUT)

        trade = registry.get_trade(order_id)
        sl = registry.get_trade(sl_id)
        tp = registry.get_trade(tp_id)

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

        await asyncio.sleep(5)


    except TimeoutError as exc:
        raise RuntimeError("Délai dépassé. Vérifie l’ordre dans TWS avant de relancer.") from exc

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
