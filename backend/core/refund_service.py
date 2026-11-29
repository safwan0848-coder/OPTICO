"""Transactional money refunds and invoice cancellations.

Refunds are separate ledger entries: original invoices and PosPayment rows are
never deleted or rewritten. Refunds use the original tender modes and are capped
per mode; each batch records the money actually returned by staff and snapshots
the original breakdown. Cancellation only reverses stock and marks the invoice;
refunds are posted later through a separate authorized request.
"""
import hashlib
import json
import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Sum
from rest_framework.exceptions import APIException, NotFound, ValidationError

from .models import (
    CANCELLATION_REASON_CHOICES,
    REFUND_METHOD_SPLIT,
    REFUND_REASON_CHOICES,
    RETURN_CONDITION_RESELLABLE,
    RETURN_REASON_OTHER,
    SPLIT_TENDER_POLICY_ORIGINAL_MODES,
    InvoiceCancellation,
    PosInvoice,
    PosPayment,
    PosRefund,
    PosRefundBatch,
)
from .return_service import create_customer_return, line_return_state

ZERO = Decimal("0.00")
_REFUND_NAMESPACE = uuid.UUID("9f2d4fa8-8b17-4d4c-9c0e-6ecb4f7a5f31")
_TENDER_METHODS = {
    PosPayment.METHOD_CASH,
    PosPayment.METHOD_CARD,
    PosPayment.METHOD_UPI,
    PosPayment.METHOD_GPAY,
}


class RefundConflict(APIException):
    status_code = 409
    default_detail = "This retry UUID was already used for a different refund."
    default_code = "idempotency_conflict"


class CancellationConflict(APIException):
    status_code = 409
    default_detail = "This invoice was already cancelled with a different request."
    default_code = "invoice_cancellation_conflict"


def _money(value):
    return str((value or ZERO).quantize(Decimal("0.01")))


def format_money(value):
    """Public two-decimal money formatter shared by API payloads."""
    return _money(value)


def _decimal(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"amount": "Enter a valid money amount."}) from exc


def payment_breakdown_snapshot(invoice):
    """Copy the original tenders without allocating or mutating them."""
    return [
        {
            "payment_id": payment.pk,
            "batch_id": payment.batch_id,
            "method": payment.method,
            "amount": _money(payment.amount),
            "reference": payment.reference,
            "collected_by": payment.collected_by_id,
            "collected_at": payment.collected_at.isoformat(),
        }
        for payment in invoice.payments.select_related("batch").order_by("id")
    ]


def refunded_amount(invoice):
    total = PosRefund.objects.filter(invoice=invoice).aggregate(total=Sum("amount"))["total"]
    return total or ZERO


def remaining_refundable(invoice):
    """Paid money that has not yet been refunded."""
    return max(ZERO, (invoice.paid or ZERO) - refunded_amount(invoice))


def remaining_refundable_by_method(invoice):
    """Original tender-mode amounts minus refunds already posted per mode."""
    original = defaultdict(lambda: ZERO)
    refunded = defaultdict(lambda: ZERO)
    for payment in invoice.payments.all():
        original[payment.method] += payment.amount or ZERO
    for refund in PosRefund.objects.filter(invoice=invoice):
        refunded[refund.method] += refund.amount or ZERO
    return {
        method: max(ZERO, amount - refunded[method])
        for method, amount in original.items()
    }


def remaining_refundable_by_payment(invoice):
    """Original payment rows minus refunds explicitly linked to each row."""
    original = {
        payment.pk: payment.amount or ZERO for payment in invoice.payments.all()
    }
    refunded = defaultdict(lambda: ZERO)
    rows = (
        PosRefund.objects.filter(invoice=invoice, payment__isnull=False)
        .values("payment_id")
        .annotate(total=Sum("amount"))
    )
    for row in rows:
        refunded[row["payment_id"]] = row["total"] or ZERO
    return {
        payment_id: max(ZERO, amount - refunded[payment_id])
        for payment_id, amount in original.items()
    }


