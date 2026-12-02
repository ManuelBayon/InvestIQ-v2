"""Translate canonical single-order specifications into IBKR orders."""
from copy import deepcopy
from decimal import Decimal
from math import isfinite

from ib_insync import LimitOrder, MarketOrder, Order, StopOrder
from ib_insync.util import UNSET_DOUBLE

from investiq.refactoring.contracts.commands.orders import ModifyOrder
from investiq.refactoring.contracts.identities import OrderId
from investiq.refactoring.contracts.inputs.broker import OrderTermsReceived
from investiq.refactoring.contracts.orders.execution import ExecutionSpec, Limit, Market, StopMarket
from investiq.refactoring.contracts.orders.specifications import OrderSpec


def _to_ib_number(value: Decimal) -> float:
    """Convert to the client format without changing the decimal value sent."""
    number = float(value)
    if not isfinite(number) or number == UNSET_DOUBLE or Decimal(str(number)) != value:
        raise ValueError(f"Value cannot be represented in an IBKR order: {value}")
    return number


def _from_ib_number(value: float) -> Decimal:
    """Reject the IBKR unset sentinel before canonical decimal validation."""
    if value == UNSET_DOUBLE:
        raise ValueError("IBKR order term is unset")
    return Decimal(str(value))


def build_order_terms(order_id: OrderId, order: Order) -> OrderTermsReceived:
    """Snapshot the supported terms reported in an IBKR openOrder callback."""
    execution: ExecutionSpec
    if order.orderType == "MKT":
        execution = Market()
    elif order.orderType == "LMT":
        execution = Limit(_from_ib_number(order.lmtPrice))
    elif order.orderType == "STP":
        execution = StopMarket(_from_ib_number(order.auxPrice))
    else:
        raise NotImplementedError(f"Unsupported IBKR order type: {order.orderType!r}")

    return OrderTermsReceived(
        order_id=order_id,
        total_quantity=_from_ib_number(order.totalQuantity),
        execution=execution,
    )


def build_order(
        spec: OrderSpec,
        *,
        broker_id: int,
        client_id: int,
        account: str,
) -> Order:
    """Build a new market or limit order with its preallocated IBKR identity."""

    if broker_id <= 0:
        raise ValueError("An explicit positive IBKR order ID is required")
    if not account.strip():
        raise ValueError("An explicit IBKR account is required")

    action = str(spec.side)
    quantity = _to_ib_number(spec.quantity)
    execution = spec.execution

    if isinstance(execution, Market):
        order = MarketOrder(action, quantity)
    elif isinstance(execution, Limit):
        order = LimitOrder(action, quantity, _to_ib_number(execution.limit_price))
    elif isinstance(execution, StopMarket):
        order = StopOrder(action, quantity, _to_ib_number(execution.stop_price))
    else:
        raise NotImplementedError(f"Unsupported IBKR execution: {type(execution).__name__}")

    order.orderId = broker_id
    order.clientId = client_id
    order.account = account
    order.tif = str(spec.time_in_force)
    return order


def build_bracket_orders(
    members: tuple[tuple[OrderId, OrderSpec], ...],
    *,
    broker_ids: dict[OrderId, int],
    client_id: int,
    account: str,
) -> list[tuple[OrderId, Order]]:
    """Build IBKR orders from validated members, with the entry first."""
    entry_id, _ = members[0]
    parent_id = broker_ids[entry_id]
    last_index = len(members) - 1
    prepared: list[tuple[OrderId, Order]] = []

    for index, (order_id, spec) in enumerate(members):
        order = build_order(
            spec,
            broker_id=broker_ids[order_id],
            client_id=client_id,
            account=account,
        )

        if index > 0:
            order.parentId = parent_id

        order.transmit = index == last_index
        prepared.append((order_id, order))

    return prepared

def build_modified_order(current: Order, command: ModifyOrder) -> Order:
    """Copy the current IBKR order and apply the requested changes."""
    updated = deepcopy(current)

    if command.total_quantity is not None:
        updated.totalQuantity = _to_ib_number(command.total_quantity)

    execution = command.new_execution

    if isinstance(execution, Limit):
        if current.orderType != "LMT":
            raise ValueError("Cannot apply a limit price to a non-limit order")
        updated.lmtPrice = _to_ib_number(execution.limit_price)

    elif isinstance(execution, StopMarket):
        if current.orderType != "STP":
            raise ValueError("Cannot apply a stop price to a non-stop order")
        updated.auxPrice = _to_ib_number(execution.stop_price)

    return updated
