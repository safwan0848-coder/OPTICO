"""Read-only dashboard aggregates for the shop-local reporting period.

Billing uses finalized invoice creation dates, collections use payment tender
dates, and the outstanding balance is deliberately computed from all ledger
rows so it remains a current snapshot independent of the selected period.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from rest_framework.exceptions import ValidationError

from .branch_access import resolve_branch_filter
from .models import (
    ORDER_DELIVERED,
    ORDER_STATUS_CHOICES,
    Branch,
    BranchStock,
    DailyExpense,
    InvoiceCancellation,
    Order,
    PosInvoice,
    PosPayment,
    PosRefund,
)

PRESET_TODAY = "today"
PRESET_MONTH = "month"
PRESET_CUSTOM = "custom"
ALLOWED_PRESETS = {PRESET_TODAY, PRESET_MONTH, PRESET_CUSTOM}
ZERO = Decimal("0.00")


def _money(value):
    return str((value or ZERO).quantize(Decimal("0.01")))


def _shop_zone():
    return ZoneInfo(settings.TIME_ZONE)


def _local_midnight(day):
    return datetime.combine(day, time.min, tzinfo=_shop_zone())


def resolve_period(params):
    """Return the inclusive local date range selected by dashboard filters."""
    preset = (params.get("preset") or PRESET_TODAY).strip().lower()
    if preset not in ALLOWED_PRESETS:
        raise ValidationError(
            {"preset": "Use 'today', 'month', or 'custom'."}
        )

    today = datetime.now(_shop_zone()).date()
    if preset == PRESET_TODAY:
        return {
            "preset": preset,
            "start_date": today,
            "end_date": today,
            "start_at": _local_midnight(today),
            "end_at": _local_midnight(today + timedelta(days=1)),
        }
    if preset == PRESET_MONTH:
        start = today.replace(day=1)
        return {
            "preset": preset,
            "start_date": start,
            "end_date": today,
            "start_at": _local_midnight(start),
            "end_at": _local_midnight(today + timedelta(days=1)),
        }

    raw_start = (params.get("start") or "").strip()
    raw_end = (params.get("end") or "").strip()
    if not raw_start or not raw_end:
        raise ValidationError(
            {
                "detail": "Custom date filters require both 'start' and 'end' dates."
            }
        )
    try:
        start = date.fromisoformat(raw_start)
        end = date.fromisoformat(raw_end)
    except ValueError as exc:
        raise ValidationError(
            {"detail": "Dates must use YYYY-MM-DD format."}
        ) from exc
    if end < start:
        raise ValidationError({"end": "End date cannot be before start date."})
    return {
        "preset": preset,
        "start_date": start,
        "end_date": end,
        "start_at": _local_midnight(start),
        "end_at": _local_midnight(end + timedelta(days=1)),
    }


def _scope_label(scope, branch_id):
    if scope == "all":
        return {"scope": "all", "branch": None}
    branch = Branch.objects.filter(pk=branch_id).first()
    return {
        "scope": "single",
        "branch": {
            "id": branch.pk,
            "code": branch.code,
            "name": branch.name,
        },
    }


def _refund_subquery():
    return (
        PosRefund.objects.filter(invoice_id=OuterRef("pk"))
        .order_by()
        .values("invoice_id")
        .annotate(total=Sum("amount"))
        .values("total")[:1]
    )


def _financial_snapshot(invoices, payments, refunds):
    """Current all-dates balance, excluding cancelled and fully reversed sales."""
    active_invoices = invoices.exclude(status=PosInvoice.STATUS_CANCELLED)
    cancelled_invoices = invoices.filter(status=PosInvoice.STATUS_CANCELLED)
    active_payments = payments.exclude(invoice__status=PosInvoice.STATUS_CANCELLED)
    active_refunds = refunds.exclude(invoice__status=PosInvoice.STATUS_CANCELLED)

    billed = active_invoices.aggregate(total=Sum("total"))["total"] or ZERO
    settled = active_payments.aggregate(total=Sum("amount"))["total"] or ZERO
    refunded = active_refunds.aggregate(total=Sum("amount"))["total"] or ZERO
    net_settled = settled - refunded
    outstanding = max(ZERO, billed - net_settled)

    net_paid = Coalesce(
        Subquery(_refund_subquery(), output_field=DecimalField(max_digits=14, decimal_places=2)),
        Value(ZERO),
    )
    outstanding_count = active_invoices.annotate(
        effective_paid=F("paid") - net_paid
    ).filter(total__gt=F("effective_paid")).count()

    cancelled_billed = (
        cancelled_invoices.aggregate(total=Sum("total"))["total"] or ZERO
    )
    cancelled_recorded = InvoiceCancellation.objects.filter(
        invoice__in=cancelled_invoices
    ).aggregate(
        count=Count("id"),
        outstanding=Sum("outstanding_at_cancellation"),
    )
    refund_pending_values = cancelled_invoices.annotate(
        refund_total=Coalesce(
            Subquery(
                _refund_subquery(),
                output_field=DecimalField(max_digits=14, decimal_places=2),
            ),
            Value(ZERO),
        )
    ).values_list("paid", "refund_total")
    refund_pending = sum(
        (
            max(ZERO, (paid or ZERO) - refunded)
            for paid, refunded in refund_pending_values
        ),
        ZERO,
    )

    return {
        "billed_amount": _money(billed),
        "settled_amount": _money(settled),
        "refunded_amount": _money(refunded),
        "net_settled_amount": _money(net_settled),
        "outstanding_amount": _money(outstanding),
        "invoice_count": active_invoices.count(),
        "outstanding_invoice_count": outstanding_count,
        "cancelled_invoice_count": cancelled_invoices.count(),
        "cancelled_billed_amount": _money(cancelled_billed),
        "cancelled_outstanding_at_reversal": _money(
            cancelled_recorded["outstanding"]
        ),
        "refund_pending_amount": _money(refund_pending),
    }


def _period_totals(invoices, payments, refunds, cancellations):
    invoice_summary = invoices.aggregate(
        count=Count("id"), amount=Sum("total")
    )
    payment_summary = payments.aggregate(amount=Sum("amount"))
    refund_summary = refunds.aggregate(
        count=Count("id"), amount=Sum("amount")
    )
    collected = payment_summary["amount"] or ZERO
    refunded = refund_summary["amount"] or ZERO
    gross_billed = invoice_summary["amount"] or ZERO
    cancellation_reversal = (
        cancellations.aggregate(total=Sum("invoice__total"))["total"] or ZERO
    )
    tender_rows = (
        payments.values("method")
        .annotate(amount=Sum("amount"))
        .order_by("method")
    )
    method_labels = dict(PosPayment.METHOD_CHOICES)
    refund_rows = (
        refunds.values("method")
        .annotate(amount=Sum("amount"))
        .order_by("method")
    )
    return {
        "invoice_count": invoice_summary["count"] or 0,
        "billed_amount": _money(gross_billed),
        "gross_billed_amount": _money(gross_billed),
        "cancellation_reversal_amount": _money(cancellation_reversal),
        "net_billed_amount": _money(gross_billed - cancellation_reversal),
        "collection_count": payments.count(),
        "gross_collected_amount": _money(collected),
        "refunded_amount": _money(refunded),
        "net_collected_amount": _money(collected - refunded),
        "by_method": [
            {
                "method": row["method"],
                "label": method_labels.get(row["method"], row["method"]),
                "amount": _money(row["amount"]),
            }
            for row in tender_rows
        ],
        "labels": {
            "gross_billed_amount": "Gross billed (invoice date)",
            "cancellation_reversal_amount": (
                "Cancellation reversals (cancellation date)"
            ),
            "net_billed_amount": "Net billed",
            "gross_collected_amount": "Gross collected (payment date)",
            "refunded_amount": "Recorded refunds (refund date)",
            "net_collected_amount": "Net collected",
        },
        "reversals": {
            "refund_count": refund_summary["count"] or 0,
            "cancellation_count": cancellations.count(),
            "cancellation_reversal_amount": _money(cancellation_reversal),
            "cancelled_billed_amount": _money(cancellation_reversal),
            "refunds_by_method": [
                {
                    "method": row["method"],
                    "label": method_labels.get(row["method"], row["method"]),
                    "amount": _money(row["amount"]),
                }
                for row in refund_rows
            ],
            "date_basis": {
                "gross_billed": "PosInvoice.created_at",
                "cancellation_reversal": "InvoiceCancellation.cancelled_at",
                "refunds": "PosRefund.refunded_at",
                "collections": "PosPayment.collected_at",
            },
        },
    }


def _low_stock_rows(stock_rows):
    return (
        stock_rows.filter(
            reorder_level__gt=0,
            quantity_on_hand__lte=F("reorder_level") + F("quantity_reserved"),
        )
        .filter(Q(variant__isnull=True) | Q(variant__is_active=True))
        .select_related("branch", "product", "variant")
    )


def _low_stock(stock_rows):
    rows = _low_stock_rows(stock_rows).order_by(
        "branch__code",
        "quantity_on_hand",
        "product__sku",
        "variant__sku",
    )[:12]
    return [
        {
            "id": row.pk,
            "branch_code": row.branch.code,
            "branch_name": row.branch.name,
            "product_name": row.product.name,
            "product_sku": row.product.sku,
            "variant_name": row.variant.name if row.variant_id else "",
            "variant_sku": row.variant.sku if row.variant_id else "",
            "quantity_on_hand": row.quantity_on_hand,
            "quantity_reserved": row.quantity_reserved,
            "quantity_available": row.quantity_available,
            "reorder_level": row.reorder_level,
        }
        for row in rows
    ]


def _pending_orders(orders):
    pending = orders.exclude(status=ORDER_DELIVERED).exclude(
        invoice__status=PosInvoice.STATUS_CANCELLED
    )
    status_labels = dict(ORDER_STATUS_CHOICES)
    rows = pending.select_related(
        "branch", "invoice", "customer"
    ).order_by(
        F("expected_date").asc(nulls_last=True), "requested_at", "-id"
    )[:8]
    return {
        "count": pending.count(),
        "items": [
            {
                "id": order.pk,
                "invoice_number": order.invoice.invoice_number,
                "customer_name": order.customer.name,
                "branch_code": order.branch.code,
                "branch_name": order.branch.name,
                "status": order.status,
                "status_label": status_labels.get(order.status, order.status),
                "expected_date": (
                    order.expected_date.isoformat()
                    if order.expected_date
                    else None
                ),
                "balance_due": _money(order.invoice.total - order.invoice.paid),
            }
            for order in rows
        ],
    }


def _expense_totals(expenses):
    """Summarize branch expenses by their own date, never as sales collections."""
    rows = list(
        expenses.values("category").annotate(amount=Sum("amount")).order_by("category")
    )
    return {
        "amount": _money(sum((row["amount"] or ZERO for row in rows), ZERO)),
        "count": expenses.count(),
        "by_category": [
            {
                "category": row["category"],
                "amount": _money(row["amount"] or ZERO),
            }
            for row in rows
        ],
        "basis": "expense_date",
        "note": (
            "Operating expenses are recorded by managers and reported separately "
            "from billed sales and payment collections."
        ),
    }


def build_dashboard_summary(user, params):
    """Build the complete read-only dashboard payload for one branch scope."""
    period = resolve_period(params)
    scope, branch_id = resolve_branch_filter(user, params.get("branch"))

    def scoped(queryset, field="branch_id"):
        return queryset.filter(**{field: branch_id}) if branch_id else queryset

    invoices = scoped(PosInvoice.objects.all())
    payments = scoped(PosPayment.objects.all())
    refunds = scoped(PosRefund.objects.all())
    cancellations = scoped(InvoiceCancellation.objects.all())
    expenses = scoped(DailyExpense.objects.all())
    stock_rows = scoped(BranchStock.objects.all())
    orders = scoped(Order.objects.all())

    period_invoices = invoices.filter(
        created_at__gte=period["start_at"], created_at__lt=period["end_at"]
    )
    period_payments = payments.filter(
        collected_at__gte=period["start_at"],
        collected_at__lt=period["end_at"],
    )
    period_refunds = refunds.filter(
        refunded_at__gte=period["start_at"],
        refunded_at__lt=period["end_at"],
    )
    period_cancellations = cancellations.filter(
        cancelled_at__gte=period["start_at"],
        cancelled_at__lt=period["end_at"],
    )
    period_expenses = expenses.filter(
        expense_date__gte=period["start_date"],
        expense_date__lte=period["end_date"],
    )

    now_local = datetime.now(_shop_zone())
    return {
        "period": {
            "preset": period["preset"],
            "start_date": period["start_date"].isoformat(),
            "end_date": period["end_date"].isoformat(),
            "timezone": settings.TIME_ZONE,
        },
        "scope": _scope_label(scope, branch_id),
        "totals": {
            **_period_totals(
                period_invoices, period_payments, period_refunds, period_cancellations
            ),
            "operating_expenses": _expense_totals(period_expenses),
            "outstanding_snapshot": {
                **_financial_snapshot(invoices, payments, refunds),
                "as_of": now_local.isoformat(),
                "note": (
                    "Current balance across all dates after posted refunds; it "
                    "is a live snapshot and does not change with the date "
                    "filter. Cancelled invoices are reported as reversals and "
                    "excluded from active billed and outstanding totals. Refund "
                    "pending on cancelled invoices is shown separately and is "
                    "not a customer receivable."
                ),
            },
        },
        "low_stock": {
            "count": _low_stock_rows(stock_rows).count(),
            "items": _low_stock(stock_rows),
        },
        "pending_orders": _pending_orders(orders),
        "capabilities": {
            "can_select_branch": user.can_view_all_branches,
        },
    }