def refund_pending_payload(invoice):
    """Cancelled-invoice money still awaiting a separately posted refund."""
    method_labels = dict(PosPayment.METHOD_CHOICES)
    pending_by_method = [
        {
            "method": method,
            "label": method_labels.get(method, method),
            "amount": _money(amount),
        }
        for method, amount in sorted(remaining_refundable_by_method(invoice).items())
        if amount > 0
    ]
    pending = sum(
        (Decimal(row["amount"]) for row in pending_by_method), ZERO
    )
    if invoice.status == PosInvoice.STATUS_CANCELLED and pending > 0:
        status = "refund_pending"
        label = "Refund pending"
    elif invoice.status == PosInvoice.STATUS_CANCELLED and (invoice.paid or ZERO) > 0:
        status = "refund_complete"
        label = "Refund complete"
    elif invoice.status == PosInvoice.STATUS_CANCELLED:
        status = "no_refund_due"
        label = "No refund due"
    else:
        status = "not_applicable"
        label = ""
    return {
        "refund_pending_amount": _money(pending),
        "refund_pending_by_method": pending_by_method,
        "refund_pending_status": status,
        "refund_pending_label": label,
    }


def _normalize_tenders(invoice, tenders, *, enforce_limits=True):
    """Validate explicit refund tenders against the original tender modes.

    ``enforce_limits=False`` is used on idempotent replays: the original batch
    already consumed its cap, so replay must compare the payload rather than
    re-spend the remaining amount.
    """
    if not isinstance(tenders, list) or not tenders:
        raise ValidationError({"tenders": "At least one refund tender is required."})
    method_limits = remaining_refundable_by_method(invoice) if enforce_limits else {}
    payment_limits = remaining_refundable_by_payment(invoice) if enforce_limits else {}
    method_labels = dict(PosPayment.METHOD_CHOICES)
    normalized = []
    for tender in tenders:
        if not isinstance(tender, dict):
            raise ValidationError({"tenders": "Each tender must be an object."})
        method = str(tender.get("method") or "").strip()
        if method not in _TENDER_METHODS:
            raise ValidationError(
                {"tenders": f"{method or 'Unknown'} is not a supported refund mode."}
            )
        if enforce_limits and method not in method_limits:
            raise ValidationError(
                {
                    "tenders": (
                        f"{method_labels.get(method, method)} was not one of the "
                        "original payment tender modes."
                    )
                }
            )
        amount = _decimal(tender.get("amount"))
        if amount <= 0:
            raise ValidationError({"tenders": "Refund amounts must be greater than zero."})
        reference = str(tender.get("reference") or "").strip()
        if method != PosPayment.METHOD_CASH and not reference:
            raise ValidationError(
                {"tenders": f"A reference is required for {method} refunds."}
            )

        raw_payment = tender.get("payment")
        payment_id = None
        if raw_payment not in (None, "", "null"):
            payment_id = getattr(raw_payment, "pk", raw_payment)
            try:
                payment_id = int(payment_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    {"tenders": "Select a payment from this invoice."}
                ) from exc
            payment = PosPayment.objects.filter(pk=payment_id, invoice=invoice).first()
            if payment is None:
                raise ValidationError({"tenders": "Select a payment from this invoice."})
            if payment.method != method:
                raise ValidationError(
                    {"tenders": "The selected payment does not match this refund mode."}
                )

        normalized.append(
            {
                "method": method,
                "amount": amount.quantize(Decimal("0.01")),
                "reference": reference,
                "payment": payment_id,
            }
        )

    requested_by_method = defaultdict(lambda: ZERO)
    requested_by_payment = defaultdict(lambda: ZERO)
    for tender in normalized:
        requested_by_method[tender["method"]] += tender["amount"]
        if tender["payment"] is not None:
            requested_by_payment[tender["payment"]] += tender["amount"]
    if enforce_limits:
        for method, amount in requested_by_method.items():
            available = method_limits.get(method, ZERO)
            if amount > available:
                raise ValidationError(
                    {
                        "tenders": (
                            f"Refund by {method_labels.get(method, method)} cannot "
                            f"exceed the remaining {_money(available)} for that "
                            "original tender."
                        )
                    }
                )
        for payment_id, amount in requested_by_payment.items():
            available = payment_limits.get(payment_id, ZERO)
            if amount > available:
                raise ValidationError(
                    {
                        "tenders": (
                            "Refund cannot exceed the remaining amount of the "
                            f"selected original payment ({_money(available)})."
                        )
                    }
                )
    return normalized


