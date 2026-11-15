from dataclasses import replace
from decimal import Decimal

import pytest

from investiq.refactoring.contracts import Limit, Market
from investiq.refactoring.contracts.orders.specifications import BracketSpec, OrderSpec
from investiq.refactoring.contracts.orders.types import Side, TimeInForce


ENTRY = OrderSpec("MNQ", Side.BUY, Decimal("2"), Market(), TimeInForce.DAY)
TP = replace(ENTRY, side=Side.SELL, execution=Limit(Decimal("25100")))


@pytest.mark.parametrize("exit_spec, message", [
    pytest.param(replace(TP, symbol="NQ"), "entry instrument", id="different-instrument"),
    pytest.param(replace(TP, side=Side.BUY), "oppose the entry side", id="same-side"),
    pytest.param(replace(TP, quantity=Decimal("1")), "quantity must equal", id="different-quantity"),
])
def test_bracket_requires_a_compatible_exit(exit_spec, message):
    with pytest.raises(ValueError, match=message):
        BracketSpec(ENTRY, take_profit=exit_spec)
