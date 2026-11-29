"""One configuration and calculation layer for POS quotes and finalization."""
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings


CENT = Decimal("0.01")
REQUIRED_RULES = (
    "gst_price_basis",
    "rounding_rule",
    "payment_methods",
    "payment_reference_required",
    "invoice_sequence_reset",
)
RULE_LABELS = {
    "gst_price_basis": "Confirm whether catalog prices include or exclude GST.",
    "rounding_rule": "Confirm the invoice rounding policy.",
    "payment_methods": "Configure the payment modes allowed for full settlement.",
    "payment_reference_required": "Configure which payment modes require a reference.",
    "invoice_sequence_reset": "Configure whether invoice sequences reset yearly or never.",
}


def pos_rules():
    """Return a defensive copy of the active client/QA POS rule settings."""
    configured = getattr(settings, "OPTICO_POS_RULES", {})
    return dict(configured) if isinstance(configured, dict) else {}


def missing_pos_rules(rules=None):
    rules = rules if rules is not None else pos_rules()
    missing = []
    for key in REQUIRED_RULES:
        value = rules.get(key)
        if (
            value is None
            or value == ""
            or (value == [] and key != "payment_reference_required")
        ):
            missing.append(
                {"code": key, "message": RULE_LABELS[key]}
            )
    if rules.get("gst_price_basis") not in {"inclusive", "exclusive", None}:
        missing.append(
            {"code": "gst_price_basis", "message": "Unsupported GST price basis."}
        )
    if rules.get("rounding_rule") not in {"line_half_up", None}:
        missing.append(
            {"code": "rounding_rule", "message": "Unsupported rounding rule."}
        )
    if rules.get("invoice_sequence_reset") not in {"yearly", "never", None}:
        missing.append(
            {
                "code": "invoice_sequence_reset",
                "message": "Unsupported invoice sequence reset policy.",
            }
        )
    if rules.get("payment_methods") and not set(rules["payment_methods"]).issubset(
        {"cash", "card", "gpay"}
    ):
        missing.append(
            {"code": "payment_methods", "message": "Unsupported payment mode is configured."}
        )
    if rules.get("finalization_enabled") is not True:
        missing.append(
            {
                "code": "finalization_disabled",
                "message": "Invoice finalization is disabled until client POS settings are approved.",
            }
        )
    return missing


def finalization_ready(rules=None):
    return not missing_pos_rules(rules)


def quantize_money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_line(unit_price, gst_rate, quantity, rules=None, discount_percent=None):
    """Calculate and snapshot a GST line according to the configured basis.

    A promotion discount is applied to the line's pre-tax catalog amount before
    the existing inclusive/exclusive GST and half-up rounding rules run.
    """
    rules = rules if rules is not None else pos_rules()
    basis = rules.get("gst_price_basis")
    rate = Decimal(gst_rate)
    gross_or_taxable = Decimal(unit_price) * int(quantity)
    percent = Decimal(discount_percent or "0")
    if percent < 0 or percent > 100:
        return None
    discount_amount = quantize_money(gross_or_taxable * percent / Decimal("100"))
    gross_or_taxable -= discount_amount
    multiplier = Decimal("1") + (rate / Decimal("100"))
    if basis == "inclusive":
        total = quantize_money(gross_or_taxable)
        taxable = quantize_money(gross_or_taxable / multiplier)
        tax = total - taxable
    elif basis == "exclusive":
        taxable = quantize_money(gross_or_taxable)
        tax = quantize_money(taxable * rate / Decimal("100"))
        total = taxable + tax
    else:
        return None
    return {
        "discount_amount": discount_amount,
        "taxable_value": taxable,
        "gst_amount": tax,
        "line_total": total,
    }


def calculate_totals(lines, rules=None):
    """Aggregate already rounded line snapshots with the configured rule."""
    rules = rules if rules is not None else pos_rules()
    if rules.get("rounding_rule") != "line_half_up":
        return None
    subtotal = sum(
        (line["taxable_value"] for line in lines), Decimal("0.00")
    )
    tax = sum((line["gst_amount"] for line in lines), Decimal("0.00"))
    total = sum((line["line_total"] for line in lines), Decimal("0.00"))
    return {
        "taxable_subtotal": quantize_money(subtotal),
        "gst_amount": quantize_money(tax),
        "round_off": Decimal("0.00"),
        "total": quantize_money(total),
    }
