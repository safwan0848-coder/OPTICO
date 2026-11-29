"""Transactional invoice-linked customer returns.

A return never mutates the original invoice or its payments. Returns are
bounded by the exact quantity sold on one invoice line, and resellable returns
post one positive stock movement in the same database transaction.
"""
import hashlib
import json

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.db.models import Sum
from rest_framework.exceptions import APIException, ValidationError

from .models import (
    ENTRY_CUSTOMER_RETURN,
    FULFILLMENT_EXTERNAL,
    ORDER_DELIVERED,
    RETURN_CONDITION_RESELLABLE,
    BranchStock,
    CustomerReturn,
    PosInvoice,
    PosInvoiceLine,
    StockMovement,
)


class CustomerReturnConflict(APIException):
    status_code = 409
    default_detail = "This retry UUID was already used for a different return."
    default_code = "idempotency_conflict"


def _order_line_for(invoice_line):
    """Return the mirrored fulfillment line, if this sale had one."""
    try:
        return invoice_line.order_line
    except ObjectDoesNotExist:
        return None


def line_return_eligibility(invoice_line):
    """Return (is_eligible, reason) for one finalized invoice line."""
    order_line = _order_line_for(invoice_line)
    if order_line is not None and order_line.fulfillment == FULFILLMENT_EXTERNAL:
        order = order_line.order
        if order.status != ORDER_DELIVERED or not order.delivered_at:
            return False, "Externally sourced lines are not eligible until delivered."
        if not order_line.sourced_stock_posted:
            return False, "Externally sourced stock has not been posted for this line."
    return True, ""


def returned_quantity(invoice_line):
    prefetched = getattr(invoice_line, "_prefetched_objects_cache", {}).get(
        "customer_returns"
    )
    if prefetched is not None:
        return sum(record.quantity for record in prefetched)
    total = CustomerReturn.objects.filter(invoice_line_id=invoice_line.pk).aggregate(
        total=Sum("quantity")
    )["total"]
    return total or 0


def line_return_state(invoice_line):
    """Describe how many units of this sold line may still be returned."""
    returned = returned_quantity(invoice_line)
    eligible, reason = line_return_eligibility(invoice_line)
    remaining = max(0, invoice_line.quantity - returned)
    if not eligible:
        remaining = 0
    return {
        "eligible": eligible,
        "eligibility_reason": reason,
        "sold_quantity": invoice_line.quantity,
        "returned_quantity": returned,
        "returnable_quantity": remaining,
    }


