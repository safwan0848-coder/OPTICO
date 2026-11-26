"""Server-side branch scoping helpers.

The active branch always comes from the authenticated user's assignment.
Staff-supplied branch overrides are rejected instead of silently honoured.
"""
from rest_framework.exceptions import NotFound, PermissionDenied

from .models import Branch, BranchStock


def resolve_branch_filter(user, raw_branch):
    """Return (scope, branch_id) where scope is 'all' or 'single'."""
    can_view_all = user.is_authenticated and user.can_view_all_branches

    if raw_branch is None or raw_branch == "":
        if can_view_all:
            return "all", None
        if not user.branch_id:
            raise PermissionDenied("Your account has no branch assignment.")
        return "single", user.branch_id

    if str(raw_branch).strip().lower() == "all":
        if not can_view_all:
            raise PermissionDenied("Only head office can view all branches.")
        return "all", None

    branch = None
    raw = str(raw_branch).strip()
    if raw.isdigit():
        branch = Branch.objects.filter(pk=int(raw)).first()
    if branch is None:
        branch = Branch.objects.filter(code__iexact=raw).first()
    if branch is None:
        raise NotFound("Branch not found.")

    if not can_view_all and branch.pk != user.branch_id:
        raise PermissionDenied("You may only access your assigned branch.")

    return "single", branch.pk


def stock_queryset_for(user, raw_branch=None):
    scope, branch_id = resolve_branch_filter(user, raw_branch)
    queryset = BranchStock.objects.select_related("branch", "product")
    if scope == "single":
        queryset = queryset.filter(branch_id=branch_id)
    return queryset
