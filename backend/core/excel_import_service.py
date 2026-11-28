"""Excel opening-stock template, validation and atomic batch posting."""
from decimal import Decimal
from io import BytesIO
import hashlib
import json
import uuid

from django.db import IntegrityError, transaction
from django.db.models import Q
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from rest_framework import serializers

from .branch_access import resolve_stock_branch_for_write
from .models import (
    ENTRY_OPENING,
    BranchStock,
    Product,
    ProductVariant,
    StockImportBatch,
    StockImportBatchRow,
)

TEMPLATE_SHEET = "Opening Stock"
TEMPLATE_HEADERS = ("Item SKU / Barcode", "Variant SKU / Barcode", "Quantity")
MAX_IMPORT_ROWS = 2000
MAX_QUANTITY = 2_147_483_647

_ITEM_HEADERS = {
    "item sku / barcode",
    "sku / barcode",
    "item sku",
    "item barcode",
    "sku",
    "barcode",
}
_VARIANT_HEADERS = {
    "variant sku / barcode",
    "variant sku",
    "variant barcode",
}
_QUANTITY_HEADERS = {"quantity", "qty", "stock quantity", "opening quantity"}


def _normalize_header(value):
    return " ".join(str(value or "").strip().lower().split())


def clean_identifier(value):
    """Keep identifiers as text, including leading zeros."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return str(int(value))
    return str(value).strip()


def parse_quantity(value):
    """Return (quantity, error) without accepting booleans or fractions."""
    if value is None:
        return None, "Quantity is required."
    if isinstance(value, bool):
        return None, "Quantity must be a whole number."
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, "Quantity is required."
        if not text.isdigit():
            return None, "Quantity must be a positive whole number."
        value = int(text)
    elif isinstance(value, float):
        if not value.is_integer():
            return None, "Quantity must be a whole number."
        value = int(value)
    elif isinstance(value, Decimal):
        if value != value.to_integral_value():
            return None, "Quantity must be a whole number."
        value = int(value)
    elif not isinstance(value, int):
        return None, "Quantity must be a positive whole number."
    if value < 1:
        return None, "Quantity must be at least 1."
    if value > MAX_QUANTITY:
        return None, "Quantity is too large."
    return value, None


def build_template(branch):
    """Create the approved-column opening-stock template for one branch."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = TEMPLATE_SHEET
    sheet.append(TEMPLATE_HEADERS)
    sheet.freeze_panes = "A2"

    header_fill = PatternFill("solid", fgColor="1F4E78")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for column in ("A", "B"):
        sheet.column_dimensions[column].width = 28
        for row in range(1, MAX_IMPORT_ROWS + 2):
            sheet[f"{column}{row}"].number_format = "@"
    sheet.column_dimensions["C"].width = 16

    quantity_validation = DataValidation(
        type="whole", operator="greaterThan", formula1="0", allow_blank=True
    )
    quantity_validation.error = "Quantity must be a positive whole number."
    quantity_validation.errorTitle = "Invalid quantity"
    quantity_validation.showErrorMessage = True
    sheet.add_data_validation(quantity_validation)
    quantity_validation.add(f"C2:C{MAX_IMPORT_ROWS + 1}")

    instructions = workbook.create_sheet("Instructions")
    instructions.append(["OPTICO opening-stock import"])
    instructions.append(["Branch", f"{branch.code} - {branch.name}"])
    instructions.append([])
    instructions.append(["Column", "How to fill it"])
    instructions.append(
        [
            "Item SKU / Barcode",
            "Exact catalog SKU or barcode. Keep leading zeros by entering this as text.",
        ]
    )
    instructions.append(
        [
            "Variant SKU / Barcode",
            "Required when the product has variants. Use the exact variant SKU or barcode.",
        ]
    )
    instructions.append(["Quantity", "Positive whole number of units to add as opening stock."])
    instructions.column_dimensions["A"].width = 28
    instructions.column_dimensions["B"].width = 90
    instructions["A1"].font = Font(bold=True)
    instructions["A4"].font = Font(bold=True)
    instructions["B4"].font = Font(bold=True)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def _cell(values, index):
    return values[index] if index < len(values) else None