def return_fingerprint(
    invoice,
    invoice_line,
    branch,
    actor,
    quantity,
    reason,
    condition,
    reference,
    note,
    cancellation=None,
):
    """Build a stable replay fingerprint for one return request.

    The cancellation key is included only for cancellation-generated restocks,
    so fingerprints recorded before invoice cancellations remain replayable.
    """
    normalized = {
        "invoice_id": invoice.pk,
        "invoice_line_id": invoice_line.pk,
        "branch_id": branch.pk,
        "actor_id": actor.pk,
        "quantity": quantity,
        "reason": reason,
        "condition": condition,
        "reference": (reference or "").strip(),
        "note": (note or "").strip(),
    }
    if cancellation is not None:
        normalized["cancellation_id"] = cancellation.pk
    return hashlib.sha256(
        json.dumps(normalized, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def _record_fingerprint(record):
    return return_fingerprint(
        record.invoice,
        record.invoice_line,
        record.branch,
        record.actor,
        record.quantity,
        record.reason,
        record.condition,
        record.reference,
        record.note,
        record.cancellation,
    )


def replay_or_conflict(record, expected):
    if _record_fingerprint(record) != expected:
        raise CustomerReturnConflict()
    return record


def _locked_stock_row(branch, product, variant):
    return BranchStock.objects.select_for_update(of=("self",)).filter(
        branch=branch, product=product, variant=variant
    ).first()


def _post_resellable_movement(invoice, invoice_line, quantity, reason, note, actor, key):
    """Increase exact branch stock and return the linked movement."""
    branch = invoice.branch
    stock = _locked_stock_row(branch, invoice_line.product, invoice_line.variant)
    if stock is None:
        stock = BranchStock.objects.create(
            branch=branch,
            product=invoice_line.product,
            variant=invoice_line.variant,
            quantity_on_hand=0,
        )
        stock = BranchStock.objects.select_for_update().get(pk=stock.pk)

    before = stock.quantity_on_hand
    after = before + quantity
    stock.quantity_on_hand = after
    stock.save(update_fields=["quantity_on_hand", "updated_at"])
    return StockMovement.objects.create(
        branch=branch,
        product=invoice_line.product,
        variant=invoice_line.variant,
        entry_type=ENTRY_CUSTOMER_RETURN,
        quantity_added=quantity,
        quantity_removed=0,
        balance_before=before,
        balance_after=after,
        adjustment_reason=reason,
        reference=invoice.invoice_number,
        note=note or f"Customer return against invoice line {invoice_line.line_number}.",
        actor=actor,
        idempotency_key=f"customer-return:{key}",
    )


def create_customer_return(invoice, validated_data, actor, cancellation=None):
    """Atomically record one return and, when resellable, restore branch stock.

    The invoice line is locked before the cumulative quantity is checked, so
    concurrent requests cannot both pass validation against the same remaining
    units. A replayed retry UUID returns the original record without posting a
    second return or movement. Cancellation-generated restocks pass their
    cancellation entry explicitly; ordinary returns are blocked once the
    invoice has been cancelled.
    """
    key = str(validated_data["retry_uuid"])
    quantity = validated_data["quantity"]
    reason = validated_data["reason"]
    condition = validated_data["condition"]
    reference = (validated_data.get("reference") or "").strip()
    note = (validated_data.get("note") or "").strip()
    expected = return_fingerprint(
        invoice,
        validated_data["invoice_line"],
        invoice.branch,
        actor,
        quantity,
        reason,
        condition,
        reference,
        note,
        cancellation,
    )

    with transaction.atomic():
        locked_invoice = PosInvoice.objects.select_for_update().filter(
            pk=invoice.pk
        ).first()
        if locked_invoice is None:
            raise ValidationError({"invoice": "Invoice not found."})
        if locked_invoice.status == PosInvoice.STATUS_CANCELLED and cancellation is None:
            raise ValidationError(
                {"invoice": "A cancelled invoice cannot accept a new stock return."}
            )
        invoice = locked_invoice

        existing = CustomerReturn.objects.select_for_update().filter(
            retry_uuid=key
        ).first()
        if existing is not None:
            return replay_or_conflict(existing, expected), True

        for attempt in range(2):
            try:
                with transaction.atomic():
                    invoice_line = (
                        PosInvoiceLine.objects.select_for_update()
                        .filter(pk=validated_data["invoice_line"].pk, invoice=invoice)
                        .first()
                    )
                    if invoice_line is None:
                        raise ValidationError(
                            {"line": "Select a line from this invoice."}
                        )

                    eligible, eligibility_reason = line_return_eligibility(
                        invoice_line
                    )
                    if not eligible:
                        raise ValidationError({"line": eligibility_reason})

                    already_returned = returned_quantity(invoice_line)
                    remaining = invoice_line.quantity - already_returned
                    if quantity > remaining:
                        raise ValidationError(
                            {
                                "quantity": (
                                    f"Only {remaining} of {invoice_line.quantity} units "
                                    "remain eligible to return."
                                )
                            }
                        )

                    movement = None
                    if condition == RETURN_CONDITION_RESELLABLE:
                        movement = _post_resellable_movement(
                            invoice,
                            invoice_line,
                            quantity,
                            reason,
                            note,
                            actor,
                            key,
                        )

                    record = CustomerReturn.objects.create(
                        invoice=invoice,
                        invoice_line=invoice_line,
                        branch=invoice.branch,
                        product=invoice_line.product,
                        variant=invoice_line.variant,
                        actor=actor,
                        quantity=quantity,
                        reason=reason,
                        condition=condition,
                        reference=reference,
                        note=note,
                        stock_movement=movement,
                        cancellation=cancellation,
                        retry_uuid=key,
                        request_fingerprint=expected,
                    )
                return record, False
            except IntegrityError as exc:
                existing = CustomerReturn.objects.select_for_update().filter(
                    retry_uuid=key
                ).first()
                if existing is not None:
                    return replay_or_conflict(existing, expected), True
                if attempt == 0:
                    continue
                raise ValidationError(
                    {"detail": "Return changed concurrently; please retry."}
                ) from exc

    raise AssertionError("Unreachable customer-return retry state.")
