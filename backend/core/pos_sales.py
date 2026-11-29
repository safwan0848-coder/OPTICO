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
    FULFILLMENT_EXTERNAL,
    FULFILLMENT_IN_STOCK,
    ORDER_AWAITING_SOURCING,
    Order,
    OrderLine,
    PendingSourcing,
    PosInvoice,
    PosInvoiceLine,
    PosPaymentBatch,
    PosPayment,
    Product,
    ProductVariant,
    Promotion,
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
from .promotion_service import promotion_eligibility_issue
from .refund_service import (
    format_money,
    payment_breakdown_snapshot,
    refund_pending_payload,
    refunded_amount,
    reversal_policy_payload,
    serialize_cancellation,
    serialize_refund_batch,
)
from .serializers import validate_pos_sale_item
from .return_service import line_return_state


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
        # Sortable string keys avoid comparing None with integer variant IDs in
        # mixed frame/lens carts.
        "lines": sorted(
            (
                line["product"].pk,
                f"v{line['variant'].pk}" if line.get("variant") else "-",
                f"p{line['promotion'].pk}" if line.get("promotion") else "-",
                line["quantity"],
                line.get("fulfillment", FULFILLMENT_IN_STOCK),
                line.get("prescription").pk if line.get("prescription") else 0,
                (line.get("lab_or_supplier") or "").strip(),
                line.get("expected_date").isoformat()
                if line.get("expected_date")
                else "",
            )
            for line in data["lines"]
        ),
    }
    return hashlib.sha256(
        json.dumps(normalized, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def invoice_payload(invoice, replayed=False):
    def serialized_line(line):
        return_state = line_return_state(line)
        return {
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
            "promotion": line.promotion_id,
            "promotion_name": line.promotion_name,
            "discount_percent": str(line.discount_percent),
            "discount_amount": str(line.discount_amount),
            "return_eligible": return_state["eligible"],
            "returned_quantity": return_state["returned_quantity"],
            "returnable_quantity": return_state["returnable_quantity"],
            "return_eligibility_reason": return_state["eligibility_reason"],
        }

    lines = [serialized_line(line) for line in invoice.lines.all()]
    total_refunded = refunded_amount(invoice)
    pending = refund_pending_payload(invoice)
    is_cancelled = invoice.status == PosInvoice.STATUS_CANCELLED
    refund_batches = invoice.refund_batches.select_related(
        "cancellation"
    ).prefetch_related("refunds").order_by("-refunded_at")
    cancellation = (
        serialize_cancellation(invoice.cancellation)
        if hasattr(invoice, "cancellation")
        else None
    )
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
        "discount": str(invoice.discount_amount),
        "total": str(invoice.total),
        "paid": str(invoice.paid),
        "balance": "0.00" if is_cancelled else str(invoice.total - invoice.paid),
        "payments": payments,
        "payment": payments[0] if payments else None,
        "refunded_amount": format_money(total_refunded),
        "remaining_refundable_amount": pending["refund_pending_amount"],
        **pending,
        "is_cancelled": is_cancelled,
        "cancellation": cancellation,
        "refunds": [serialize_refund_batch(batch) for batch in refund_batches],
        "original_payment_breakdown": payment_breakdown_snapshot(invoice),
        **reversal_policy_payload(),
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
                    promotion = None
                    if line.get("promotion"):
                        promotion = Promotion.objects.select_for_update().get(
                            pk=line["promotion"].pk
                        )
                        issue = promotion_eligibility_issue(
                            promotion, product, variant, locked_branch
                        )
                        if issue:
                            raise ValidationError(
                                {
                                    "lines": [
                                        f"Promotion '{promotion.name}' is not eligible: {issue}"
                                    ]
                                }
                            )
                    fulfillment = line.get("fulfillment", FULFILLMENT_IN_STOCK)
                    prescription = line.get("prescription")
                    lab_or_supplier = (line.get("lab_or_supplier") or "").strip()
                    expected_date = line.get("expected_date")
                    spec_key = (
                        product.pk,
                        f"v{variant.pk}" if variant else "-",
                        f"p{promotion.pk}" if promotion else "-",
                        fulfillment,
                        prescription.pk if prescription else 0,
                        lab_or_supplier,
                        expected_date.isoformat() if expected_date else "",
                    )
                    if spec_key not in line_specs:
                        line_specs[spec_key] = {
                            "product": product,
                            "variant": variant,
                            "promotion": promotion,
                            "quantity": 0,
                            "fulfillment": fulfillment,
                            "prescription": prescription,
                            "prescription_snapshot": line.get(
                                "prescription_snapshot", {}
                            ),
                            "lab_or_supplier": lab_or_supplier,
                            "expected_date": expected_date,
                            "spec_key": spec_key,
                        }
                    line_specs[spec_key]["quantity"] += line["quantity"]

                # Lock balance rows in stable order and recheck the retry key after
                # locks, so concurrent requests with the same UUID replay safely.
                # Externally sourced lines never consume branch stock here.
                stock_rows = {}
                for spec_key in sorted(line_specs):
                    spec = line_specs[spec_key]
                    if spec["fulfillment"] != FULFILLMENT_IN_STOCK:
                        continue
                    row = (
                        BranchStock.objects.select_for_update()
                        .filter(
                            branch_id=locked_branch.pk,
                            product_id=spec["product"].pk,
                            variant_id=spec["variant"].pk if spec["variant"] else None,
                        )
                        .order_by("pk")
                        .first()
                    )
                    stock_rows[spec_key] = row
                    available = row.quantity_available if row else 0
                    if available < spec["quantity"]:
                        raise StockUnavailable(
                            {
                                "detail": (
                                    f"Only {available} available at {locked_branch.code}; "
                                    f"{spec['quantity']} requested."
                                ),
                                "product": spec["product"].pk,
                                "variant": spec["variant"].pk if spec["variant"] else None,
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
                    promotion = spec["promotion"]
                    totals = calculate_line(
                        price,
                        rate,
                        spec["quantity"],
                        rules,
                        discount_percent=(
                            promotion.discount_percent if promotion else Decimal("0")
                        ),
                    )
                    if totals is None:
                        raise ValidationError({"configuration": "GST and rounding rules are required."})
                    snapshots.append(
                        {
                            **spec,
                            "unit_price": Decimal(price).quantize(Decimal("0.01")),
                            "gst_rate": Decimal(rate),
                            "price_source": "variant" if variant and variant.sell_price is not None else "product",
                            "promotion_id": promotion.pk if promotion else None,
                            "promotion_name": promotion.name if promotion else "",
                            "discount_percent": (
                                promotion.discount_percent if promotion else Decimal("0.00")
                            ),
                            **totals,
                        }
                    )
                aggregate = calculate_totals(snapshots, rules)
                discount_total = sum(
                    (snapshot["discount_amount"] for snapshot in snapshots),
                    Decimal("0.00"),
                ).quantize(Decimal("0.01"))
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
                    discount_amount=discount_total,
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
                external_specs = [
                    snapshot
                    for snapshot in snapshots
                    if snapshot["fulfillment"] == FULFILLMENT_EXTERNAL
                ]
                order = None
                if external_specs:
                    expected_dates = [
                        snapshot["expected_date"]
                        for snapshot in external_specs
                        if snapshot["expected_date"]
                    ]
                    order = Order.objects.create(
                        branch=locked_branch,
                        invoice=invoice,
                        customer=data["customer"],
                        sales_executive=data["sales_executive"],
                        created_by=actor,
                        status=ORDER_AWAITING_SOURCING,
                        expected_date=min(expected_dates) if expected_dates else None,
                        retry_uuid=uuid.uuid5(key, f"order:{invoice.pk}"),
                        request_fingerprint=request_fingerprint,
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
                        promotion_id=snapshot["promotion_id"],
                        promotion_name=snapshot["promotion_name"],
                        discount_percent=snapshot["discount_percent"],
                        discount_amount=snapshot["discount_amount"],
                    )
                    stock_deducted = False
                    if snapshot["fulfillment"] == FULFILLMENT_IN_STOCK:
                        stock = stock_rows[snapshot["spec_key"]]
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
                        stock_deducted = True
                    if order is not None:
                        order_line = OrderLine.objects.create(
                            order=order,
                            invoice_line=line,
                            line_number=line.line_number,
                            product=snapshot["product"],
                            variant=snapshot["variant"],
                            quantity=snapshot["quantity"],
                            fulfillment=snapshot["fulfillment"],
                            prescription=snapshot["prescription"],
                            prescription_snapshot=snapshot["prescription_snapshot"],
                            lab_or_supplier=snapshot["lab_or_supplier"],
                            requested_date=timezone.localdate(),
                            expected_date=snapshot["expected_date"],
                            stock_deducted=stock_deducted,
                            sourced_stock_posted=False,
                        )
                        if snapshot["fulfillment"] == FULFILLMENT_EXTERNAL:
                            sourcing_fingerprint = hashlib.sha256(
                                f"{request_fingerprint}:{order_line.pk}:{key}".encode()
                            ).hexdigest()
                            PendingSourcing.objects.create(
                                branch=locked_branch,
                                order=order,
                                order_line=order_line,
                                lab_or_supplier=(
                                    snapshot["lab_or_supplier"] or "Unassigned"
                                ),
                                requested_date=timezone.localdate(),
                                expected_date=snapshot["expected_date"],
                                status=ORDER_AWAITING_SOURCING,
                                created_by=actor,
                                retry_uuid=uuid.uuid5(
                                    key, f"sourcing:{order_line.pk}"
                                ),
                                request_fingerprint=sourcing_fingerprint,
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
        if invoice.status == PosInvoice.STATUS_CANCELLED:
            raise ValidationError(
                {"invoice": "A cancelled invoice cannot collect further payments."}
            )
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
