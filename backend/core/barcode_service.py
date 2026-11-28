"""Server-side barcode allocation and chain-wide uniqueness enforcement.

``Product.barcode`` and ``ProductVariant.barcode`` keep their existing columns so
supplier values remain byte-for-byte unchanged. A shared ``CatalogBarcode`` row
reserves the case-folded code across both tables, which prevents a product and a
variant from resolving to the same scanned value. Generated codes come from a
database sequence; the unique reservation row makes concurrent allocation safe.
"""
from django.db import IntegrityError, transaction

from .models import BarcodeSequence, CatalogBarcode, Product, ProductVariant

PRODUCT_CODE_PREFIX = "1"
VARIANT_CODE_PREFIX = "2"
MAX_GENERATION_ATTEMPTS = 8


class BarcodeGenerationError(RuntimeError):
    """Raised when a fresh code could not be reserved."""


def clean_barcode(value):
    return str(value or "").strip() or None


def reserve_barcode(instance, code, kind=None):
    """Mirror ``code`` into the shared registry for a product or variant."""
    if kind is None:
        kind = "variant" if isinstance(instance, ProductVariant) else "product"
    owner_field = "variant" if kind == "variant" else "product"
    key = clean_barcode(code)
    key = key.casefold() if key else None

    # Join the caller's transaction (without a separate savepoint) so a failed
    # reservation rolls back the barcode write that triggered it.
    with transaction.atomic(savepoint=False):
        current = CatalogBarcode.objects.filter(**{owner_field: instance}).first()
        if current is not None and current.code_key == key:
            return
        if current is not None:
            current.delete()
        if key is not None:
            CatalogBarcode.objects.create(code_key=key, **{owner_field: instance})


def generated_code(kind):
    """Return the next deterministic, namespace-separated catalog code."""
    prefix = VARIANT_CODE_PREFIX if kind == "variant" else PRODUCT_CODE_PREFIX
    sequence = BarcodeSequence.objects.create()
    return f"{prefix}{sequence.pk:012d}"


def assign_generated_barcode(instance, kind):
    """Assign and save a generated code when ``instance`` has a blank barcode."""
    if clean_barcode(instance.barcode):
        return False
    for _ in range(MAX_GENERATION_ATTEMPTS):
        candidate = generated_code(kind)
        with transaction.atomic():
            instance.barcode = candidate
            try:
                instance.save(update_fields=["barcode", "updated_at"])
            except IntegrityError:
                continue
        return True
    raise BarcodeGenerationError("Unable to reserve a unique generated barcode.")
