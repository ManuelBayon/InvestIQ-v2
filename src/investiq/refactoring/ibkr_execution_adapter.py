"""Dispatch canonical order submissions on the IBKR event loop."""

import asyncio
from collections.abc import Callable
from datetime import timezone
from decimal import Decimal

from ib_insync import IB, CommissionReport, Fill, Trade, Contract
from ib_insync.util import UNSET_DOUBLE

from investiq.refactoring.contracts.commands.orders import (
    CancelOrder,
    ModifyOrder,
    SubmitBracket,
    SubmitOrder,
)
from investiq.refactoring.contracts.identities import OrderId
from investiq.refactoring.contracts.inputs.broker import ExecutionReceived, ExecutionCommissionReceived, \
    OrderStatusReceived, OrderRequestRejected
from investiq.refactoring.contracts.inputs.broker import OrderTermsReceived
from investiq.refactoring.contracts.orders.types import Side, OrderStatus, RequestKind, RejectionReason
from investiq.refactoring.execution_port import ExecutionPort, OrderCommand
from investiq.refactoring.ibkr_instruments import IBKRInstruments
from investiq.refactoring.ibkr_order_mapping import build_order, build_bracket_orders, build_modified_order
from investiq.refactoring.ibkr_order_mapping import build_order_terms
from investiq.refactoring.ibkr_order_registry import IBKROrderRegistry

_IBKR_EXECUTION_SIDES = {"BOT": Side.BUY, "SLD": Side.SELL}

_IBKR_ORDER_STATUSES = {
    "ApiPending": OrderStatus.PENDING_SUBMIT,
    "PendingSubmit": OrderStatus.PENDING_SUBMIT,
    "PreSubmitted": OrderStatus.HELD,
    "Submitted": OrderStatus.WORKING,
    "PendingCancel": OrderStatus.PENDING_CANCEL,
    "ApiCancelled": OrderStatus.CANCELLED,
    "Cancelled": OrderStatus.CANCELLED,
    "Filled": OrderStatus.FILLED,
    "Inactive": OrderStatus.INACTIVE,
}

_IBKR_REQUEST_REJECTIONS = {
    104: (RequestKind.MODIFY, RejectionReason.ORDER_ALREADY_FILLED),
    105: (RequestKind.MODIFY, RejectionReason.ORDER_PARAMETERS_MISMATCH),
    10147: (RequestKind.CANCEL, RejectionReason.ORDER_NOT_FOUND),
    10148: (RequestKind.CANCEL, RejectionReason.ORDER_ALREADY_FILLED),
    201: (None, RejectionReason.UNSPECIFIED),
}

