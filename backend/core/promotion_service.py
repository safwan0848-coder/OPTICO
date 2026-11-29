"""Promotion eligibility and branch-expense write helpers."""
import hashlib
import json

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from .branch_access import _find_branch
from .models import Branch, Promotion


def resolve_promotion_scope_for_write(user, raw_branch):
    """Resolve a manager-owned branch or an explicit head-office scope.

    Branch managers may only write their own active branch. Head office may
    choose an active branch or omit/select ``all`` to create a chain-wide
    promotion, but may not accidentally create an implicitly branch-owned one.
    """
    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")
    raw = "" if raw_branch is None else str(raw_branch).strip()

    if user.can_view_all_branches:
        if not raw or raw.lower() == "all":
            return None
        branch = _find_branch(raw)
        if branch is None:
            raise NotFound("Branch not found.")
        if not branch.is_active:
            raise PermissionDenied("The selected branch is not active.")
        return branch

    if raw.lower() == "all":
        raise PermissionDenied("Only head office can create chain-wide promotions.")
    branch = _find_branch(raw) if raw else Branch.objects.filter(pk=user.branch_id).first()
    if branch is None or branch.pk != user.branch_id:
        raise PermissionDenied("You may only access your assigned branch.")
    if not branch.is_active:
        raise PermissionDenied("Your branch is not active.")
    return branch


def eligible_promotions(branch, as_of=None):
    """Return active, in-date promotions visible to one selling branch."""
    day = as_of or timezone.localdate()
    queryset = Promotion.objects.filter(
        is_active=True, start_date__lte=day, end_date__gte=day
    )
    if branch is not None:
        queryset = queryset.filter(Q(branch__isnull=True) | Q(branch_id=branch.pk))
    return queryset.select_related("branch").prefetch_related(
        "items__product", "items__variant"
    )


def serialize_eligible_promotion(promotion):
    return {
        "id": promotion.pk,
        "name": promotion.name,
        "discount_percent": str(promotion.discount_percent),
        "start_date": promotion.start_date.isoformat(),
        "end_date": promotion.end_date.isoformat(),
        "scope": "all" if promotion.branch_id is None else "branch",
        "branch": (
            {
                "id": promotion.branch_id,
                "code": promotion.branch.code,
                "name": promotion.branch.name,
            }
            if promotion.branch_id
            else None
        ),
        "items": [
            {
                "product": item.product_id,
                "variant": item.variant_id,
                "name": item.product.name,
                "variant_name": item.variant.name if item.variant_id else None,
                "sku": item.variant.sku if item.variant_id else item.product.sku,
            }
            for item in promotion.items.all()
        ],
    }


def promotion_eligibility_issue(promotion, product, variant, branch, as_of=None):
    """Return a human-readable reason why a line cannot use a promotion."""
    if promotion is None:
        return None
    day = as_of or timezone.localdate()
    if not promotion.is_active:
        return "This promotion is no longer active."
    if day < promotion.start_date or day > promotion.end_date:
        return "This promotion is not valid today."
    if promotion.branch_id is not None and promotion.branch_id != branch.pk:
        return "This promotion is not available at this branch."
    item_match = promotion.items.filter(product_id=product.pk)
    if variant is not None:
        item_match = item_match.filter(Q(variant__isnull=True) | Q(variant_id=variant.pk))
    else:
        item_match = item_match.filter(variant__isnull=True)
    if not item_match.exists():
        return "This promotion does not apply to the selected item."
    return None


def _fingerprint(payload):
    return hashlib.sha256(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def promotion_fingerprint(data, actor):
    """Fingerprint the business fields of a promotion write request."""
    return _fingerprint(
        {
            "name": (data.get("name") or "").strip(),
            "branch_scope": (
                data["branch"].pk if data.get("branch") else None
            ),
            "start_date": data["start_date"].isoformat(),
            "end_date": data["end_date"].isoformat(),
            "discount_percent": str(data["discount_percent"]),
            "is_active": bool(data.get("is_active", True)),
            "items": sorted(
                [
                    (
                        item["product"].pk,
                        item["variant"].pk if item.get("variant") else 0,
                    )
                    for item in data.get("items", [])
                ]
            ),
            "actor": actor.pk,
        }
    )


def expense_fingerprint(data, actor):
    """Fingerprint the business fields of a daily expense write request."""
    return _fingerprint(
        {
            "branch": data["branch"].pk,
            "expense_date": data["expense_date"].isoformat(),
            "category": data["category"],
            "amount": str(data["amount"]),
            "payment_method": data["payment_method"],
            "reference": (data.get("reference") or "").strip(),
            "note": (data.get("note") or "").strip(),
            "actor": actor.pk,
        }
    )