def parse_workbook(uploaded_file):
    """Read the workbook without writing anything and return raw row values."""
    try:
        uploaded_file.seek(0)
        workbook = load_workbook(uploaded_file, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several unrelated error types
        raise serializers.ValidationError(
            "Upload a valid .xlsx workbook."
        ) from exc

    sheet = (
        workbook[TEMPLATE_SHEET]
        if TEMPLATE_SHEET in workbook.sheetnames
        else workbook.active
    )
    header_values = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
    headers = {}
    for index, value in enumerate(header_values):
        normalized = _normalize_header(value)
        if normalized in _ITEM_HEADERS and "item" not in headers:
            headers["item"] = index
        elif normalized in _VARIANT_HEADERS and "variant" not in headers:
            headers["variant"] = index
        elif normalized in _QUANTITY_HEADERS and "quantity" not in headers:
            headers["quantity"] = index
    if "item" not in headers or "quantity" not in headers:
        raise serializers.ValidationError(
            "The workbook must have 'Item SKU / Barcode' and 'Quantity' columns."
        )

    rows = []
    for row_number, values in enumerate(
        sheet.iter_rows(min_row=2, values_only=True), start=2
    ):
        if not any(
            value is not None and str(value).strip() for value in values
        ):
            continue
        if len(rows) >= MAX_IMPORT_ROWS:
            raise serializers.ValidationError(
                f"The workbook may contain at most {MAX_IMPORT_ROWS} item rows."
            )
        quantity, quantity_error = parse_quantity(_cell(values, headers["quantity"]))
        variant_index = headers.get("variant")
        rows.append(
            {
                "row_number": row_number,
                "identifier": clean_identifier(_cell(values, headers["item"])),
                "variant_identifier": (
                    clean_identifier(_cell(values, variant_index))
                    if variant_index is not None
                    else ""
                ),
                "quantity": quantity,
                "quantity_error": quantity_error,
            }
        )
    if not rows:
        raise serializers.ValidationError("The workbook has no item rows.")
    return rows


def _error_parts(exc):
    detail = getattr(exc, "detail", exc)
    if isinstance(detail, dict):
        parts = []
        for field, messages in detail.items():
            if not isinstance(messages, (list, tuple)):
                messages = [messages]
            parts.extend((str(field), str(message)) for message in messages)
        return parts
    if isinstance(detail, (list, tuple)):
        return [("item", str(message)) for message in detail]
    return [("item", str(detail))]


def _exact_matches(model, identifier):
    return list(model.objects.filter(Q(sku__iexact=identifier) | Q(barcode__iexact=identifier)))


def resolve_item(identifier, variant_identifier):
    """Resolve exact product/variant identifiers, reporting ambiguity."""
    identifier = clean_identifier(identifier)
    variant_identifier = clean_identifier(variant_identifier)
    if not identifier:
        return None, None, "item", "Enter an item SKU or barcode."

    product_matches = _exact_matches(Product, identifier)
    variant_matches = _exact_matches(ProductVariant, identifier)

    if variant_identifier:
        variant_candidates = _exact_matches(ProductVariant, variant_identifier)
        if not variant_candidates:
            return (
                None,
                None,
                "variant_identifier",
                "Variant SKU / Barcode was not found in the catalog.",
            )
        if len(variant_candidates) > 1:
            return (
                None,
                None,
                "variant_identifier",
                "Variant SKU / Barcode is ambiguous in the catalog.",
            )
        variant = variant_candidates[0]
        product_ids = {product.pk for product in product_matches}
        if product_ids and variant.product_id not in product_ids:
            return (
                None,
                None,
                "item",
                "Item SKU / Barcode and variant identifier do not match.",
            )
        if (
            not product_ids
            and not any(candidate.pk == variant.pk for candidate in variant_matches)
        ):
            return (
                None,
                None,
                "item",
                "Item SKU / Barcode and variant identifier do not match.",
            )
        return variant.product, variant, None, None

    total_matches = len(product_matches) + len(variant_matches)
    if total_matches == 0:
        return None, None, "item", "Item SKU / Barcode was not found in the catalog."
    if total_matches > 1:
        return (
            None,
            None,
            "item",
            "Item SKU / Barcode is ambiguous; enter the exact variant identifier.",
        )
    if product_matches:
        product = product_matches[0]
        if product.variants.exists():
            return (
                product,
                None,
                "variant_identifier",
                "This product has variants; enter the exact Variant SKU / Barcode.",
            )
        return product, None, None, None

    variant = variant_matches[0]
    return (
        variant.product,
        variant,
        "variant_identifier",
        "This identifier belongs to a variant; enter it in Variant SKU / Barcode.",
    )


def _current_quantity(branch, product, variant):
    if product is None:
        return 0
    return (
        BranchStock.objects.filter(
            branch=branch, product=product, variant=variant
        ).values_list("quantity_on_hand", flat=True).first()
        or 0
    )


def validate_import_rows(branch, raw_rows):
    """Resolve and validate every row; never writes to the database."""
    from .serializers import stock_is_established, validate_stock_item

    validated_rows = []
    for raw in raw_rows:
        row_number = int(raw.get("row_number") or 0)
        identifier = clean_identifier(raw.get("identifier"))
        variant_identifier = clean_identifier(raw.get("variant_identifier"))
        quantity = raw.get("quantity")
        quantity_error = raw.get("quantity_error")
        if quantity_error:
            quantity, quantity_error = parse_quantity(raw.get("quantity"))
        elif quantity is not None:
            quantity, quantity_error = parse_quantity(quantity)
        else:
            quantity_error = "Quantity is required."

        row = {
            "row_number": row_number,
            "identifier": identifier,
            "variant_identifier": variant_identifier,
            "quantity": quantity,
            "product": None,
            "variant": None,
            "item": "",
            "current_quantity": 0,
            "proposed_quantity": quantity if quantity and not quantity_error else None,
            "opening_stock_allowed": False,
            "errors": [],
        }

        if quantity_error:
            row["errors"].append(
                {"row": row_number, "field": "quantity", "message": quantity_error}
            )

        product, variant, field, message = resolve_item(identifier, variant_identifier)
        if message:
            row["errors"].append(
                {"row": row_number, "field": field, "message": message}
            )
        row["product"] = product
        row["variant"] = variant
        if product is not None:
            row["item"] = (
                f"{product.name} · {variant.name} ({variant.sku})"
                if variant is not None
                else f"{product.name} ({product.sku})"
            )
            row["current_quantity"] = _current_quantity(branch, product, variant)
            try:
                validated_variant = validate_stock_item(product, variant)
            except serializers.ValidationError as exc:
                for error_field, error_message in _error_parts(exc):
                    row["errors"].append(
                        {
                            "row": row_number,
                            "field": error_field,
                            "message": error_message,
                        }
                    )
            else:
                row["variant"] = validated_variant
                established = stock_is_established(branch, product, validated_variant)
                row["opening_stock_allowed"] = not established
                if established:
                    row["errors"].append(
                        {
                            "row": row_number,
                            "field": "quantity",
                            "message": (
                                "Opening stock already exists for this branch item."
                            ),
                        }
                    )
        validated_rows.append(row)

    item_groups = {}
    identifier_groups = {}
    for row in validated_rows:
        if row["product"] is not None:
            key = (row["product"].pk, row["variant"].pk if row["variant"] else None)
            item_groups.setdefault(key, []).append(row)
        elif row["identifier"]:
            key = (
                row["identifier"].casefold(),
                row["variant_identifier"].casefold(),
            )
            identifier_groups.setdefault(key, []).append(row)

    for group in list(item_groups.values()) + list(identifier_groups.values()):
        if len(group) < 2:
            continue
        numbers = ", ".join(str(row["row_number"]) for row in group)
        for row in group:
            row["errors"].append(
                {
                    "row": row["row_number"],
                    "field": "identifier",
                    "message": (
                        f"Duplicate item on rows {numbers}; combine quantities "
                        "into one row."
                    ),
                }
            )

    return validated_rows


def preview_row_payload(row):
    """Return a JSON-safe preview row for the API response."""
    product = row["product"]
    variant = row["variant"]
    return {
        "row_number": row["row_number"],
        "identifier": row["identifier"],
        "variant_identifier": row["variant_identifier"],
        "quantity": row["quantity"],
        "product": (
            {"id": product.pk, "sku": product.sku, "name": product.name}
            if product is not None
            else None
        ),
        "variant": (
            {"id": variant.pk, "sku": variant.sku, "name": variant.name}
            if variant is not None
            else None
        ),
        "item": row["item"],
        "current_quantity": row["current_quantity"],
        "proposed_quantity": row["proposed_quantity"],
        "opening_stock_allowed": row["opening_stock_allowed"],
        "errors": row["errors"],
    }


def preview_payload(branch, retry_uuid, filename, rows):
    """Build the complete read-only preview response."""
    flat_errors = [
        error
        for row in rows
        for error in row["errors"]
    ]
    return {
        "branch": {
            "id": branch.pk,
            "code": branch.code,
            "name": branch.name,
        },
        "entry_type": ENTRY_OPENING,
        "retry_uuid": retry_uuid,
        "filename": filename,
        "row_count": len(rows),
        "valid_rows": sum(1 for row in rows if not row["errors"]),
        "error_count": len(flat_errors),
        "can_confirm": bool(rows) and not flat_errors,
        "rows": [preview_row_payload(row) for row in rows],
        "errors": flat_errors,
    }


def batch_fingerprint(branch, actor, rows, reference, note):
    """Fingerprint the raw confirmation payload for retry conflict detection."""
    payload = {
        "branch_id": branch.pk,
        "actor_id": actor.pk,
        "entry_type": ENTRY_OPENING,
        "reference": (reference or "").strip(),
        "note": (note or "").strip(),
        "rows": [
            {
                "row_number": int(row["row_number"]),
                "identifier": clean_identifier(row.get("identifier")),
                "variant_identifier": clean_identifier(row.get("variant_identifier")),
                "quantity": row["quantity"],
            }
            for row in rows
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def movement_idempotency_key(retry_uuid, row_number):
    """Derive one stable stock-movement key per batch row."""
    seed = f"optico-opening-stock-import:{retry_uuid}:{row_number}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _movement_reference(reference, row_number):
    base = (reference or "").strip() or "EXCEL-OPENING"
    return f"{base} row {row_number}"[:120]


def _movement_note(note, row_number):
    base = (note or "").strip()
    prefix = f"Excel opening-stock import row {row_number}"
    return f"{prefix}: {base}" if base else prefix


def _create_batch(request, attrs, branch, rows, fingerprint):
    from .serializers import StockEntrySerializer

    retry_uuid = attrs["retry_uuid"]
    reference = (attrs.get("reference") or "").strip()
    note = (attrs.get("note") or "").strip()
    batch = StockImportBatch.objects.create(
        retry_uuid=retry_uuid,
        branch=branch,
        actor=request.user,
        reference=reference,
        note=note,
        fingerprint=fingerprint,
        row_count=len(rows),
    )
    for row in rows:
        entry = StockEntrySerializer(
            data={
                "branch": str(branch.pk),
                "product": row["product"].pk,
                "variant": row["variant"].pk if row["variant"] else None,
                "entry_type": ENTRY_OPENING,
                "quantity": row["quantity"],
                "reference": _movement_reference(reference, row["row_number"]),
                "note": _movement_note(note, row["row_number"]),
                "idempotency_key": movement_idempotency_key(
                    retry_uuid, row["row_number"]
                ),
            },
            context={"request": request},
        )
        entry.is_valid(raise_exception=True)
        movement, _ = entry.save()
        StockImportBatchRow.objects.create(
            batch=batch,
            row_number=row["row_number"],
            identifier=row["identifier"],
            variant_identifier=row["variant_identifier"],
            quantity=row["quantity"],
            product=row["product"],
            variant=row["variant"],
            stock_movement=movement,
        )
    return batch


def post_import_batch(request, attrs):
    """Revalidate and atomically post one opening-stock import batch."""
    from .serializers import StockConflict

    user = request.user
    raw_branch = attrs.get("branch")
    rows_payload = attrs["rows"]
    retry_uuid = attrs["retry_uuid"]
    reference = (attrs.get("reference") or "").strip()
    note = (attrs.get("note") or "").strip()

    for attempt in range(2):
        try:
            with transaction.atomic():
                branch = resolve_stock_branch_for_write(user, raw_branch)
                fingerprint = batch_fingerprint(
                    branch, user, rows_payload, reference, note
                )
                existing = StockImportBatch.objects.select_for_update().filter(
                    retry_uuid=retry_uuid
                ).first()
                if existing is not None:
                    if existing.fingerprint != fingerprint:
                        raise StockConflict(
                            "This retry identifier was already used for a "
                            "different stock import."
                        )
                    return existing, True

                validated_rows, errors = _validated_rows_for_post(branch, rows_payload)
                if errors:
                    raise serializers.ValidationError({"rows": errors})
                batch = _create_batch(
                    request,
                    attrs,
                    branch,
                    validated_rows,
                    fingerprint,
                )
                return batch, False
        except IntegrityError:
            existing = StockImportBatch.objects.filter(retry_uuid=retry_uuid).first()
            if existing is not None:
                branch = resolve_stock_branch_for_write(user, raw_branch)
                fingerprint = batch_fingerprint(
                    branch, user, rows_payload, reference, note
                )
                if existing.fingerprint != fingerprint:
                    raise StockConflict(
                        "This retry identifier was already used for a "
                        "different stock import."
                    ) from None
                return existing, True
            if attempt:
                raise

    raise serializers.ValidationError("The stock import could not be posted.")


def _validated_rows_for_post(branch, rows_payload):
    rows = validate_import_rows(branch, rows_payload)
    errors = [error for row in rows for error in row["errors"]]
    return rows, errors
