"""Transactional services for supplier returns and credit confirmations.

Stock reversal and supplier credit are intentionally separate actions. Both
services lock the vendor bill, so payments, returns and credits for one bill are
serialized and cannot overdraw stock or create a negative payable.
"""
import hashlib
import json
import uuid
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import APIException, ValidationError

from .models import (
    ENTRY_SUPPLIER_RETURN,
    VENDOR_PAYMENT_SUPPLIER_CREDIT,
    BranchStock,
    StockMovement,
    SupplierReturnBatch,
    SupplierReturnCredit,
    SupplierReturnLine,
    VendorBill,
    VendorBillLine,
    VendorBillPayment,
)


class SupplierReturnConflict(APIException):
    status_code = 409
    default_detail = "This retry identifier was already used for different details."
    default_code = "idempotency_conflict"


def _fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True, default=str).encode()
    ).hexdigest()


def _return_fingerprint(bill, validated, actor):
    return _fingerprint(
        {
            "bill_id": bill.pk,
            "branch_id": bill.branch_id,
            "actor_id": actor.pk,
            "reason": validated["reason"],
            "reference": validated.get("reference", "").strip(),
            "note": validated.get("note", "").strip(),
            "lines": [
                {
                    "bill_line_id": line["bill_line"].pk,
                    "quantity": line["quantity"],
                }
                for line in validated["lines"]
            ],
        }
    )


def _credit_fingerprint(batch, validated, actor, credit_amount):
    return _fingerprint(
        {
            "return_batch_id": batch.pk,
            "bill_id": batch.bill_id,
            "branch_id": batch.branch_id,
            "actor_id": actor.pk,
            "credit_amount": str(credit_amount),
            "reference": validated.get("reference", "").strip(),
        }
    )


def _locked_bill(bill_id):
    return (
        VendorBill.objects.select_for_update()
        .select_related("branch", "supplier")
        .get(pk=bill_id)
    )


def _locked_stock_row(branch, product, variant):
    return BranchStock.objects.select_for_update(of=("self",)).filter(
        branch=branch, product=product, variant=variant
    ).first()


def _post_return_movement(batch, bill_line, quantity, actor, key, note):
    """Remove exact branch stock and post one audited supplier-return movement."""

    stock = _locked_stock_row(batch.branch, bill_line.product, bill_line.variant)
    available = (
        max(0, stock.quantity_on_hand - stock.quantity_reserved) if stock else 0
    )
    if stock is None or quantity > available:
        raise ValidationError(
            {
                "lines": (
                    f"Only {available} unit(s) of {bill_line.item_label} are available; "
                    "reserved stock cannot be reduced."
                )
            }
        )

    before = stock.quantity_on_hand
    after = before - quantity
    stock.quantity_on_hand = after
    stock.save(update_fields=["quantity_on_hand", "updated_at"])
    return StockMovement.objects.create(
        branch=batch.branch,
        product=bill_line.product,
        variant=bill_line.variant,
        entry_type=ENTRY_SUPPLIER_RETURN,
        quantity_added=0,
        quantity_removed=quantity,
        balance_before=before,
        balance_after=after,
        adjustment_reason=batch.reason,
        reference=batch.return_number,
        note=note
        or f"Supplier return against bill line {bill_line.line_number}.",
        actor=actor,
        idempotency_key=f"supplier-return:{key}",
    )


