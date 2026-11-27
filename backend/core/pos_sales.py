"""Transactional POS sale finalization and immutable invoice snapshots."""
import hashlib
import json
import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .branch_access import resolve_stock_branch_for_write
from .models import (
    Branch,
    BranchInvoiceSequence,
    BranchStock,
    ENTRY_SALE,
    PosInvoice,
    PosInvoiceLine,
    PosPaymentBatch,
    PosPayment,
    Product,
    ProductVariant,
    StockMovement,
    User,
)
from .pos_rules import (
    calculate_line,
    calculate_totals,
    finalization_ready,
    missing_pos_rules,
    pos_rules,
)
from .serializers import validate_pos_sale_item


class PosRetryConflict(APIException):
    status_code = 409
    default_detail = "This retry UUID was already used for different sale details."
    default_code = "idempotency_conflict"


class StockUnavailable(APIException):
    status_code = 409
    default_detail = "Stock changed before the sale could be finalized."
    default_code = "insufficient_stock"


def fingerprint(data, actor):
    normalized = {
        "branch": data["branch"].pk,
        "customer": data["customer"].pk,
        "sales_executive": data["sales_executive"].pk,
        "payments": [
            {
                "method": payment["method"],
                "amount": str(payment["amount"]),
                "reference": payment.get("reference", ""),
            }
            for payment in data["payments"]
        ],
        "operator": actor.pk,
        "lines": sorted(
            (
                line["product"].pk,
                line["variant"].pk if line.get("variant") else None,
                line["quantity"],
            )
            for line in data["lines"]
        ),
    }
    return hashlib.sha256(
        json.dumps(normalized, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def invoice_payload(invoice, replayed=False):
    lines = [
        {
            "id": line.pk,
            "product": line.product_id,
            "variant": line.variant_id,
            "name": line.product_name,
            "variant_name": line.variant_name,
            "sku": line.sku,
            "barcode": line.barcode,
            "quantity": line.quantity,
            "unit_price": str(line.unit_price),
            "gst_rate": str(line.gst_rate),
            "taxable_value": str(line.taxable_value),
            "gst_amount": str(line.gst_amount),
            "line_total": str(line.line_total),
            "price_source": line.price_source,
        }
        for line in invoice.lines.all()
    ]
    payments = [
        {
            "id": payment.pk,
            "batch": payment.batch_id,
            "method": payment.method,
            "amount": str(payment.amount),
            "reference": payment.reference,
            "collected_by": payment.collected_by_id,
            "branch": payment.branch_id,
            "collected_at": payment.collected_at.isoformat(),
        }
        for payment in invoice.payments.select_related("batch").all()
    ]
    return {
        "id": invoice.pk,
        "invoice_number": invoice.invoice_number,
        "status": invoice.status,
        "branch": {"id": invoice.branch_id, "code": invoice.branch.code, "name": invoice.branch.name},
        "customer": (
            {"id": invoice.customer_id, "name": invoice.customer.name, "phone": invoice.customer.phone}
            if invoice.customer_id
            else None
        ),
        "sales_executive": {
            "id": invoice.sales_executive_id,
            "name": invoice.sales_executive.full_name,
            "email": invoice.sales_executive.email,
        },
        "operator": {
            "id": invoice.operator_id,
            "name": invoice.operator.full_name,
            "email": invoice.operator.email,
        },
        "created_at": invoice.created_at.isoformat(),
        "lines": lines,
        "taxable_subtotal": str(invoice.taxable_subtotal),
        "gst_amount": str(invoice.gst_amount),
        "round_off": str(invoice.round_off),
        "total": str(invoice.total),
        "paid": str(invoice.paid),
        "balance": str(invoice.total - invoice.paid),
        "payments": payments,
        "payment": payments[0] if payments else None,
        "rules_snapshot": invoice.rules_snapshot,
        "replayed": replayed,
    }


def _invoice_number(branch, rules):
    now = timezone.localtime()
    period = now.year if rules["invoice_sequence_reset"] == "yearly" else 0
    sequence, _ = BranchInvoiceSequence.objects.select_for_update().get_or_create(
        branch=branch, year=period, defaults={"last_sequence": 0}
    )
    sequence.last_sequence += 1
    sequence.save(update_fields=["last_sequence"])
    pattern = rules.get(
        "invoice_number_pattern", "{prefix}-{year}-{sequence:06d}"
    )
    if rules["invoice_sequence_reset"] == "yearly" and "{year" not in pattern:
        raise ValidationError(
            {
                "invoice_number_pattern": (
                    "Yearly-reset invoice numbers must include the year."
                )
            }
        )
    try:
        return pattern.format(
            branch=branch.invoice_prefix,
            prefix=branch.invoice_prefix,
            year=now.year,
            sequence=sequence.last_sequence,
        )
    except (KeyError, ValueError, IndexError) as exc:
        raise ValidationError(
            {"invoice_number_pattern": "The configured invoice pattern is invalid."}
        ) from exc


def _validate_payment_rules(payments, rules):
    allowed = set(rules["payment_methods"])
    required_references = set(rules["payment_reference_required"])
    for payment in payments:
        if payment["method"] not in allowed:
            raise ValidationError(
                {"payments": f"{payment['method']} is not an enabled payment mode."}
            )
        if payment["amount"] is not None and payment["amount"] <= 0:
            raise ValidationError({"payments": "Payment amounts must be greater than zero."})
        if payment["method"] in required_references and not payment.get("reference", "").strip():
            raise ValidationError(
                {"payments": f"A reference is required for {payment['method']}."}
            )


def _save_payment_batch(invoice, payments, actor, retry_uuid, request_fingerprint, kind):
    batch = PosPaymentBatch.objects.create(
        invoice=invoice,
        retry_uuid=retry_uuid,
        request_fingerprint=request_fingerprint,
        kind=kind,
    )
    for tender in payments:
        PosPayment.objects.create(
            batch=batch,
            invoice=invoice,
            branch=invoice.branch,
            method=tender["method"],
            amount=tender["amount"],
            reference=tender.get("reference", "").strip(),
            collected_by=actor,
        )
    return batch


def finalize_sale(data, actor):
    """Commit invoice, split payment, stock deductions and movements atomically."""
    key = data["retry_uuid"]
    request_fingerprint = fingerprint(data, actor)
    rules = pos_rules()
    existing = PosInvoice.objects.filter(retry_uuid=key).first()
    if existing:
        if existing.request_fingerprint != request_fingerprint:
            raise PosRetryConflict()
        return existing, True
    if not finalization_ready(rules):
        raise ValidationError(
            {"configuration": "POS finalization is not enabled or configured.", "unresolved_rules": missing_pos_rules(rules)}
        )
    _validate_payment_rules(data["payments"], rules)

    branch = data["branch"]
    for attempt in range(2):
        try:
            with transaction.atomic():
                locked_branch = Branch.objects.select_for_update().get(pk=branch.pk)
                existing = PosInvoice.objects.select_for_update().filter(
                    retry_uuid=key
                ).first()
                if existing:
                    if existing.request_fingerprint != request_fingerprint:
                        raise PosRetryConflict()
                    return existing, True

                line_specs = {}
                for line in data["lines"]:
                    product = Product.objects.select_for_update().get(
                        pk=line["product"].pk
                    )
                    variant = (
                        ProductVariant.objects.select_for_update().get(
                            pk=line["variant"].pk
                        )
                        if line.get("variant")
                        else None
                    )
                    issues = validate_pos_sale_item(product, variant)
                    if issues:
                        raise ValidationError({"lines": issues})
                    pair = (product.pk, variant.pk if variant else None)
                    if pair not in line_specs:
                        line_specs[pair] = {
                            "product": product,
                            "variant": variant,
                            "quantity": 0,
                        }
                    line_specs[pair]["quantity"] += line["quantity"]

                # Lock balance rows in stable order and recheck the retry key after
                # locks, so concurrent requests with the same UUID replay safely.
                stock_rows = {}
                for pair in sorted(line_specs):
                    spec = line_specs[pair]
                    row = (
                        BranchStock.objects.select_for_update()
                        .filter(
                            branch_id=locked_branch.pk,
                            product_id=pair[0],
                            variant_id=pair[1],
                        )
                        .order_by("pk")
                        .first()
                    )
                    stock_rows[pair] = row
                    available = row.quantity_on_hand if row else 0
                    if available < spec["quantity"]:
                        raise StockUnavailable(
                            {
                                "detail": (
                                    f"Only {available} available at {locked_branch.code}; "
                                    f"{spec['quantity']} requested."
                                ),
                                "product": pair[0],
                                "variant": pair[1],
                            }
                        )

                existing = PosInvoice.objects.select_for_update().filter(
                    retry_uuid=key
                ).first()
                if existing:
                    if existing.request_fingerprint != request_fingerprint:
                        raise PosRetryConflict()
                    return existing, True

                snapshots = []
                for spec in line_specs.values():
                    product, variant = spec["product"], spec["variant"]
                    price = (
                        variant.sell_price
                        if variant and variant.sell_price is not None
                        else product.sell_price
                    )
                    rate = (
                        variant.gst_rate
                        if variant and variant.gst_rate is not None
                        else product.gst_rate
                    )
                    totals = calculate_line(price, rate, spec["quantity"], rules)
                    if totals is None:
                        raise ValidationError({"configuration": "GST and rounding rules are required."})
                    snapshots.append(
                        {
                            **spec,
                            "unit_price": Decimal(price).quantize(Decimal("0.01")),
                            "gst_rate": Decimal(rate),
                            "price_source": "variant" if variant and variant.sell_price is not None else "product",
                            **totals,
                        }
                    )
                aggregate = calculate_totals(snapshots, rules)
                if aggregate is None or aggregate["total"] <= 0:
                    raise ValidationError({"configuration": "The POS quote cannot be finalized."})
                sale_payments = [dict(tender) for tender in data["payments"]]
                if any(tender["amount"] is None for tender in sale_payments):
                    if len(sale_payments) != 1:
                        raise ValidationError(
                            {"payments": "Legacy tender requests must contain one tender."}
                        )
                    sale_payments[0]["amount"] = aggregate["total"]
                _validate_payment_rules(sale_payments, rules)
                initial_paid = sum(
                    (tender["amount"] for tender in sale_payments),
                    Decimal("0.00"),
                )
                if initial_paid > aggregate["total"]:
                    raise ValidationError(
                        {"payments": "Payment collection cannot exceed the invoice total."}
                    )

                invoice_number = _invoice_number(locked_branch, rules)
                sale_fingerprint = request_fingerprint
                invoice = PosInvoice.objects.create(
                    invoice_number=invoice_number,
                    retry_uuid=key,
                    request_fingerprint=request_fingerprint,
                    branch=locked_branch,
                    customer=data["customer"],
                    sales_executive=data["sales_executive"],
                    operator=actor,
                    status=(
                        PosInvoice.STATUS_PAID
                        if initial_paid == aggregate["total"]
                        else PosInvoice.STATUS_PARTIALLY_PAID
                    ),
                    taxable_subtotal=aggregate["taxable_subtotal"],
                    gst_amount=aggregate["gst_amount"],
                    round_off=aggregate["round_off"],
                    total=aggregate["total"],
                    paid=initial_paid,
                    rules_snapshot={
                        "gst_price_basis": rules["gst_price_basis"],
                        "rounding_rule": rules["rounding_rule"],
                        "invoice_number_pattern": rules.get(
                            "invoice_number_pattern",
                            "{prefix}-{year}-{sequence:06d}",
                        ),
                        "invoice_sequence_reset": rules["invoice_sequence_reset"],
                        "branch_invoice_prefix": locked_branch.invoice_prefix,
                        "payment_methods": list(rules["payment_methods"]),
                        "payment_reference_required": list(rules["payment_reference_required"]),
                    },
                )
                for position, snapshot in enumerate(snapshots, start=1):
                    line = PosInvoiceLine.objects.create(
                        invoice=invoice,
                        product=snapshot["product"],
                        variant=snapshot["variant"],
                        line_number=position,
                        product_name=snapshot["product"].name,
                        variant_name=snapshot["variant"].name if snapshot["variant"] else "",
                        sku=snapshot["variant"].sku if snapshot["variant"] else snapshot["product"].sku,
                        barcode=snapshot["variant"].barcode if snapshot["variant"] else snapshot["product"].barcode or "",
                        quantity=snapshot["quantity"],
                        unit_price=snapshot["unit_price"],
                        gst_rate=snapshot["gst_rate"],
                        taxable_value=snapshot["taxable_value"],
                        gst_amount=snapshot["gst_amount"],
                        line_total=snapshot["line_total"],
                        price_source=snapshot["price_source"],
                    )
                    pair = (snapshot["product"].pk, snapshot["variant"].pk if snapshot["variant"] else None)
                    stock = stock_rows[pair]
                    stock.quantity_on_hand -= snapshot["quantity"]
                    stock.save(update_fields=["quantity_on_hand", "updated_at"])
                    StockMovement.objects.create(
                        branch=locked_branch,
                        product=snapshot["product"],
                        variant=snapshot["variant"],
                        entry_type=ENTRY_SALE,
                        quantity_added=0,
                        quantity_removed=snapshot["quantity"],
                        balance_after=stock.quantity_on_hand,
                        reference=invoice_number,
                        note=f"Finalized POS sale {invoice_number}, line {line.line_number}.",
                        actor=actor,
                        idempotency_key=f"pos:{key}:{line.line_number}",
                    )
                _save_payment_batch(
                    invoice,
                    sale_payments,
                    actor,
                    key,
                    sale_fingerprint,
                    PosPaymentBatch.KIND_SALE,
                )
                return invoice, False
        except IntegrityError as exc:
            existing = PosInvoice.objects.filter(retry_uuid=key).first()
            if existing:
                if existing.request_fingerprint != request_fingerprint:
                    raise PosRetryConflict() from exc
                return existing, True
            if attempt:
                raise
    raise AssertionError("Unreachable sale finalization retry state.")


def _payment_fingerprint(invoice, payments, actor, kind):
    value = {
        "invoice": invoice.pk,
        "branch": invoice.branch_id,
        "actor": actor.pk,
        "kind": kind,
        "payments": [
            {
                "method": payment["method"],
                "amount": str(payment["amount"]),
                "reference": payment.get("reference", "").strip(),
            }
            for payment in payments
        ],
    }
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def collect_invoice_balance(invoice_id, branch, data, actor):
    """Collect one or more tenders against an existing invoice, without stock IO."""
    rules = pos_rules()
    if not finalization_ready(rules):
        raise ValidationError(
            {
                "configuration": "POS payment collection is not configured.",
                "unresolved_rules": missing_pos_rules(rules),
            }
        )
    payments = data["payments"]
    _validate_payment_rules(payments, rules)
    key = data["retry_uuid"]
    with transaction.atomic():
        invoice = (
            PosInvoice.objects.select_for_update()
            .select_related("branch")
            .filter(pk=invoice_id, branch=branch)
            .first()
        )
        if invoice is None:
            from rest_framework.exceptions import NotFound

            raise NotFound("Invoice not found.")
        expected = _payment_fingerprint(
            invoice, payments, actor, PosPaymentBatch.KIND_BALANCE
        )
        batch = PosPaymentBatch.objects.filter(retry_uuid=key).first()
        if batch:
            if (
                batch.invoice_id != invoice.pk
                or batch.request_fingerprint != expected
                or batch.kind != PosPaymentBatch.KIND_BALANCE
            ):
                raise PosRetryConflict()
            return invoice, True
        amount = sum((payment["amount"] for payment in payments), Decimal("0.00"))
        balance = invoice.total - invoice.paid
        if balance <= 0:
            raise ValidationError({"invoice": "This invoice is already fully paid."})
        if amount > balance:
            raise ValidationError(
                {"payments": f"Collection cannot exceed the outstanding balance of {balance}."}
            )
        _save_payment_batch(
            invoice,
            payments,
            actor,
            key,
            expected,
            PosPaymentBatch.KIND_BALANCE,
        )
        invoice.paid += amount
        invoice.status = (
            PosInvoice.STATUS_PAID
            if invoice.paid == invoice.total
            else PosInvoice.STATUS_PARTIALLY_PAID
        )
        invoice.save(update_fields=["paid", "status"])
        return invoice, False
