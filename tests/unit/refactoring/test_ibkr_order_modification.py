from dataclasses import asdict
from decimal import Decimal

import pytest
from ib_insync import LimitOrder, Order, StopOrder

from investiq.refactoring.contracts.commands.orders import ModifyOrder
from investiq.refactoring.contracts import CommandId, OrderId
from investiq.refactoring.contracts import Limit, StopMarket
from investiq.refactoring.ibkr_order_mapping import build_modified_order


def _current_order(order_type: str) -> Order:
    order_class = LimitOrder if order_type == "LMT" else StopOrder
    return order_class(
        "SELL", 5, 100.0,
        orderId=42, clientId=7, parentId=41, account="paper-test",
        tif="DAY", transmit=False,
    )


@pytest.mark.parametrize(
    "order_type, quantity, execution, changes",
    [
        pytest.param(
            "LMT", None, Limit(Decimal("102")),
            {"lmtPrice": 102.0}, id="limit-price-only",
        ),
        pytest.param(
            "LMT", Decimal("8"), None,
            {"totalQuantity": 8.0}, id="quantity-only",
        ),
        pytest.param(
            "LMT", Decimal("8"), Limit(Decimal("102")),
            {"totalQuantity": 8.0, "lmtPrice": 102.0}, id="price-and-quantity",
        ),
        pytest.param(
            "STP", None, StopMarket(Decimal("98")),
            {"auxPrice": 98.0}, id="stop-price-only",
        ),
    ],
)
def test_build_modified_order_changes_only_requested_fields(
    order_type: str,
    quantity: Decimal | None,
    execution: Limit | StopMarket | None,
    changes: dict[str, float],
) -> None:
    original = _current_order(order_type)
    before = asdict(original)
    command = ModifyOrder(
        CommandId("modify-1"), OrderId("order-1"),
        total_quantity=quantity, new_execution=execution,
    )

    updated = build_modified_order(original, command)

    assert updated is not original
    assert asdict(original) == before
    assert asdict(updated) == {**before, **changes}


@pytest.mark.parametrize(
    "order_type, execution",
    [
        pytest.param("LMT", StopMarket(Decimal("98")), id="limit-to-stop"),
        pytest.param("STP", Limit(Decimal("102")), id="stop-to-limit"),
    ],
)
def test_build_modified_order_rejects_execution_type_changes(
    order_type: str, execution: Limit | StopMarket,
) -> None:
    original = _current_order(order_type)
    command = ModifyOrder(
        CommandId("modify-1"), OrderId("order-1"), new_execution=execution,
    )

    with pytest.raises(ValueError, match="Cannot apply"):
        build_modified_order(original, command)
