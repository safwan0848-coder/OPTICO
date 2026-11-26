"""Catalog write permissions for the shared product master."""
from rest_framework.permissions import BasePermission


class IsSuperAdmin(BasePermission):
    """Only head-office Super Admin accounts may change the shared catalog."""

    message = "Only Super Admin accounts can add or edit products."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.can_view_all_branches)
