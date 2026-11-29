"""Read-only dashboard aggregates for the shop-local reporting period.

Billing uses finalized invoice creation dates, collections use payment tender
dates, and the outstanding balance is deliberately computed from all ledger
rows so it remains a current snapshot independent of the selected period.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, F, Q, Sum
from rest_framework.exceptions import ValidationError

from .branch_access import resolve_branch_filter
from .models import (
    ORDER_DELIVERED,
    ORDER_STATUS_CHOICES,
    Branch,
    BranchStock,
    Order,
    PosInvoice,
    PosPayment,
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


def _financial_snapshot(invoices, payments):
    billed = invoices.aggregate(total=Sum("total"))["total"] or ZERO
    settled = payments.aggregate(total=Sum("amount"))["total"] or ZERO
    outstanding = max(ZERO, billed - settled)
    return {
        "billed_amount": _money(billed),
        "settled_amount": _money(settled),
        "outstanding_amount": _money(outstanding),
        "invoice_count": invoices.count(),
        "outstanding_invoice_count": invoices.filter(
            total__gt=F("paid")
        ).count(),
    }


def _period_totals(invoices, payments):
    invoice_summary = invoices.aggregate(
        count=Count("id"), amount=Sum("total")
    )
    payment_summary = payments.aggregate(amount=Sum("amount"))
    refunded = ZERO  # Financial refunds are not part of the current POS ledger.
    collected = payment_summary["amount"] or ZERO
    tender_rows = (
        payments.values("method")
        .annotate(amount=Sum("amount"))
        .order_by("method")
    )
    method_labels = dict(PosPayment.METHOD_CHOICES)
    return {
        "invoice_count": invoice_summary["count"] or 0,
        "billed_amount": _money(invoice_summary["amount"]),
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
    pending = orders.exclude(status=ORDER_DELIVERED)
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


def build_dashboard_summary(user, params):
    """Build the complete read-only dashboard payload for one branch scope."""
    period = resolve_period(params)
    scope, branch_id = resolve_branch_filter(user, params.get("branch"))

    def scoped(queryset, field="branch_id"):
        return queryset.filter(**{field: branch_id}) if branch_id else queryset

    invoices = scoped(PosInvoice.objects.all())
    payments = scoped(PosPayment.objects.all())
    stock_rows = scoped(BranchStock.objects.all())
    orders = scoped(Order.objects.all())

    period_invoices = invoices.filter(
        created_at__gte=period["start_at"], created_at__lt=period["end_at"]
    )
    period_payments = payments.filter(
        collected_at__gte=period["start_at"],
        collected_at__lt=period["end_at"],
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
            **_period_totals(period_invoices, period_payments),
            "outstanding_snapshot": {
                **_financial_snapshot(invoices, payments),
                "as_of": now_local.isoformat(),
                "note": (
                    "Current balance across all dates; it is a live snapshot "
                    "and does not change with the date filter."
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
