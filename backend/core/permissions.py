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
