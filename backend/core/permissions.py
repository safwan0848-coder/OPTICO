"""Catalog, customer and branch-stock write permissions."""
from rest_framework.permissions import BasePermission

from .models import ROLE_MANAGER, ROLE_STAFF


class IsSuperAdmin(BasePermission):
    """Only head-office Super Admin accounts may change the shared catalog."""

    message = "Only Super Admin accounts can add or edit products."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.can_view_all_branches)


class CanPostStockEntry(BasePermission):
    """Shop Managers post at their branch; Super Admin posts at a chosen branch."""

    message = "Only Shop Managers and Super Admin accounts can post stock entries."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.can_view_all_branches:
            return True
        return user.role == ROLE_MANAGER and bool(user.branch_id)


class CanManageInvoiceReversals(BasePermission):
    """Managers and Super Admin may post refunds or invoice cancellations."""

    message = (
        "Only Shop Managers and Super Admin accounts can reverse an invoice."
    )

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.can_view_all_branches:
            return True
        return user.role == ROLE_MANAGER and bool(user.branch_id)


class CanManageTransfers(BasePermission):
    """Action-aware transfer permissions from MVP v4.

    Staff at the owning branch may dispatch and confirm receipt. Shop Managers
    may request, approve, dispatch, receive and cancel transfers involving their
    branch. Head Office may perform every action across branches. The service
    layer separately checks that the acting branch is the source for dispatch
    and the destination for receipt.
    """

    message = "You are not authorized to perform this transfer action."

    _ALLOWED_ROLES = {
        "request": (ROLE_STAFF, ROLE_MANAGER),
        "approve": (ROLE_MANAGER,),
        "dispatch": (ROLE_STAFF, ROLE_MANAGER),
        "receive": (ROLE_STAFF, ROLE_MANAGER),
        "cancel": (ROLE_STAFF, ROLE_MANAGER),
    }

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.can_view_all_branches:
            return True
        action = getattr(view, "transfer_action", "request")
        roles = self._ALLOWED_ROLES.get(action, ())
        return user.role in roles and bool(user.branch_id)


class CanViewFinancialReports(BasePermission):
    """Assigned billing/management users and head office may read money totals.

    This reuses the existing role and branch-assignment rules: a branch user
    must have an active assignment, while head office uses the existing
    ``can_view_all_branches`` capability to select or consolidate branches.
    """

    message = "You are not authorized to view financial totals."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.can_view_all_branches:
            return True
        return user.role in (ROLE_STAFF, ROLE_MANAGER) and bool(user.branch_id)


class CanManageCustomers(BasePermission):
    """Assigned branch staff/managers register and edit shared customers.

    MVP v4 gives Billing Staff/Sales Executives customer search and
    registration. Shop Managers manage local operations, and Super Admin works
    across branches. Customer lookup itself remains available to all
    authenticated users because it is an explicit shared-master exception.
    """

    message = (
        "Only assigned branch staff, Shop Managers and Super Admin accounts "
        "can register or edit customers."
    )

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.can_view_all_branches:
            return True
        return user.role in (ROLE_STAFF, ROLE_MANAGER) and bool(user.branch_id)


def has_explicit_prescription_permission(user, codename):
    """Check an assigned permission, ignoring Django superuser shortcuts.

    Superuser status implies every Django permission through ``has_perm()``.
    Optical access must be explicitly assigned to the user or one of their
    groups, so that implicit role or superuser access cannot grant it.
    """
    if not user or not user.is_authenticated:
        return False
    if user.user_permissions.filter(
        content_type__app_label="core", codename=codename
    ).exists():
        return True
    return user.groups.filter(
        permissions__content_type__app_label="core",
        permissions__codename=codename,
    ).exists()


class CanReadPrescriptions(BasePermission):
    """Explicitly granted permission to read optical history.

    This is intentionally independent of customer-read and customer-write
    access. Optical history is clinical data and is never inferred from a
    role, Super Admin status, or the ability to manage customers.
    """

    message = "You are not authorized to read prescriptions."

    def has_permission(self, request, view):
        return has_explicit_prescription_permission(
            request.user, "view_prescription"
        )


class CanRecordPrescriptions(BasePermission):
    """Explicitly granted permission to record an optical prescription."""

    message = "You are not authorized to record prescriptions."

    def has_permission(self, request, view):
        return has_explicit_prescription_permission(
            request.user, "add_prescription"
        )
