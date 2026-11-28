"""Server-side branch scoping helpers.

The active branch always comes from the authenticated user's assignment.
Staff-supplied branch overrides are rejected instead of silently honoured.
"""
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from .models import Branch, BranchStock


def _find_branch(raw_branch):
    raw = str(raw_branch).strip()
    if raw.isdigit():
        branch = Branch.objects.filter(pk=int(raw)).first()
        if branch is not None:
            return branch
    return Branch.objects.filter(code__iexact=raw).first()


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


def resolve_stock_branch_for_write(user, raw_branch):
    """Resolve one active branch for a branch-owned stock write or lookup.

    Branch users may only use their assigned branch. Super Admin must choose
    an active branch explicitly because head office has no implicit branch.
    """
    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    raw = "" if raw_branch is None else str(raw_branch).strip()
    if not user.can_view_all_branches:
        if raw.lower() == "all":
            raise PermissionDenied("You may only access your assigned branch.")
        branch = _find_branch(raw) if raw else None
        if branch is not None and branch.pk != user.branch_id:
            raise PermissionDenied("You may only access your assigned branch.")
        branch = branch or Branch.objects.filter(pk=user.branch_id).first()
        if branch is None:
            raise PermissionDenied("Your account has no branch assignment.")
        if not branch.is_active:
            raise PermissionDenied("Your branch is not active.")
        return branch

    if not raw or raw.lower() == "all":
        raise ValidationError({"branch": "Select a branch for this stock action."})
    branch = _find_branch(raw)
    if branch is None:
        raise NotFound("Branch not found.")
    if not branch.is_active:
        raise PermissionDenied("The selected branch is not active.")
    return branch


def resolve_invoice_branch_for_write(user, invoice, raw_branch=None):
    """Use the invoice's original selling branch for an invoice-linked write.

    Branch users may only act on invoices owned by their assigned, active
    branch. Super Admin may act on any invoice but, when a branch is supplied,
    it must name the invoice's original selling branch. A submitted branch can
    never move the return to another branch.
    """
    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    raw = "" if raw_branch is None else str(raw_branch).strip()
    branch = invoice.branch

    if not user.can_view_all_branches:
        if raw.lower() == "all":
            raise PermissionDenied("You may only access your assigned branch.")
        submitted = _find_branch(raw) if raw else None
        if submitted is not None and submitted.pk != user.branch_id:
            raise PermissionDenied("You may only access your assigned branch.")
        if not user.branch_id or user.branch_id != branch.pk:
            raise PermissionDenied(
                "You may only act on invoices at your assigned branch."
            )
        assigned = Branch.objects.filter(pk=user.branch_id).first()
        if assigned is None or not assigned.is_active:
            raise PermissionDenied("Your branch is not active.")
        return branch

    if raw and raw.lower() != "all":
        submitted = _find_branch(raw)
        if submitted is None:
            raise NotFound("Branch not found.")
        if submitted.pk != branch.pk:
            raise ValidationError(
                {"branch": "A return must use the invoice's original selling branch."}
            )

    if not branch.is_active:
        raise PermissionDenied("The invoice branch is not active.")
    return branch


def resolve_customer_origin_branch_for_write(user, raw_branch):
    """Resolve the originating branch for a shared customer write.

    Customer records are shared, but the branch where the relationship starts
    is still an operational fact. Branch users always write their own assigned
    branch; Super Admin must state one explicitly instead of using an implicit
    head-office branch.
    """
    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    raw = "" if raw_branch is None else str(raw_branch).strip()
    if not user.can_view_all_branches:
        if raw.lower() == "all":
            raise PermissionDenied("You may only use your assigned branch.")
        branch = _find_branch(raw) if raw else None
        if branch is not None and branch.pk != user.branch_id:
            raise PermissionDenied("You may only use your assigned branch.")
        branch = branch or Branch.objects.filter(pk=user.branch_id).first()
        if branch is None:
            raise PermissionDenied("Your account has no branch assignment.")
        if not branch.is_active:
            raise PermissionDenied("Your branch is not active.")
        return branch

    if not raw or raw.lower() == "all":
        raise ValidationError(
            {"branch": "Select an originating branch for this customer."}
        )
    branch = _find_branch(raw)
    if branch is None:
        raise NotFound("Branch not found.")
    if not branch.is_active:
        raise PermissionDenied("The selected branch is not active.")
    return branch