def _fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def refund_fingerprint(
    invoice, tenders, actor, reason, reference, note, cancellation=None
):
    normalized = {
        "invoice_id": invoice.pk,
        "branch_id": invoice.branch_id,
        "actor_id": actor.pk,
        "reason": reason,
        "reference": (reference or "").strip(),
        "note": (note or "").strip(),
        "split_tender_policy": SPLIT_TENDER_POLICY_ORIGINAL_MODES,
        "tenders": sorted(
            (
                {
                    "method": tender["method"],
                    "amount": str(tender["amount"]),
                    "reference": (tender.get("reference") or "").strip(),
                    "payment_id": tender.get("payment"),
                }
                for tender in tenders
            ),
            key=lambda row: (row["method"], row["amount"], row["reference"], str(row["payment_id"])),
        ),
    }
    cancellation_id = getattr(cancellation, "pk", cancellation)
    if cancellation_id is not None:
        normalized["cancellation_id"] = cancellation_id
    return _fingerprint(normalized)


def cancellation_fingerprint(invoice, actor, reason, reference, note):
    return _fingerprint(
        {
            "invoice_id": invoice.pk,
            "branch_id": invoice.branch_id,
            "actor_id": actor.pk,
            "reason": reason,
            "reference": (reference or "").strip(),
            "note": (note or "").strip(),
        }
    )


def _locked_invoice(invoice_id, branch):
    invoice = (
        PosInvoice.objects.select_for_update()
        .select_related("branch")
        .filter(pk=invoice_id, branch=branch)
        .first()
    )
    if invoice is None:
        raise NotFound("Invoice not found.")
    return invoice


def _replay_refund(batch, expected):
    if (
        batch.request_fingerprint != expected
        or batch.split_tender_policy != SPLIT_TENDER_POLICY_ORIGINAL_MODES
    ):
        raise RefundConflict()
    return batch


def _create_refund_batch_locked(
    invoice,
    tenders,
    actor,
    *,
    reason,
    reference,
    note,
    retry_uuid,
    fingerprint,
    cancellation=None,
):
    amount = sum((tender["amount"] for tender in tenders), ZERO)
    available = remaining_refundable(invoice)
    if amount <= 0:
        raise ValidationError({"tenders": "Refund amounts must be greater than zero."})
    if amount > available:
        raise ValidationError(
            {
                "tenders": (
                    f"Refund cannot exceed the remaining refundable amount of "
                    f"{_money(available)}."
                )
            }
        )

    method = tenders[0]["method"] if len(tenders) == 1 else REFUND_METHOD_SPLIT
    batch = PosRefundBatch.objects.create(
        invoice=invoice,
        branch=invoice.branch,
        actor=actor,
        cancellation=cancellation,
        method=method,
        amount=amount,
        reason=reason,
        reference=(reference or "").strip(),
        note=(note or "").strip(),
        original_payment_snapshot=payment_breakdown_snapshot(invoice),
        split_tender_policy=SPLIT_TENDER_POLICY_ORIGINAL_MODES,
        retry_uuid=retry_uuid,
        request_fingerprint=fingerprint,
    )
    payment_ids = {
        payment.pk: payment
        for payment in invoice.payments.filter(
            pk__in=[t["payment"] for t in tenders if t.get("payment")]
        )
    }
    for tender in tenders:
        PosRefund.objects.create(
            batch=batch,
            invoice=invoice,
            branch=invoice.branch,
            payment=payment_ids.get(tender.get("payment")),
            method=tender["method"],
            amount=tender["amount"],
            reference=tender["reference"],
            actor=actor,
        )
    return batch


