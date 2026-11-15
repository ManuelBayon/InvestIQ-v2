from dataclasses import replace
from decimal import Decimal

import pytest

from investiq.refactoring.contracts.commands.orders import (
    CancelOrder,
    ModifyOrder,
    SubmitBracket,
    SubmitOrder,
)
from investiq.refactoring.contracts import CommandId, OrderId
from investiq.refactoring.contracts import Limit, Market, StopMarket
from investiq.refactoring.contracts.orders.specifications import BracketSpec, OrderSpec
from investiq.refactoring.contracts.orders.types import Side, TimeInForce


COMMAND_ID = CommandId("command-1")
ENTRY_ID = OrderId("entry")
TP_ID = OrderId("tp")
SL_ID = OrderId("sl")

ENTRY = OrderSpec("MNQ", Side.BUY, Decimal("2"), Market(), TimeInForce.DAY)
TP = replace(ENTRY, side=Side.SELL, execution=Limit(Decimal("25100")))
SL = replace(ENTRY, side=Side.SELL, execution=StopMarket(Decimal("24900")))


def test_submit_order_requires_an_order_spec():
    assert SubmitOrder(COMMAND_ID, ENTRY_ID, ENTRY).spec == ENTRY

    with pytest.raises(TypeError, match="spec"):
        SubmitOrder(COMMAND_ID, ENTRY_ID, BracketSpec(ENTRY, TP))


@pytest.mark.parametrize("tp, sl, expected", [
    pytest.param(TP, None, ((TP_ID, TP),), id="tp-only"),
    pytest.param(None, SL, ((SL_ID, SL),), id="sl-only"),
    pytest.param(TP, SL, ((TP_ID, TP), (SL_ID, SL)), id="both-exits"),
])
def test_bracket_pairs_each_present_leg_with_its_id(tp, sl, expected):
    command = SubmitBracket(
        command_id=COMMAND_ID,
        entry_id=ENTRY_ID,
        take_profit_id=TP_ID if tp is not None else None,
        stop_loss_id=SL_ID if sl is not None else None,
        spec=BracketSpec(ENTRY, take_profit=tp, stop_loss=sl),
    )

    assert tuple(command.iter_members()) == ((ENTRY_ID, ENTRY), *expected)


@pytest.mark.parametrize("tp_id, sl_id", [
    pytest.param(None, None, id="missing-tp-id"),
    pytest.param(TP_ID, SL_ID, id="unexpected-sl-id"),
    pytest.param(ENTRY_ID, None, id="duplicate-id"),
])
def test_bracket_rejects_invalid_leg_ids(tp_id, sl_id):
    with pytest.raises(ValueError):
        SubmitBracket(COMMAND_ID, ENTRY_ID, tp_id, sl_id, BracketSpec(ENTRY, TP))


def test_modify_order_requires_a_change():
    with pytest.raises(ValueError, match="at least one modification"):
        ModifyOrder(COMMAND_ID, ENTRY_ID)


@pytest.mark.parametrize("quantity", [Decimal("0"), Decimal("-1"), Decimal("NaN")])
def test_modify_order_requires_a_positive_finite_total(quantity):
    with pytest.raises(ValueError, match="total_quantity"):
        ModifyOrder(COMMAND_ID, ENTRY_ID, total_quantity=quantity)


def test_cancel_order_requires_a_canonical_order_id():
    with pytest.raises(TypeError, match="order_id"):
        CancelOrder(COMMAND_ID, "entry")