def resolve_prescription_branch_for_write(user, raw_branch):
    """Resolve the branch where a prescription is being recorded.

    Optical access is granted separately from customer access. Branch users
    still write only at their assigned branch; Super Admin must state one
    explicitly because head office has no implicit branch.
    """
    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    raw = "" if raw_branch is None else str(raw_branch).strip()
    if not user.can_view_all_branches:
        if raw.lower() == "all":
            raise PermissionDenied("You may only use your assigned branch.")
        branch = _find_branch(raw) if raw else None
        if branch is not None and branch.pk != user.branch_id:
            raise PermissionDenied("You may only use your assigned branch.")
        branch = branch or Branch.objects.filter(pk=user.branch_id).first()
        if branch is None:
            raise PermissionDenied("Your account has no branch assignment.")
        if not branch.is_active:
            raise PermissionDenied("Your branch is not active.")
        return branch

    if not raw or raw.lower() == "all":
        raise ValidationError({"branch": "Select a branch for this prescription."})
    branch = _find_branch(raw)
    if branch is None:
        raise NotFound("Branch not found.")
    if not branch.is_active:
        raise PermissionDenied("The selected branch is not active.")
    return branch


def resolve_transfer_branches_for_write(user, raw_source, raw_destination):
    """Resolve the two active branches on a transfer request.

    A branch user must be involved in the transfer as either source or
    destination; they cannot create a transfer on behalf of two other branches.
    Head office must name both branches explicitly because it has no implicit
    branch assignment.
    """
    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    source_raw = "" if raw_source is None else str(raw_source).strip()
    destination_raw = "" if raw_destination is None else str(raw_destination).strip()

    if not user.can_view_all_branches:
        assigned = Branch.objects.filter(pk=user.branch_id).first()
        if assigned is None:
            raise PermissionDenied("Your account has no branch assignment.")
        if not assigned.is_active:
            raise PermissionDenied("Your branch is not active.")
        if source_raw.lower() == "all" or destination_raw.lower() == "all":
            raise PermissionDenied("You may only use your assigned branch.")
        source = _find_branch(source_raw) if source_raw else assigned
        destination = _find_branch(destination_raw) if destination_raw else None
        if source is None or destination is None:
            raise NotFound("Branch not found.")
        if assigned.pk not in (source.pk, destination.pk):
            raise PermissionDenied(
                "A transfer must involve your assigned branch."
            )
    else:
        if (
            not source_raw
            or not destination_raw
            or source_raw.lower() == "all"
            or destination_raw.lower() == "all"
        ):
            raise ValidationError(
                {
                    "source_branch": "Select the source branch.",
                    "destination_branch": "Select the destination branch.",
                }
            )
        source = _find_branch(source_raw)
        destination = _find_branch(destination_raw)
        if source is None or destination is None:
            raise NotFound("Branch not found.")

    if not source.is_active or not destination.is_active:
        raise PermissionDenied("Transfers require two active branches.")
    if source.pk == destination.pk:
        raise ValidationError(
            {"destination_branch": "Choose a different destination branch."}
        )
    return source, destination


def resolve_transfer_action_branch(user, branch):
    """Ensure a transfer action is performed at the branch that owns it."""
    if not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")
    if user.can_view_all_branches:
        return branch
    if not user.branch_id or user.branch_id != branch.pk:
        raise PermissionDenied("You may only act on a transfer at your assigned branch.")
    if not branch.is_active:
        raise PermissionDenied("Your branch is not active.")
    return branch
