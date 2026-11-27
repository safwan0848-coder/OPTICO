"""Transactional inter-branch stock transfer transitions."""
import hashlib
import json
import uuid

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import (
    APIException,
    NotFound,
    PermissionDenied,
    ValidationError,
)

from .branch_access import resolve_transfer_action_branch
from .models import (
    ENTRY_TRANSFER_IN,
    ENTRY_TRANSFER_OUT,
    ROLE_MANAGER,
    ROLE_STAFF,
    TRANSFER_APPROVED,
    TRANSFER_CANCELLED,
    TRANSFER_DISPATCHED,
    TRANSFER_RECEIVED,
    TRANSFER_REQUESTED,
    BranchStock,
    StockMovement,
    StockTransfer,
    StockTransferEvent,
    StockTransferLine,
)
from .serializers import validate_stock_item


class TransferConflict(APIException):
    status_code = 409
    default_detail = "This retry UUID was already used for different transfer details."
    default_code = "transfer_action_conflict"


class TransferUnavailable(APIException):
    status_code = 409
    default_detail = "The requested quantity is not available for transfer."
    default_code = "transfer_stock_unavailable"


def _creation_fingerprint(data, actor):
    value = {
        "actor": actor.pk,
        "source_branch": data["source_branch"].pk,
        "destination_branch": data["destination_branch"].pk,
        "product": data["product"].pk,
        "variant": data["variant"].pk if data.get("variant") else None,
        "quantity": data["quantity"],
        "external_reference": (data.get("external_reference") or "").strip(),
        "note": (data.get("note") or "").strip(),
    }
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def _action_fingerprint(transfer, action, actor, data):
    value = {
        "transfer": transfer.pk,
        "actor": actor.pk,
        "action": action,
        "quantity_approved": data.get("quantity_approved"),
        "reference": (data.get("reference") or "").strip(),
        "note": (data.get("note") or "").strip(),
        "lines": [
            {
                "line": receipt["line"].pk,
                "received_quantity": receipt["received_quantity"],
                "discrepancy_quantity": receipt["discrepancy_quantity"],
                "note": (receipt.get("note") or "").strip(),
            }
            for receipt in sorted(
                (data.get("lines") or []), key=lambda item: item["line"].pk
            )
        ],
    }
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def _replayed_event(key, expected, transfer_id):
    event = StockTransferEvent.objects.filter(retry_uuid=key).first()
    if event is None:
        return None
    if event.transfer_id != transfer_id or event.request_fingerprint != expected:
        raise TransferConflict()
    return event


def _record_event(
    transfer, from_status, to_status, action, actor, data, key, expected, details
):
    try:
        return StockTransferEvent.objects.create(
            transfer=transfer,
            from_status=from_status,
            to_status=to_status,
            action=action,
            actor=actor,
            note=(data.get("note") or "").strip(),
            reference=(data.get("reference") or "").strip(),
            details=details,
            request_fingerprint=expected,
            retry_uuid=key,
        )
    except IntegrityError as exc:
        event = _replayed_event(key, expected, transfer.pk)
        if event is not None:
            return event
        raise TransferConflict() from exc


def _require_role(actor, action):
    if actor.can_view_all_branches:
        return
    if action == "approve":
        if actor.role != ROLE_MANAGER:
            raise PermissionDenied("Only Shop Managers can approve stock transfers.")
        return
    if actor.role not in (ROLE_STAFF, ROLE_MANAGER):
        raise PermissionDenied("You are not authorized to perform transfer actions.")


def _require_action_branch(actor, transfer, action):
    if action == "dispatch":
        resolve_transfer_action_branch(actor, transfer.source_branch)
    elif action == "receive":
        resolve_transfer_action_branch(actor, transfer.destination_branch)
    elif actor.can_view_all_branches:
        return
    elif actor.branch_id not in (
        transfer.source_branch_id,
        transfer.destination_branch_id,
    ):
        raise PermissionDenied(
            "You may only act on transfers involving your assigned branch."
        )


def _load_transfer(transfer_id):
    transfer = (
        StockTransfer.objects.select_for_update()
        .select_related("source_branch", "destination_branch")
        .filter(pk=transfer_id)
        .first()
    )
    if transfer is None:
        raise NotFound("Stock transfer not found.")
    return transfer


