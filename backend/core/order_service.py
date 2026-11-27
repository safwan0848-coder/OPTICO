"""Transactional fulfillment transitions sourced from finalized POS invoices."""
import hashlib
import json
import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from .models import (
    ALLOWED_ORDER_TRANSITIONS,
    ENTRY_RECEIVED,
    ENTRY_SALE,
    ORDER_DELIVERED,
    ORDER_FITTING,
    ORDER_READY,
    ORDER_RECEIVED,
    ORDER_SENT_TO_LAB,
    ORDER_STATUS_CHOICES,
    BranchStock,
    Order,
    OrderStatusEvent,
    PosInvoice,
    StockMovement,
)
from .pos_sales import collect_invoice_balance


class OrderActionConflict(APIException):
    status_code = 409
    default_detail = "This retry UUID was already used for different order details."
    default_code = "order_action_conflict"


def _action_fingerprint(order, action, actor, data):
    value = {
        "order": order.pk,
        "branch": order.branch_id,
        "actor": actor.pk,
        "action": action,
        "status": data.get("status"),
        "lab_or_supplier": (data.get("lab_or_supplier") or "").strip(),
        "expected_date": (
            data.get("expected_date").isoformat() if data.get("expected_date") else ""
        ),
        "received_quantity": data.get("received_quantity"),
        "reference": (data.get("reference") or "").strip(),
        "note": (data.get("note") or "").strip(),
        "payments": [
            {
                "method": payment["method"],
                "amount": str(payment["amount"]),
                "reference": (payment.get("reference") or "").strip(),
            }
            for payment in (data.get("payments") or [])
        ],
    }
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def _replayed_event(key, expected, order_id):
    event = OrderStatusEvent.objects.filter(retry_uuid=key).first()
    if event is None:
        return None
    if event.order_id != order_id or event.request_fingerprint != expected:
        raise OrderActionConflict()
    return event


def _record_event(order, from_status, to_status, action, actor, data, key, expected):
    try:
        return OrderStatusEvent.objects.create(
            order=order,
            from_status=from_status,
            to_status=to_status,
            action=action,
            actor=actor,
            note=(data.get("note") or "").strip(),
            reference=(data.get("reference") or "").strip(),
            request_fingerprint=expected,
            retry_uuid=key,
        )
    except IntegrityError as exc:
        event = _replayed_event(key, expected, order.pk)
        if event is not None:
            return event
        raise OrderActionConflict() from exc


def _apply_status(order, to_status, data):
    now = timezone.now()
    order.status = to_status
    update_fields = ["status", "updated_at"]
    if to_status == ORDER_SENT_TO_LAB:
        order.sent_to_lab_at = now
        update_fields.append("sent_to_lab_at")
    elif to_status == ORDER_RECEIVED:
        order.received_at = now
        update_fields.append("received_at")
    elif to_status == ORDER_FITTING:
        order.fitting_at = now
        update_fields.append("fitting_at")
    elif to_status == ORDER_READY:
        order.ready_at = now
        update_fields.append("ready_at")
    elif to_status == ORDER_DELIVERED:
        order.delivered_at = now
        update_fields.append("delivered_at")
    if data.get("expected_date"):
        order.expected_date = data["expected_date"]
        update_fields.append("expected_date")
    order.save(update_fields=update_fields)

    sourcings = order.sourcings.all()
    if to_status in (ORDER_SENT_TO_LAB, ORDER_DELIVERED):
        update = {"status": to_status, "updated_at": now}
        if to_status == ORDER_SENT_TO_LAB:
            if data.get("lab_or_supplier"):
                update["lab_or_supplier"] = data["lab_or_supplier"].strip()
            if data.get("expected_date"):
                update["expected_date"] = data["expected_date"]
        sourcings.update(**update)


