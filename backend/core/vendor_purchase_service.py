"""Transactional services for vendor bills, receipts and settlements."""
import hashlib
import json
import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .models import (
    ENTRY_RECEIVED,
    VendorBill,
    VendorBillLine,
    VendorBillPayment,
    VendorBillReceipt,
)


class VendorPurchaseConflict(APIException):
    status_code = 409
    default_detail = "This retry identifier was already used for different details."
    default_code = "idempotency_conflict"


def _fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True, default=str).encode()
    ).hexdigest()


def _bill_fingerprint(validated, actor):
    return _fingerprint(
        {
            "branch_id": validated["branch"].pk,
            "supplier_id": validated["supplier"].pk,
            "supplier_invoice_ref": validated["supplier_invoice_ref"].strip(),
            "bill_date": validated["bill_date"].isoformat(),
            "note": validated.get("note", "").strip(),
            "actor_id": actor.pk,
            "lines": [
                {
                    "product_id": line["product"].pk,
                    "variant_id": line["variant"].pk if line["variant"] else None,
                    "quantity": line["quantity"],
                    "unit_cost": str(line["unit_cost"]),
                }
                for line in validated["lines"]
            ],
        }
    )


def _receipt_fingerprint(bill, actor):
    return _fingerprint(
        {
            "bill_id": bill.pk,
            "branch_id": bill.branch_id,
            "total_amount": str(bill.total_amount),
            "actor_id": actor.pk,
            "lines": [
                {
                    "line_id": line.pk,
                    "product_id": line.product_id,
                    "variant_id": line.variant_id,
                    "quantity": line.quantity,
                    "unit_cost": str(line.unit_cost),
                }
                for line in bill.lines.order_by("line_number")
            ],
        }
    )


def _payment_fingerprint(bill, validated, actor):
    return _fingerprint(
        {
            "bill_id": bill.pk,
            "branch_id": bill.branch_id,
            "actor_id": actor.pk,
            "amount": str(validated["amount"]),
            "method": validated["method"],
            "reference": validated.get("reference", "").strip(),
        }
    )


def _duplicate_invoice_error():
    return ValidationError(
        {
            "supplier_invoice_ref": (
                "A bill with this supplier invoice reference already exists "
                "for this supplier and branch."
            )
        }
    )


def create_vendor_bill(validated, actor):
    """Create a bill once per retry UUID without ever posting stock."""

    key = validated["retry_uuid"]
    expected = _bill_fingerprint(validated, actor)

    with transaction.atomic():
        existing = VendorBill.objects.select_for_update().filter(retry_uuid=key).first()
        if existing is not None:
            if (
                existing.request_fingerprint != expected
                or existing.created_by_id != actor.pk
            ):
                raise VendorPurchaseConflict()
            return existing, True

        duplicate = VendorBill.objects.filter(
            branch=validated["branch"],
            supplier=validated["supplier"],
            supplier_invoice_ref=validated["supplier_invoice_ref"].strip(),
        ).first()
        if duplicate is not None:
            raise _duplicate_invoice_error()

        try:
            with transaction.atomic():
                total = sum(
                    (
                        Decimal(line["quantity"]) * line["unit_cost"]
                        for line in validated["lines"]
                    ),
                    Decimal("0.00"),
                )
                bill = VendorBill.objects.create(
                    branch=validated["branch"],
                    supplier=validated["supplier"],
                    bill_number=key.replace("-", ""),
                    supplier_invoice_ref=validated["supplier_invoice_ref"].strip(),
                    bill_date=validated["bill_date"],
                    total_amount=total,
                    note=validated.get("note", "").strip(),
                    retry_uuid=key,
                    request_fingerprint=expected,
                    created_by=actor,
                )
                bill.bill_number = f"VB-{bill.bill_date.year}-{bill.pk:04d}"
                bill.save(update_fields=["bill_number"])
                for line_number, line in enumerate(validated["lines"], start=1):
                    VendorBillLine.objects.create(
                        bill=bill,
                        line_number=line_number,
                        product=line["product"],
                        variant=line.get("variant"),
                        quantity=line["quantity"],
                        unit_cost=line["unit_cost"],
                    )
                return bill, False
        except IntegrityError:
            existing = (
                VendorBill.objects.select_for_update().filter(retry_uuid=key).first()
            )
            if existing is not None:
                if existing.request_fingerprint != expected:
                    raise VendorPurchaseConflict()
                return existing, True
            duplicate = VendorBill.objects.filter(
                branch=validated["branch"],
                supplier=validated["supplier"],
                supplier_invoice_ref=validated["supplier_invoice_ref"].strip(),
            ).first()
            if duplicate is not None:
                raise _duplicate_invoice_error()
            raise ValidationError(
                {"detail": "Vendor bill changed concurrently; please retry."}
            )