def _load_line(transfer):
    line = StockTransferLine.objects.select_for_update().filter(transfer=transfer).first()
    if line is None:
        raise ValidationError({"transfer": "This transfer has no stock line."})
    return line


def _locked_stock(branch, product, variant):
    return (
        BranchStock.objects.select_for_update(of=("self",))
        .filter(branch=branch, product=product, variant=variant)
        .order_by("pk")
        .first()
    )


def _start_action(transfer_id, action, actor, data):
    transfer = _load_transfer(transfer_id)
    key = uuid.UUID(str(data["retry_uuid"]))
    expected = _action_fingerprint(transfer, action, actor, data)
    _require_role(actor, action)
    _require_action_branch(actor, transfer, action)
    replayed = _replayed_event(key, expected, transfer.pk)
    if replayed is not None:
        return transfer, key, expected, True
    return transfer, key, expected, False


def create_transfer(data, actor):
    """Create a requested transfer once, replaying an identical retry UUID."""

    _require_role(actor, "request")
    key = uuid.UUID(str(data["retry_uuid"]))
    expected = _creation_fingerprint(data, actor)
    existing = StockTransfer.objects.filter(retry_uuid=key).first()
    if existing is not None:
        if existing.request_fingerprint != expected:
            raise TransferConflict()
        return existing, True

    for attempt in range(2):
        try:
            with transaction.atomic():
                existing = StockTransfer.objects.select_for_update().filter(
                    retry_uuid=key
                ).first()
                if existing is not None:
                    if existing.request_fingerprint != expected:
                        raise TransferConflict()
                    return existing, True
                transfer = StockTransfer.objects.create(
                    reference=f"TRF-{key.hex[:12].upper()}",
                    source_branch=data["source_branch"],
                    destination_branch=data["destination_branch"],
                    status=TRANSFER_REQUESTED,
                    external_reference=(data.get("external_reference") or "").strip(),
                    note=(data.get("note") or "").strip(),
                    requested_by=actor,
                    retry_uuid=key,
                    request_fingerprint=expected,
                )
                StockTransferLine.objects.create(
                    transfer=transfer,
                    product=data["product"],
                    variant=data.get("variant"),
                    quantity_requested=data["quantity"],
                )
            return transfer, False
        except IntegrityError as exc:
            existing = StockTransfer.objects.filter(retry_uuid=key).first()
            if existing is not None:
                if existing.request_fingerprint != expected:
                    raise TransferConflict() from exc
                return existing, True
            if attempt == 0:
                continue
            raise TransferConflict() from exc


def approve_transfer(transfer_id, data, actor):
    """Reserve approved source stock without reducing on-hand quantity."""

    with transaction.atomic():
        transfer, key, expected, replayed = _start_action(
            transfer_id, "approve", actor, data
        )
        if replayed:
            return transfer, True
        if transfer.status != TRANSFER_REQUESTED:
            raise ValidationError(
                {"status": f"Cannot approve a transfer that is {transfer.status}."}
            )
        line = _load_line(transfer)
        quantity = data.get("quantity_approved") or line.quantity_requested
        if quantity < 1 or quantity > line.quantity_requested:
            raise ValidationError(
                {
                    "quantity_approved": (
                        f"Approve between 1 and {line.quantity_requested} units."
                    )
                }
            )

        stock = _locked_stock(
            transfer.source_branch, line.product, line.variant
        )
        available = stock.quantity_available if stock else 0
        if available < quantity:
            raise TransferUnavailable(
                {
                    "detail": (
                        f"Only {available} units are available at "
                        f"{transfer.source_branch.code}; {quantity} requested."
                    ),
                    "product": line.product_id,
                    "variant": line.variant_id,
                }
            )
        stock.quantity_reserved += quantity
        stock.save(update_fields=["quantity_reserved", "updated_at"])

        from_status = transfer.status
        line.quantity_approved = quantity
        line.save(update_fields=["quantity_approved"])
        transfer.status = TRANSFER_APPROVED
        transfer.approved_by = actor
        transfer.approved_at = timezone.now()
        transfer.save(
            update_fields=["status", "approved_by", "approved_at", "updated_at"]
        )
        _record_event(
            transfer,
            from_status,
            TRANSFER_APPROVED,
            "approve",
            actor,
            data,
            key,
            expected,
            {
                "line": line.pk,
                "quantity_approved": quantity,
                "reserved_at_source": quantity,
            },
        )
    return transfer, False