def create_supplier_return(bill, validated, actor):
    """Post one replay-safe supplier return batch with one movement per line."""

    key = validated["retry_uuid"]
    with transaction.atomic():
        bill = _locked_bill(bill.pk)
        expected = _return_fingerprint(bill, validated, actor)
        existing = SupplierReturnBatch.objects.select_for_update().filter(
            retry_uuid=key
        ).first()
        if existing is not None:
            if (
                existing.bill_id != bill.pk
                or existing.branch_id != bill.branch_id
                or existing.actor_id != actor.pk
                or existing.request_fingerprint != expected
            ):
                raise SupplierReturnConflict()
            return bill, existing, True

        if not bill.received_at:
            raise ValidationError(
                {"bill": "Only received vendor bills can be returned to the supplier."}
            )

        checked = []
        for item in validated["lines"]:
            bill_line = (
                VendorBillLine.objects.select_for_update(of=("self",))
                .select_related("product", "variant")
                .filter(pk=item["bill_line"].pk, bill=bill)
                .first()
            )
            if bill_line is None:
                raise ValidationError(
                    {"lines": "Every returned line must belong to this vendor bill."}
                )
            if not bill_line.stock_movement_id:
                raise ValidationError(
                    {
                        "lines": (
                            f"Bill line {bill_line.line_number} has not been received."
                        )
                    }
                )
            already = (
                SupplierReturnLine.objects.filter(bill_line=bill_line).aggregate(
                    total=Sum("quantity")
                )["total"]
                or 0
            )
            remaining = bill_line.quantity - already
            if item["quantity"] > remaining:
                raise ValidationError(
                    {
                        "lines": (
                            f"Bill line {bill_line.line_number} only has "
                            f"{remaining} unit(s) remaining to return."
                        )
                    }
                )
            checked.append((bill_line, item["quantity"]))

        batch = SupplierReturnBatch.objects.create(
            bill=bill,
            branch=bill.branch,
            return_number="pending",
            reason=validated["reason"],
            reference=validated.get("reference", "").strip(),
            note=validated.get("note", "").strip(),
            retry_uuid=key,
            request_fingerprint=expected,
            actor=actor,
        )
        batch.return_number = f"SR-{bill.bill_date.year}-{batch.pk:04d}"
        batch.save(update_fields=["return_number"])

        ordered = sorted(
            checked,
            key=lambda pair: (
                pair[0].product_id,
                pair[0].variant_id or 0,
                pair[0].pk,
            ),
        )
        for bill_line, quantity in ordered:
            movement_key = uuid.uuid5(
                uuid.UUID(key),
                f"supplier-return:{bill.pk}:{bill_line.pk}",
            )
            movement = _post_return_movement(
                batch,
                bill_line,
                quantity,
                actor,
                movement_key,
                validated.get("note", "").strip(),
            )
            SupplierReturnLine.objects.create(
                batch=batch,
                bill_line=bill_line,
                product=bill_line.product,
                variant=bill_line.variant,
                quantity=quantity,
                stock_movement=movement,
            )
        return bill, batch, False


def confirm_supplier_return_credit(bill, return_batch, validated, actor):
    """Apply a return's credit to the bill, capped by the current payable."""

    key = validated["retry_uuid"]
    with transaction.atomic():
        bill = _locked_bill(bill.pk)
        batch = (
            SupplierReturnBatch.objects.select_for_update()
            .select_related("bill", "branch")
            .get(pk=return_batch.pk)
        )
        if batch.bill_id != bill.pk or batch.branch_id != bill.branch_id:
            raise ValidationError(
                {"return_batch": "This return does not belong to this vendor bill."}
            )

        credit_amount = Decimal(batch.credit_amount).quantize(Decimal("0.01"))
        if credit_amount <= 0:
            raise ValidationError(
                {"return_batch": "This return has no credit to confirm."}
            )
        reference = (
            validated.get("reference", "").strip() or batch.reference
        )
        expected = _credit_fingerprint(
            batch, {"reference": reference}, actor, credit_amount
        )

        existing = SupplierReturnCredit.objects.select_for_update().filter(
            retry_uuid=key
        ).first()
        if existing is not None:
            if (
                existing.return_batch_id != batch.pk
                or existing.actor_id != actor.pk
                or existing.request_fingerprint != expected
            ):
                raise SupplierReturnConflict()
            return bill, batch, existing, True

        prior = SupplierReturnCredit.objects.filter(return_batch=batch).first()
        if prior is not None:
            if prior.request_fingerprint != expected:
                raise SupplierReturnConflict()
            return bill, batch, prior, True

        paid = VendorBillPayment.objects.filter(bill=bill).aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0.00")
        outstanding = max(Decimal("0.00"), bill.total_amount - paid)
        applied = min(credit_amount, outstanding)
        unapplied = credit_amount - applied

        payment = None
        if applied > 0:
            payment_key = uuid.uuid5(uuid.UUID(key), "supplier-credit-payment")
            payment = VendorBillPayment.objects.create(
                bill=bill,
                branch=bill.branch,
                amount=applied,
                method=VENDOR_PAYMENT_SUPPLIER_CREDIT,
                reference=reference[:120],
                retry_uuid=payment_key,
                request_fingerprint=expected,
                recorded_by=actor,
            )

        credit = SupplierReturnCredit.objects.create(
            return_batch=batch,
            bill=bill,
            branch=bill.branch,
            credit_amount=credit_amount,
            applied_amount=applied,
            unapplied_amount=unapplied,
            payment=payment,
            reference=reference[:120],
            retry_uuid=key,
            request_fingerprint=expected,
            actor=actor,
        )
        return bill, batch, credit, False