def receive_vendor_bill(bill, validated, actor, request_context):
    """Receive the full bill through the existing stock entry path, exactly once."""

    from .serializers import StockEntrySerializer

    key = validated["retry_uuid"]

    with transaction.atomic():
        bill = VendorBill.objects.select_for_update().select_related(
            "branch", "supplier"
        ).get(pk=bill.pk)
        expected = _receipt_fingerprint(bill, actor)
        receipt_by_key = VendorBillReceipt.objects.select_for_update().filter(
            retry_uuid=key
        ).first()
        if receipt_by_key is not None:
            if (
                receipt_by_key.bill_id != bill.pk
                or receipt_by_key.request_fingerprint != expected
            ):
                raise VendorPurchaseConflict()
            return bill, receipt_by_key, True

        prior_receipt = VendorBillReceipt.objects.filter(bill=bill).first()
        if prior_receipt is not None:
            return bill, prior_receipt, True

        for line in bill.lines.select_related("product", "variant").order_by(
            "line_number"
        ):
            movement_key = uuid.uuid5(
                uuid.UUID(key), f"vendor-bill-receipt:{bill.pk}:{line.pk}"
            )
            reference = f"{bill.bill_number} / {bill.supplier_invoice_ref}"[:120]
            payload = {
                "branch": bill.branch.code,
                "product": line.product_id,
                "variant": line.variant_id,
                "entry_type": ENTRY_RECEIVED,
                "quantity": line.quantity,
                "reference": reference,
                "note": f"Vendor bill receipt for {bill.supplier.name}",
                "idempotency_key": str(movement_key),
            }
            serializer = StockEntrySerializer(data=payload, context=request_context)
            serializer.is_valid(raise_exception=True)
            movement, _ = serializer.save()
            line.stock_movement = movement
            line.save(update_fields=["stock_movement"])

        receipt = VendorBillReceipt.objects.create(
            bill=bill,
            retry_uuid=key,
            request_fingerprint=expected,
            received_by=actor,
        )
        bill.received_at = timezone.now()
        bill.save(update_fields=["received_at", "updated_at"])
        return bill, receipt, False


def pay_vendor_bill(bill, validated, actor):
    """Record one replay-safe full or partial settlement against a bill."""

    key = validated["retry_uuid"]

    with transaction.atomic():
        bill = VendorBill.objects.select_for_update().select_related("branch").get(
            pk=bill.pk
        )
        expected = _payment_fingerprint(bill, validated, actor)
        existing = VendorBillPayment.objects.select_for_update().filter(
            retry_uuid=key
        ).first()
        if existing is not None:
            if (
                existing.bill_id != bill.pk
                or existing.request_fingerprint != expected
            ):
                raise VendorPurchaseConflict()
            return bill, existing, True

        paid = VendorBillPayment.objects.filter(bill=bill).aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0.00")
        balance = bill.total_amount - paid
        if balance <= 0:
            raise ValidationError({"bill": "This vendor bill is already fully paid."})
        if validated["amount"] > balance:
            raise ValidationError(
                {
                    "amount": (
                        "Payment cannot exceed the outstanding balance of "
                        f"{balance}."
                    )
                }
            )

        payment = VendorBillPayment.objects.create(
            bill=bill,
            branch=bill.branch,
            amount=validated["amount"],
            method=validated["method"],
            reference=validated.get("reference", "").strip(),
            retry_uuid=key,
            request_fingerprint=expected,
            recorded_by=actor,
        )
        return bill, payment, False