def dispatch_transfer(transfer_id, data, actor):
    """Deduct source on-hand stock and move reserved units into transit once."""

    with transaction.atomic():
        transfer, key, expected, replayed = _start_action(
            transfer_id, "dispatch", actor, data
        )
        if replayed:
            return transfer, True
        if transfer.status != TRANSFER_APPROVED:
            raise ValidationError(
                {"status": f"Cannot dispatch a transfer that is {transfer.status}."}
            )
        line = _load_line(transfer)
        quantity = line.quantity_approved
        if line.quantity_dispatched:
            raise ValidationError({"status": "This transfer was already dispatched."})

        stock = _locked_stock(
            transfer.source_branch, line.product, line.variant
        )
        if stock is None or stock.quantity_on_hand < quantity:
            raise TransferUnavailable(
                {
                    "detail": (
                        f"Source on-hand stock is below the approved {quantity} units."
                    )
                }
            )
        if stock.quantity_reserved < quantity:
            raise TransferConflict("The approved source reservation is missing.")

        reference = (data.get("reference") or "").strip() or transfer.reference
        stock.quantity_on_hand -= quantity
        stock.quantity_reserved -= quantity
        stock.save(
            update_fields=["quantity_on_hand", "quantity_reserved", "updated_at"]
        )
        movement_key = uuid.uuid5(key, f"transfer-out:{line.pk}")
        movement = StockMovement.objects.create(
            branch=transfer.source_branch,
            product=line.product,
            variant=line.variant,
            entry_type=ENTRY_TRANSFER_OUT,
            quantity_added=0,
            quantity_removed=quantity,
            balance_after=stock.quantity_on_hand,
            reference=reference,
            note=f"Dispatched stock transfer {transfer.reference}.",
            actor=actor,
            idempotency_key=f"transfer-out:{line.pk}:{movement_key.hex}",
        )
        line.quantity_dispatched = quantity
        line.stock_movement_out = movement
        line.save(update_fields=["quantity_dispatched", "stock_movement_out"])

        from_status = transfer.status
        transfer.status = TRANSFER_DISPATCHED
        transfer.dispatched_by = actor
        transfer.dispatched_at = timezone.now()
        transfer.save(
            update_fields=["status", "dispatched_by", "dispatched_at", "updated_at"]
        )
        _record_event(
            transfer,
            from_status,
            TRANSFER_DISPATCHED,
            "dispatch",
            actor,
            data,
            key,
            expected,
            {
                "line": line.pk,
                "quantity_dispatched": quantity,
                "stock_movement": movement.pk,
            },
        )
    return transfer, False


def _validate_receipts(transfer, data):
    receipts = data.get("lines") or []
    if not receipts:
        raise ValidationError({"lines": "Provide confirmed quantity for this receipt."})
    lines = {line.pk: line for line in transfer.lines.all()}
    validated = []
    for receipt in receipts:
        line = receipt.get("line")
        if line is None or line.pk not in lines:
            raise ValidationError({"lines": "A receipt line does not belong to this transfer."})
        if transfer.status != TRANSFER_DISPATCHED:
            raise ValidationError({"status": f"Cannot receive a transfer that is {transfer.status}."})
        received = receipt.get("received_quantity", 0) or 0
        discrepancy = receipt.get("discrepancy_quantity", 0) or 0
        if received < 0 or discrepancy < 0 or received + discrepancy == 0:
            raise ValidationError(
                {"lines": "Provide a received or discrepancy quantity greater than zero."}
            )
        outstanding = lines[line.pk].quantity_outstanding
        if received + discrepancy > outstanding:
            raise ValidationError(
                {
                    "lines": (
                        f"Line {line.pk} has only {outstanding} dispatched units "
                        "left to resolve."
                    )
                }
            )
        validated.append(
            {
                "line": lines[line.pk],
                "received_quantity": received,
                "discrepancy_quantity": discrepancy,
                "note": receipt.get("note") or "",
            }
        )
    return validated