class IBKRExecutionAdapter(ExecutionPort):
    """Receive canonical commands and schedule processing on the IBKR loop.

    Construct on the running asyncio loop used to establish the IB connection.
    The bootstrap owns that association and the connection lifecycle. Capturing
    the current loop does not independently establish ownership of the client.

    Only dispatch() may be called from another thread. Canonical publishers
    run on the owning IBKR loop and must return promptly. One adapter owns
    the execution callbacks for this session and its registered orders.
    """

    def __init__(
        self,
        ib: IB,
        *,
        instruments: IBKRInstruments,
        registry: IBKROrderRegistry,
        account: str,
        publish_commission: Callable[[ExecutionCommissionReceived], None],
        publish_execution: Callable[[ExecutionReceived], None],
        publish_order_status: Callable[[OrderStatusReceived], None],
        publish_order_terms: Callable[[OrderTermsReceived], None],
        publish_request_rejected: Callable[[OrderRequestRejected], None],
    ) -> None:
        self._loop = asyncio.get_running_loop()

        if not ib.client.isReady():
            raise ConnectionError("IBKR must be ready before adapter initialization")

        self._ib = ib
        self._client_id = ib.client.clientId
        self._instruments = instruments
        self._registry = registry
        self._account = account

        self._publish_commission = publish_commission
        self._publish_execution = publish_execution
        self._publish_order_status = publish_order_status
        self._publish_order_terms = publish_order_terms
        self._publish_request_rejected = publish_request_rejected

        self._ib.openOrderEvent += self._on_open_order
        self._ib.errorEvent += self._on_broker_error

    def _on_open_order(self, trade: Trade) -> None:
        """Publish reported terms for registered orders and ignore other orders."""
        order = trade.order
        order_id = self._registry.get_order_id(order.clientId, order.orderId)
        if order_id is None:
            return

        self._publish_order_terms(
            build_order_terms(order_id, order)
        )


    def dispatch(self, command: OrderCommand) -> None:
        """Schedule a recognized command without waiting for broker acceptance.

        Immediate handoff failures propagate to the caller. Exceptions raised
        later by the scheduled callback reach asyncio's exception handler;
        they cannot propagate to this already completed call.
        """
        if not isinstance(command, (SubmitOrder, SubmitBracket, ModifyOrder, CancelOrder)):
            raise TypeError(f"Unsupported command type: {type(command).__name__}")

        if self._loop.is_closed():
            raise RuntimeError("The IBKR event loop is closed")

        if not self._loop.is_running():
            raise RuntimeError("The IBKR event loop is not running")

        self._loop.call_soon_threadsafe(self._process_command, command)


    def _allocate_broker_order_id(self) -> int:
        """Allocate an explicit order ID on the owning IBKR loop."""
        broker_order_id = self._ib.client.getReqId()
        if broker_order_id == 0:
            # placeOrder would replace zero with a newly allocated ID.
            broker_order_id = self._ib.client.getReqId()
        if broker_order_id <= 0:
            raise RuntimeError(f"Invalid IBKR order ID: {broker_order_id}")
        return broker_order_id


    def _process_command(self, command: OrderCommand) -> None:
        """Check technical readiness on the owning loop before execution."""
        if asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("Commands must be processed on the owning IBKR loop")

        if not self._ib.client.isReady():
            raise ConnectionError("The IBKR connection is not ready")

        if self._ib.client.clientId != self._client_id:
            raise RuntimeError("The IBKR client identity has changed")

        if isinstance(command, SubmitOrder):
            self._submit_order(command)
            return

        if isinstance(command, SubmitBracket):
            self._submit_bracket(command)
            return

        if isinstance(command, CancelOrder):
            self._cancel_order(command)
            return

        if isinstance(command, ModifyOrder):
            self._modify_order(command)
            return

        raise NotImplementedError(
            f"IBKR command execution is not implemented yet: {type(command).__name__}"
        )


    def _subscribe_to_trade(
            self,
            trade: Trade,
            order_id: OrderId,
            symbol: str
    ) -> None:
        self._subscribe_to_fills(trade, order_id, symbol)
        self._subscribe_to_order_status(trade, order_id),
        trade.commissionReportEvent += self._on_commission_report


    def _submit_order(self, command: SubmitOrder) -> None:
        """Submit an order and subscribe to its Trade on the IBKR loop."""
        contract = self._instruments.resolve(command.spec.symbol)
        broker_order_id = self._allocate_broker_order_id()
        order = build_order(
            command.spec,
            broker_id=broker_order_id,
            client_id=self._client_id,
            account=self._account,
        )

        self._registry.reserve(
            order_id=command.order_id,
            client_id=self._client_id,
            broker_order_id=broker_order_id,
        )

        trade = self._ib.placeOrder(contract, order)
        self._registry.attach_trade(command.order_id, trade)
        self._subscribe_to_trade(trade, command.order_id, command.spec.symbol)


    def _submit_bracket(self, command: SubmitBracket) -> None:
        """Submit a native IBKR bracket on the owning event loop."""
        contract = self._instruments.resolve(command.spec.entry.symbol)
        members = tuple(command.iter_members())

        broker_ids = {
            order_id: self._allocate_broker_order_id()
            for order_id, _ in members
        }

        prepared = build_bracket_orders(
            members,
            broker_ids=broker_ids,
            client_id=self._client_id,
            account=self._account,
        )

        self._registry.reserve_many(
            client_id=self._client_id,
            orders=[(order_id, order.orderId) for order_id, order in prepared],
        )

        for order_id, order in prepared:
            trade = self._ib.placeOrder(contract, order)
            self._registry.attach_trade(order_id, trade)
            self._subscribe_to_trade(trade, order_id, command.spec.entry.symbol)


    def _cancel_order(self, command: CancelOrder) -> None:
        """Request cancellation on the owning IBKR event loop."""
        trade = self._registry.get_trade(command.order_id)
        self._ib.client.cancelOrder(trade.order.orderId)


    def _modify_order(self, command: ModifyOrder) -> None:
        """Request an update to an existing order on the IBKR loop."""
        trade = self._registry.get_trade(command.order_id)
        if trade.isDone():
            raise RuntimeError(f"Order is already done: {command.order_id.value}")
        updated = build_modified_order(trade.order, command)
        self._ib.placeOrder(trade.contract, updated)

    def _subscribe_to_fills(
            self,
            trade: Trade,
            order_id: OrderId,
            symbol: str
    ) -> None:
        """Subscribe to this trade's fills and publish canonical execution events."""

        def on_fill(_trade:Trade, fill:Fill) -> None:
            execution = fill.execution
            if execution.time.utcoffset() is None:
                raise ValueError("IBKR execution timestamp has no timezone")

            event = ExecutionReceived(
                order_id=order_id,
                execution_id=execution.execId,
                symbol=symbol,
                timestamp_utc=execution.time.astimezone(timezone.utc),
                side=_IBKR_EXECUTION_SIDES[execution.side],
                quantity=Decimal(str(execution.shares)),
                price=Decimal(str(execution.price))
            )
            self._publish_execution(event)

        trade.fillEvent += on_fill


    def _on_commission_report(
            self,
            trade: Trade,
            fill: Fill,
            report: CommissionReport
    ) -> None:
        """Normalize and publish an IBKR commission report keyed by execution ID."""
        if report.commission == UNSET_DOUBLE:
            raise ValueError("IBKR commission amount is unset")
        event  = ExecutionCommissionReceived(
            execution_id=report.execId,
            currency=report.currency.strip().upper(),
            commission=Decimal(str(report.commission))
        )
        self._publish_commission(event)

    def _subscribe_to_order_status(self, trade: Trade, order_id: OrderId) -> None:
        """Publish canonical status observations for this trade."""

        def on_status(updated_trade: Trade) -> None:
            snapshot = updated_trade.orderStatus
            status = _IBKR_ORDER_STATUSES.get(snapshot.status)

            if status is None:
                raise ValueError(f"Unsupported IBKR order status: {snapshot.status!r}")

            event = OrderStatusReceived(
                order_id=order_id,
                status=status,
                filled_quantity=Decimal(str(snapshot.filled)),
                remaining_quantity=Decimal(str(snapshot.remaining)),
            )
            self._publish_order_status(event)

        trade.statusEvent += on_status

    def _on_broker_error(
            self,
            req_id: int,
            error_code: int,
            error_message: str,
            _contract: Contract | None,
    ) -> None:
        """Publish classified request rejections for registered orders."""
        if error_code not in _IBKR_REQUEST_REJECTIONS:
            return

        order_id = self._registry.get_order_id(self._client_id, req_id)
        if order_id is None:
            return

        request_kind, reason = _IBKR_REQUEST_REJECTIONS[error_code]

        event = OrderRequestRejected(
            order_id=order_id,
            request_kind=request_kind,
            reason=reason,
            source_code=str(error_code),
            message=error_message,
        )
        self._publish_request_rejected(event)