def post_refund(invoice_id, branch, data, actor):
    """Post one auditable refund batch against an existing invoice."""
    key = data["retry_uuid"]
    reason = data.get("reason") or REFUND_REASON_CHOICES[0][0]
    if reason not in dict(REFUND_REASON_CHOICES):
        raise ValidationError({"reason": "Select a valid refund reason."})
    reference = str(data.get("reference") or "").strip()
    note = str(data.get("note") or "").strip()

    for attempt in range(2):
        try:
            with transaction.atomic():
                invoice = _locked_invoice(invoice_id, branch)
                cancellation = InvoiceCancellation.objects.filter(
                    invoice=invoice
                ).first()
                cancellation_id = cancellation.pk if cancellation else None
                existing = (
                    PosRefundBatch.objects.select_for_update()
                    .filter(retry_uuid=key)
                    .first()
                )
                if existing is not None:
                    tenders = _normalize_tenders(
                        invoice, data.get("tenders"), enforce_limits=False
                    )
                    expected = refund_fingerprint(
                        invoice,
                        tenders,
                        actor,
                        reason,
                        reference,
                        note,
                        cancellation=existing.cancellation_id,
                    )
                    return invoice, _replay_refund(existing, expected), True
                tenders = _normalize_tenders(invoice, data.get("tenders"))
                expected = refund_fingerprint(
                    invoice,
                    tenders,
                    actor,
                    reason,
                    reference,
                    note,
                    cancellation=cancellation_id,
                )
                batch = _create_refund_batch_locked(
                    invoice,
                    tenders,
                    actor,
                    reason=reason,
                    reference=reference,
                    note=note,
                    retry_uuid=key,
                    fingerprint=expected,
                    cancellation=cancellation,
                )
                return invoice, batch, False
        except IntegrityError as exc:
            existing = PosRefundBatch.objects.filter(retry_uuid=key).first()
            if existing is not None:
                return (
                    existing.invoice,
                    _replay_refund(
                        existing,
                        refund_fingerprint(
                            existing.invoice,
                            [
                                {
                                    "method": refund.method,
                                    "amount": refund.amount,
                                    "reference": refund.reference,
                                    "payment": refund.payment_id,
                                }
                                for refund in existing.refunds.all()
                            ],
                            actor,
                            existing.reason,
                            existing.reference,
                            existing.note,
                            cancellation=existing.cancellation_id,
                        ),
                    ),
                    True,
                )
            if attempt == 0:
                continue
            raise ValidationError(
                {"detail": "Refund changed concurrently; please retry."}
            ) from exc

    raise AssertionError("Unreachable refund retry state.")


def _restock_cancelled_lines(invoice, actor, cancellation):
    """Reuse customer-return logic for every still-unreturned sellable line."""
    summary = []
    lines = invoice.lines.select_related("product", "variant").order_by("line_number")
    for line in lines:
        state = line_return_state(line)
        row = {
            "line_id": line.pk,
            "line_number": line.line_number,
            "sold_quantity": state["sold_quantity"],
            "already_returned_quantity": state["returned_quantity"],
            "quantity_restocked": 0,
        }
        if not state["eligible"]:
            row["status"] = "skipped"
            row["reason"] = state["eligibility_reason"]
            summary.append(row)
            continue
        quantity = state["returnable_quantity"]
        if quantity <= 0:
            row["status"] = "skipped"
            row["reason"] = "All eligible units were already returned."
            summary.append(row)
            continue

        retry_uuid = uuid.uuid5(
            _REFUND_NAMESPACE, f"{cancellation.retry_uuid}:line:{line.pk}"
        )
        reference = cancellation.reference or f"Cancellation {cancellation.pk}"
        note = cancellation.note or (
            f"Cancellation restock for invoice {invoice.invoice_number}, line "
            f"{line.line_number}. Money refund is recorded separately."
        )
        record, replayed = create_customer_return(
            invoice,
            {
                "invoice_line": line,
                "quantity": quantity,
                "reason": RETURN_REASON_OTHER,
                "condition": RETURN_CONDITION_RESELLABLE,
                "reference": reference,
                "note": note,
                "retry_uuid": retry_uuid,
            },
            actor,
            cancellation=cancellation,
        )
        row.update(
            {
                "status": "restocked",
                "quantity_restocked": quantity,
                "customer_return_id": record.pk,
                "stock_movement_id": record.stock_movement_id,
                "replayed": replayed,
            }
        )
        summary.append(row)
    return summary