def receive_transfer(transfer_id, data, actor):
    """Post only confirmed quantities and keep shortages visible."""

    with transaction.atomic():
        transfer, key, expected, replayed = _start_action(
            transfer_id, "receive", actor, data
        )
        if replayed:
            return transfer, True
        receipts = _validate_receipts(transfer, data)
        total_received = sum(item["received_quantity"] for item in receipts)
        reference = (data.get("reference") or "").strip() or transfer.reference

        stock = None
        if total_received:
            stock, _ = BranchStock.objects.select_for_update().get_or_create(
                branch=transfer.destination_branch,
                product=receipts[0]["line"].product,
                variant=receipts[0]["line"].variant,
                defaults={"quantity_on_hand": 0},
            )
            stock.quantity_on_hand += total_received
            stock.save(update_fields=["quantity_on_hand", "updated_at"])

        details = []
        for receipt in receipts:
            line = receipt["line"]
            movement = None
            if receipt["received_quantity"]:
                movement_key = uuid.uuid5(key, f"transfer-in:{line.pk}")
                movement = StockMovement.objects.create(
                    branch=transfer.destination_branch,
                    product=line.product,
                    variant=line.variant,
                    entry_type=ENTRY_TRANSFER_IN,
                    quantity_added=receipt["received_quantity"],
                    quantity_removed=0,
                    balance_after=stock.quantity_on_hand,
                    reference=reference,
                    note=(
                        f"Received {receipt['received_quantity']} units of stock "
                        f"transfer {transfer.reference}."
                    ),
                    actor=actor,
                    idempotency_key=f"transfer-in:{line.pk}:{movement_key.hex}",
                )
                line.receipt_movements.add(movement)
            line.quantity_received += receipt["received_quantity"]
            line.quantity_discrepancy += receipt["discrepancy_quantity"]
            line.save(
                update_fields=["quantity_received", "quantity_discrepancy"]
            )
            details.append(
                {
                    "line": line.pk,
                    "received_quantity": receipt["received_quantity"],
                    "discrepancy_quantity": receipt["discrepancy_quantity"],
                    "stock_movement": movement.pk if movement else None,
                }
            )

        remaining = sum(
            line.quantity_outstanding for line in transfer.lines.all()
        )
        to_status = TRANSFER_RECEIVED if remaining == 0 else TRANSFER_DISPATCHED
        from_status = transfer.status
        if to_status == TRANSFER_RECEIVED:
            transfer.status = TRANSFER_RECEIVED
            transfer.received_by = actor
            transfer.received_at = timezone.now()
            transfer.save(
                update_fields=["status", "received_by", "received_at", "updated_at"]
            )
        _record_event(
            transfer,
            from_status,
            to_status,
            "receive",
            actor,
            data,
            key,
            expected,
            {"lines": details, "quantity_in_transit_remaining": remaining},
        )
    return transfer, False


def cancel_transfer(transfer_id, data, actor):
    """Cancel before dispatch and release any approved source reservation."""

    with transaction.atomic():
        transfer, key, expected, replayed = _start_action(
            transfer_id, "cancel", actor, data
        )
        if replayed:
            return transfer, True
        if transfer.status not in (TRANSFER_REQUESTED, TRANSFER_APPROVED):
            raise ValidationError(
                {"status": f"Cannot cancel a transfer that is {transfer.status}."}
            )
        line = _load_line(transfer)
        released = 0
        if transfer.status == TRANSFER_APPROVED and line.quantity_approved:
            stock = _locked_stock(
                transfer.source_branch, line.product, line.variant
            )
            if stock is None or stock.quantity_reserved < line.quantity_approved:
                raise TransferConflict("The approved source reservation is missing.")
            released = line.quantity_approved
            stock.quantity_reserved -= released
            stock.save(update_fields=["quantity_reserved", "updated_at"])

        from_status = transfer.status
        transfer.status = TRANSFER_CANCELLED
        transfer.cancelled_by = actor
        transfer.cancelled_at = timezone.now()
        transfer.save(
            update_fields=["status", "cancelled_by", "cancelled_at", "updated_at"]
        )
        _record_event(
            transfer,
            from_status,
            TRANSFER_CANCELLED,
            "cancel",
            actor,
            data,
            key,
            expected,
            {"released_reservation": released},
        )
    return transfer, False