def _post_sourced_stock(order, data, actor, key, expected):
    """Post one receipt and one stock issue per sourced line, replay-safely."""
    reference = (data.get("reference") or "").strip() or order.invoice.invoice_number
    sourcings = list(
        order.sourcings.select_related(
            "order_line",
            "order_line__product",
            "order_line__variant",
        ).filter(order_line__sourced_stock_posted=False)
    )
    if not sourcings:
        raise ValidationError(
            {"status": "This order has no pending externally sourced stock."}
        )
    now = timezone.now()
    for sourcing in sourcings:
        line = sourcing.order_line
        quantity = data.get("received_quantity") or line.quantity
        if quantity != line.quantity:
            raise ValidationError(
                {
                    "received_quantity": (
                        f"Line {line.line_number} expects exactly {line.quantity} units."
                    )
                }
            )
        stock, _ = BranchStock.objects.select_for_update().get_or_create(
            branch=order.branch,
            product=line.product,
            variant=line.variant,
            defaults={"quantity_on_hand": 0},
        )
        stock.quantity_on_hand += quantity
        stock.save(update_fields=["quantity_on_hand", "updated_at"])
        StockMovement.objects.create(
            branch=order.branch,
            product=line.product,
            variant=line.variant,
            entry_type=ENTRY_RECEIVED,
            quantity_added=quantity,
            quantity_removed=0,
            balance_after=stock.quantity_on_hand,
            reference=reference,
            note=f"Received sourced item for order {order.pk}, line {line.line_number}.",
            actor=actor,
            idempotency_key=f"sourcing-receipt:{sourcing.pk}:{key}",
        )
        stock.quantity_on_hand -= quantity
        stock.save(update_fields=["quantity_on_hand", "updated_at"])
        issue_movement = StockMovement.objects.create(
            branch=order.branch,
            product=line.product,
            variant=line.variant,
            entry_type=ENTRY_SALE,
            quantity_added=0,
            quantity_removed=quantity,
            balance_after=stock.quantity_on_hand,
            reference=reference,
            note=f"Issued sourced item for order {order.pk}, line {line.line_number} once.",
            actor=actor,
            idempotency_key=f"sourcing-issue:{sourcing.pk}:{key}",
        )
        sourcing.status = ORDER_RECEIVED
        sourcing.received_at = now
        sourcing.received_quantity = quantity
        sourcing.stock_movement = issue_movement
        if data.get("lab_or_supplier"):
            sourcing.lab_or_supplier = data["lab_or_supplier"].strip()
        if data.get("expected_date"):
            sourcing.expected_date = data["expected_date"]
        sourcing.save(
            update_fields=[
                "status",
                "received_at",
                "received_quantity",
                "stock_movement",
                "lab_or_supplier",
                "expected_date",
                "updated_at",
            ]
        )
        line.sourced_stock_posted = True
        line.save(update_fields=["sourced_stock_posted"])


def _load_order(order_id, branch):
    order = (
        Order.objects.select_for_update()
        .select_related("branch", "invoice", "customer")
        .filter(pk=order_id, branch=branch)
        .first()
    )
    if order is None:
        raise NotFound("Order not found.")
    return order


def transition_order(order_id, branch, to_status, data, actor):
    """Apply one audited, replay-safe status transition within a branch."""
    if to_status not in dict(ORDER_STATUS_CHOICES):
        raise ValidationError({"status": "Unknown order status."})
    action = "receive" if to_status == ORDER_RECEIVED else "status"
    with transaction.atomic():
        order = _load_order(order_id, branch)
        key = data["retry_uuid"]
        expected = _action_fingerprint(order, action, actor, data)
        event = _replayed_event(key, expected, order.pk)
        if event is not None:
            return order, True

        allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
        if to_status not in allowed:
            raise ValidationError(
                {
                    "status": (
                        f"Cannot move an order from {order.status} to {to_status}."
                    )
                }
            )
        if to_status == ORDER_SENT_TO_LAB and not (
            data.get("lab_or_supplier") or ""
        ).strip():
            raise ValidationError(
                {"lab_or_supplier": "Assign a lab or supplier before dispatch."}
            )
        if to_status == ORDER_RECEIVED:
            _post_sourced_stock(order, data, actor, key, expected)
        previous_status = order.status
        _apply_status(order, to_status, data)
        _record_event(
            order,
            previous_status,
            to_status,
            action,
            actor,
            data,
            key,
            expected,
        )
        return order, False


def deliver_order(order_id, branch, data, actor):
    """Collect any balance through POS and finalize delivery in one transaction."""
    with transaction.atomic():
        order = _load_order(order_id, branch)
        key = data["retry_uuid"]
        expected = _action_fingerprint(order, "deliver", actor, data)
        event = _replayed_event(key, expected, order.pk)
        if event is not None:
            return order, True
        if order.status != ORDER_READY:
            raise ValidationError(
                {"status": "Only a ready order can be marked delivered."}
            )
        invoice = PosInvoice.objects.select_for_update().get(pk=order.invoice_id)
        balance = invoice.total - invoice.paid
        payments = data.get("payments") or []
        if balance > Decimal("0.00"):
            if not payments:
                raise ValidationError(
                    {"payments": "Collect the outstanding balance before delivery."}
                )
            collect_invoice_balance(
                invoice.pk,
                branch,
                {
                    "payments": payments,
                    "retry_uuid": uuid.uuid5(key, f"balance:{order.pk}"),
                },
                actor,
            )
        elif payments:
            raise ValidationError(
                {"payments": "This invoice is already fully paid."}
            )
        previous = order.status
        _apply_status(order, ORDER_DELIVERED, data)
        order.sourcings.update(status=ORDER_DELIVERED)
        _record_event(
            order,
            previous,
            ORDER_DELIVERED,
            "deliver",
            actor,
            data,
            key,
            expected,
        )
        return order, False