def cancel_invoice(invoice_id, branch, data, actor):
    """Cancel an invoice and reverse stock; money refunds are posted later."""
    key = data["retry_uuid"]
    reason = data.get("reason") or CANCELLATION_REASON_CHOICES[0][0]
    if reason not in dict(CANCELLATION_REASON_CHOICES):
        raise ValidationError({"reason": "Select a valid cancellation reason."})
    reference = str(data.get("reference") or "").strip()
    note = str(data.get("note") or "").strip()

    for attempt in range(2):
        try:
            with transaction.atomic():
                invoice = _locked_invoice(invoice_id, branch)
                expected = cancellation_fingerprint(
                    invoice, actor, reason, reference, note
                )
                existing = (
                    InvoiceCancellation.objects.select_for_update()
                    .filter(retry_uuid=key)
                    .first()
                )
                if existing is not None:
                    if existing.invoice_id != invoice.pk or (
                        existing.request_fingerprint != expected
                    ):
                        raise CancellationConflict()
                    return invoice, existing, True

                if invoice.status == PosInvoice.STATUS_CANCELLED:
                    raise CancellationConflict("This invoice is already cancelled.")

                outstanding = max(ZERO, (invoice.total or ZERO) - (invoice.paid or ZERO))
                cancellation = InvoiceCancellation.objects.create(
                    invoice=invoice,
                    branch=invoice.branch,
                    actor=actor,
                    reason=reason,
                    reference=reference,
                    note=note,
                    retry_uuid=key,
                    request_fingerprint=expected,
                    payment_snapshot=payment_breakdown_snapshot(invoice),
                    outstanding_at_cancellation=outstanding,
                )

                cancellation.stock_reversal_summary = _restock_cancelled_lines(
                    invoice, actor, cancellation
                )
                cancellation.save(update_fields=["stock_reversal_summary"])

                invoice.status = PosInvoice.STATUS_CANCELLED
                invoice.save(update_fields=["status"])
                return invoice, cancellation, False
        except IntegrityError as exc:
            existing = InvoiceCancellation.objects.filter(retry_uuid=key).first()
            if existing is not None:
                expected = cancellation_fingerprint(
                    existing.invoice, actor, existing.reason, existing.reference, existing.note
                )
                if existing.invoice_id != invoice_id or (
                    existing.request_fingerprint != expected
                ):
                    raise CancellationConflict() from exc
                return existing.invoice, existing, True
            if attempt == 0:
                continue
            raise ValidationError(
                {"detail": "Cancellation changed concurrently; please retry."}
            ) from exc

    raise AssertionError("Unreachable cancellation retry state.")


def serialize_refund_batch(batch):
    return {
        "id": batch.pk,
        "invoice": batch.invoice_id,
        "branch": batch.branch_id,
        "cancellation": batch.cancellation_id,
        "method": batch.method,
        "amount": _money(batch.amount),
        "reason": batch.reason,
        "reference": batch.reference,
        "note": batch.note,
        "original_payment_snapshot": batch.original_payment_snapshot,
        "split_tender_policy": batch.split_tender_policy,
        "actor": {
            "id": batch.actor_id,
            "email": batch.actor.email,
            "full_name": getattr(batch.actor, "full_name", ""),
        },
        "retry_uuid": str(batch.retry_uuid),
        "refunded_at": batch.refunded_at.isoformat(),
        "tenders": [
            {
                "id": refund.pk,
                "payment": refund.payment_id,
                "method": refund.method,
                "amount": _money(refund.amount),
                "reference": refund.reference,
                "refunded_at": refund.refunded_at.isoformat(),
            }
            for refund in batch.refunds.all()
        ],
    }


def serialize_cancellation(cancellation):
    return {
        "id": cancellation.pk,
        "invoice": cancellation.invoice_id,
        "branch": cancellation.branch_id,
        "actor": cancellation.actor_id,
        "reason": cancellation.reason,
        "reference": cancellation.reference,
        "note": cancellation.note,
        "retry_uuid": str(cancellation.retry_uuid),
        "cancelled_at": cancellation.cancelled_at.isoformat(),
        "payment_snapshot": cancellation.payment_snapshot,
        "outstanding_at_cancellation": _money(
            cancellation.outstanding_at_cancellation
        ),
        "stock_reversal_summary": cancellation.stock_reversal_summary,
        "refund_pending": refund_pending_payload(cancellation.invoice),
        "refund": (
            serialize_refund_batch(cancellation.refund_batch)
            if cancellation.refund_batch_id
            else None
        ),
        "refund_batches": [
            serialize_refund_batch(batch)
            for batch in PosRefundBatch.objects.filter(
                cancellation=cancellation
            ).prefetch_related("refunds")
        ],
    }


def reversal_policy_payload():
    return {
        "split_tender_refund_policy": {
            "status": SPLIT_TENDER_POLICY_ORIGINAL_MODES,
            "detail": (
                "Refunds use the original tender modes and are capped by the "
                "remaining amount for each mode. Each batch records the money "
                "actually returned by staff; cancellation does not post a refund."
            ),
        }
    }
