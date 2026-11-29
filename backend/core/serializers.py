import os
import json
import logging
import uuid
import warnings
from decimal import Decimal, InvalidOperation

from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Sum
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .barcode_service import (
    assign_generated_barcode,
    clean_barcode,
    reserve_barcode,
)
from .branch_access import (
    resolve_customer_origin_branch_for_write,
    resolve_invoice_branch_for_write,
    resolve_prescription_branch_for_write,
    resolve_stock_branch_for_write,
    resolve_transfer_branches_for_write,
)
from .excel_import_service import (
    parse_workbook,
    post_import_batch,
    preview_payload,
    validate_import_rows,
)
from .models import (
    ADJUSTMENT_REASON_CHOICES,
    ALLOWED_ORDER_TRANSITIONS,
    CANCELLATION_REASON_CHOICES,
    REFUND_METHOD_CHOICES,
    REFUND_METHOD_SPLIT,
    REFUND_REASON_CHOICES,
    REFUND_REASON_INVOICE_CANCELLATION,
    RETURN_CONDITION_CHOICES,
    RETURN_REASON_CHOICES,
    SUPPLIER_RETURN_REASON_CHOICES,
    Branch,
    BranchStock,
    CatalogBarcode,
    Customer,
    ENTRY_ADJUSTMENT,
    ENTRY_OPENING,
    ENTRY_RECEIVED,
    ENTRY_TYPE_CHOICES,
    EXPENSE_CATEGORY_CHOICES,
    EXPENSE_PAYMENT_METHOD_CHOICES,
    FULFILLMENT_CHOICES,
    FULFILLMENT_EXTERNAL,
    FULFILLMENT_IN_STOCK,
    ORDER_AWAITING_SOURCING,
    ORDER_DELIVERED,
    ORDER_FITTING,
    ORDER_READY,
    ORDER_RECEIVED,
    ORDER_SENT_TO_LAB,
    ORDER_STATUS_CHOICES,
    STOCK_ENTRY_TYPE_CHOICES,
    TRANSFER_STATUS_CHOICES,
    CustomerReturn,
    DailyExpense,
    InvoiceCancellation,
    Order,
    OrderLine,
    OrderStatusEvent,
    PendingSourcing,
    PosInvoice,
    PosInvoiceLine,
    PosPayment,
    PosRefund,
    PosRefundBatch,
    Prescription,
    Product,
    ProductImage,
    ProductVariant,
    Promotion,
    PromotionItem,
    StockImportBatch,
    StockImportBatchRow,
    StockMovement,
    StockTransfer,
    StockTransferEvent,
    StockTransferLine,
    Supplier,
    SupplierReturnBatch,
    SupplierReturnCredit,
    SupplierReturnLine,
    VENDOR_PAYMENT_METHOD_CHOICES,
    VendorBill,
    VendorBillLine,
    VendorBillPayment,
    User,
    normalize_phone_number,
)
from .permissions import has_explicit_prescription_permission
from .promotion_service import (
    eligible_promotions,
    expense_fingerprint,
    promotion_eligibility_issue,
    promotion_fingerprint,
    resolve_promotion_scope_for_write,
    serialize_eligible_promotion,
)
from .pos_rules import (
    calculate_line,
    calculate_totals,
    finalization_ready,
    missing_pos_rules,
    pos_rules,
)
from .refund_service import (
    remaining_refundable,
    remaining_refundable_by_method,
    serialize_cancellation,
    serialize_refund_batch,
)
from .return_service import line_return_state
from .supplier_return_service import (
    confirm_supplier_return_credit,
    create_supplier_return,
)
from .vendor_purchase_service import (
    create_vendor_bill,
    pay_vendor_bill,
    receive_vendor_bill,
)

logger = logging.getLogger(__name__)

_MISSING = object()


class StockConflict(APIException):
    status_code = 409
    default_detail = "This retry identifier was already used for different details."
    default_code = "idempotency_conflict"


class DuplicateCustomer(APIException):
    status_code = 409
    default_detail = "A customer with this phone number already exists."
    default_code = "duplicate_customer"


def validate_retry_uuid(value):
    """Normalize a UUID retry identifier used by replay-safe actions."""

    text = str(value or "").strip()
    try:
        return str(uuid.UUID(text))
    except (ValueError, AttributeError, TypeError) as exc:
        raise serializers.ValidationError("Provide a UUID retry identifier.") from exc


class PositiveWholeNumberField(serializers.IntegerField):
    """An integer field that rejects booleans and fractional input."""

    def to_internal_value(self, data):
        if isinstance(data, bool):
            self.fail("invalid")
        if isinstance(data, str):
            text = data.strip()
            if not text.isdigit():
                self.fail("invalid")
            data = text
        elif isinstance(data, float):
            if not data.is_integer():
                self.fail("invalid")
            data = int(data)
        elif isinstance(data, Decimal):
            if data != data.to_integral_value():
                self.fail("invalid")
            data = int(data)
        return super().to_internal_value(data)


class SignedNonZeroWholeNumberField(serializers.IntegerField):
    """A signed integer delta that rejects booleans, fractions and zero."""

    def to_internal_value(self, data):
        if isinstance(data, bool):
            self.fail("invalid")
        if isinstance(data, str):
            text = data.strip()
            digits = text[1:] if text[:1] in {"+", "-"} else text
            if not digits.isdigit():
                self.fail("invalid")
            data = int(text)
        elif isinstance(data, float):
            if not data.is_integer():
                self.fail("invalid")
            data = int(data)
        elif isinstance(data, Decimal):
            if data != data.to_integral_value():
                self.fail("invalid")
            data = int(data)
        value = super().to_internal_value(data)
        if value == 0:
            raise serializers.ValidationError("Quantity change must not be zero.")
        return value


class BlankAsNullDecimalField(serializers.DecimalField):
    """Optional decimal that keeps blank input null and zero input as zero."""

    def validate_empty_values(self, data):
        if data == "":
            data = None
        return super().validate_empty_values(data)


class BlankAsNullIntegerField(serializers.IntegerField):
    """Optional integer that keeps blank input null and zero input as zero."""

    def validate_empty_values(self, data):
        if data == "":
            data = None
        return super().validate_empty_values(data)


def validate_stock_item(product, variant):
    """Return the item variant, enforcing the product/variant contract."""
    if not product.is_active:
        raise serializers.ValidationError(
            {"product": "This product is inactive and cannot receive stock."}
        )
    if product.variants.exists():
        if variant is None:
            raise serializers.ValidationError(
                {"variant": "Select the exact variant for this product."}
            )
        if variant.product_id != product.pk:
            raise serializers.ValidationError(
                {"variant": "This variant does not belong to the selected product."}
            )
        if not variant.is_active:
            raise serializers.ValidationError(
                {"variant": "This variant is inactive and cannot receive stock."}
            )
        return variant
    if variant is not None:
        raise serializers.ValidationError(
            {"variant": "This product has no variants; omit the variant."}
        )
    return None


def current_stock_quantity(branch, product, variant):
    row = BranchStock.objects.filter(
        branch=branch, product=product, variant=variant
    ).first()
    return row.quantity_on_hand if row else 0


def available_stock_quantity(branch, product, variant):
    """Sellable units after subtracting stock reserved by approved transfers."""

    row = BranchStock.objects.filter(
        branch=branch, product=product, variant=variant
    ).first()
    return row.quantity_available if row else 0


def stock_is_established(branch, product, variant):
    item = {"branch": branch, "product": product, "variant": variant}
    return (
        BranchStock.objects.filter(**item).exists()
        or StockMovement.objects.filter(**item).exists()
    )


def locked_stock_row(branch, product, variant):
    return BranchStock.objects.select_for_update(of=("self",)).filter(
        branch=branch, product=product, variant=variant
    ).first()


def stock_entry_fingerprint(
    branch, product, variant, entry_type, quantity, reference, note, actor
):
    return {
        "branch_id": branch.pk,
        "product_id": product.pk,
        "variant_id": variant.pk if variant else None,
        "entry_type": entry_type,
        "quantity": quantity,
        "reference": (reference or "").strip(),
        "note": (note or "").strip(),
        "actor_id": actor.pk,
    }


def movement_fingerprint(movement):
    return {
        "branch_id": movement.branch_id,
        "product_id": movement.product_id,
        "variant_id": movement.variant_id,
        "entry_type": movement.entry_type,
        "quantity": movement.quantity_added,
        "reference": (movement.reference or "").strip(),
        "note": (movement.note or "").strip(),
        "actor_id": movement.actor_id,
    }


def replay_or_conflict(movement, expected):
    if movement_fingerprint(movement) != expected:
        raise StockConflict(
            "This retry identifier was already used for a different stock entry."
        )
    return movement


def stock_adjustment_fingerprint(
    branch, product, variant, quantity, reason, reference, note, actor
):
    """Build the replay fingerprint for one signed stock adjustment."""

    return {
        "branch_id": branch.pk,
        "product_id": product.pk,
        "variant_id": variant.pk if variant else None,
        "entry_type": ENTRY_ADJUSTMENT,
        "quantity": quantity,
        "reason": reason,
        "reference": (reference or "").strip(),
        "note": (note or "").strip(),
        "actor_id": actor.pk,
    }


def adjustment_fingerprint(movement):
    return {
        "branch_id": movement.branch_id,
        "product_id": movement.product_id,
        "variant_id": movement.variant_id,
        "entry_type": movement.entry_type,
        "quantity": movement.quantity_added - movement.quantity_removed,
        "reason": movement.adjustment_reason,
        "reference": (movement.reference or "").strip(),
        "note": (movement.note or "").strip(),
        "actor_id": movement.actor_id,
    }


def replay_adjustment_or_conflict(movement, expected):
    if adjustment_fingerprint(movement) != expected:
        raise StockConflict(
            "This retry identifier was already used for a different stock adjustment."
        )
    return movement


def parse_variant_id(value):
    """Return (id, error) for a submitted variant ID; blank means a new row."""
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, "Variant ID must be a positive integer."
    text = str(value).strip()
    if not text:
        return None, None
    if not text.isdigit() or int(text) <= 0:
        return None, "Variant ID must be a positive integer."
    return int(text), None


def variant_reference_labels(variant):
    """Describe reverse relations that would make a variant removal unsafe."""
    labels = []
    for relation in ProductVariant._meta.related_objects:
        accessor = relation.get_accessor_name()
        if not accessor:
            continue
        try:
            related = getattr(variant, accessor)
        except AttributeError:
            continue
        if hasattr(related, "exists") and related.exists():
            labels.append(str(relation.related_model._meta.verbose_name_plural))
    return labels


def variant_reference_error(variant):
    labels = variant_reference_labels(variant)
    if not labels:
        return None
    return (
        f"Variant {variant.sku} is referenced by {', '.join(labels)} "
        "and cannot be removed."
    )


def delete_product_image_if_unreferenced(name, except_product_id=None):
    if not name:
        return
    references = Product.objects.filter(image=name)
    if except_product_id is not None:
        references = references.exclude(pk=except_product_id)
    if references.exists() or ProductImage.objects.filter(image=name).exists():
        return
    try:
        default_storage.delete(name)
    except OSError:
        # Keeping an orphan file is safer than breaking a database reference.
        logger.exception("Unable to delete superseded catalog image %s", name)


class UppercaseTrimmedCharField(serializers.CharField):
    def to_internal_value(self, data):
        return super().to_internal_value(data).upper()


class BranchSerializer(serializers.ModelSerializer):
    code = UppercaseTrimmedCharField(max_length=16)
    invoice_prefix = UppercaseTrimmedCharField(
        max_length=8, required=False, allow_blank=True, default=""
    )
    suggested_invoice_prefix = serializers.SerializerMethodField()

    class Meta:
        model = Branch
        fields = [
            "id",
            "code",
            "name",
            "invoice_prefix",
            "address",
            "phone",
            "is_active",
            "suggested_invoice_prefix",
        ]
        read_only_fields = ["suggested_invoice_prefix"]

    def validate_code(self, value):
        existing = Branch.objects.filter(code=value)
        if self.instance:
            existing = existing.exclude(pk=self.instance.pk)
        if existing.exists():
            raise serializers.ValidationError("A branch with this code already exists.")
        return value

    def validate_invoice_prefix(self, value):
        existing = Branch.objects.filter(invoice_prefix=value)
        if self.instance:
            existing = existing.exclude(pk=self.instance.pk)
        if value and existing.exists():
            raise serializers.ValidationError(
                "This invoice prefix is already assigned to another branch."
            )
        return value

    def get_suggested_invoice_prefix(self, obj):
        """Return the model's name-based prefix suggestion, including collision handling."""
        initial = next(
            (character.upper() for character in obj.name.strip() if character.isalnum()),
            obj.code[:1],
        )
        candidate = initial
        suffix = 2
        branches = Branch.objects.exclude(pk=obj.pk)
        while branches.filter(invoice_prefix=candidate).exists():
            candidate = f"{initial}{suffix}"
            suffix += 1
        return candidate

class ProductSerializer(serializers.ModelSerializer):
    barcode = serializers.CharField(
        max_length=64, required=False, allow_blank=True, allow_null=True
    )
    stock_on_hand = serializers.IntegerField(
        source="stock_total", read_only=True, default=0
    )
    variants = serializers.ListField(
        child=serializers.DictField(), required=False, write_only=True
    )
    saved_variants = serializers.SerializerMethodField()
    remove_image = serializers.BooleanField(write_only=True, required=False)
    image = serializers.ImageField(required=False, allow_null=True)
    images = serializers.ListField(
        child=serializers.FileField(allow_empty_file=False),
        required=False,
        write_only=True,
    )
    gallery = serializers.SerializerMethodField()

    MAX_IMAGE_BYTES = 5 * 1024 * 1024
    IMAGE_FORMATS = {
        "JPEG": ("image/jpeg", {".jpg", ".jpeg"}),
        "PNG": ("image/png", {".png"}),
        "WEBP": ("image/webp", {".webp"}),
    }

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "barcode",
            "name",
            "category",
            "brand",
            "sell_price",
            "gst_rate",
            "image",
            "is_active",
            "stock_on_hand",
            "variants",
            "saved_variants",
            "images",
            "gallery",
            "remove_image",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["saved_variants", "gallery"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Product name is required.")
        return value

    def validate_sku(self, value):
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError("SKU / item code is required.")
        matches = Product.objects.filter(sku__iexact=value)
        variant_matches = ProductVariant.objects.filter(sku__iexact=value)
        if self.instance is not None:
            matches = matches.exclude(pk=self.instance.pk)
            variant_matches = variant_matches.exclude(product=self.instance)
        if matches.exists() or variant_matches.exists():
            raise serializers.ValidationError(
                "A product with this SKU / item code already exists."
            )
        return value

    def validate_barcode(self, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        matches = Product.objects.filter(barcode__iexact=value)
        variant_matches = ProductVariant.objects.filter(barcode__iexact=value)
        if self.instance is not None:
            matches = matches.exclude(pk=self.instance.pk)
            variant_matches = variant_matches.exclude(product=self.instance)
        if matches.exists() or variant_matches.exists():
            raise serializers.ValidationError(
                "A product with this barcode already exists."
            )
        return value

    def validate_image(self, uploaded):
        return self._validate_image_file(uploaded)

    def _validate_image_file(self, uploaded):
        if uploaded is None:
            return uploaded
        if not uploaded.size:
            raise serializers.ValidationError("The selected image file is empty.")
        if uploaded.size > self.MAX_IMAGE_BYTES:
            raise serializers.ValidationError("Images must be 5 MB or smaller.")
        extension = os.path.splitext(uploaded.name)[1].lower()
        try:
            uploaded.seek(0)
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(uploaded) as image:
                    detected = image.format
                    width, height = image.size
                    image.verify()
            if detected not in self.IMAGE_FORMATS:
                raise serializers.ValidationError(
                    "Use a JPEG, PNG, or WebP image."
                )
            mime, extensions = self.IMAGE_FORMATS[detected]
            if extension not in extensions:
                raise serializers.ValidationError(
                    "The image extension does not match its actual format."
                )
            content_type = getattr(uploaded, "content_type", None)
            if content_type and content_type.lower() != mime:
                raise serializers.ValidationError(
                    "The uploaded content type does not match the image format."
                )
            if (
                width <= 0
                or height <= 0
                or width > 10000
                or height > 10000
                or width * height > 40_000_000
            ):
                raise serializers.ValidationError(
                    "Image dimensions must be at most 10,000 × 10,000 pixels and 40 megapixels."
                )
        except serializers.ValidationError:
            raise
        except (
            UnidentifiedImageError,
            OSError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
            ValueError,
        ) as exc:
            raise serializers.ValidationError(
                "This file is not a valid, safely decodable image."
            ) from exc
        finally:
            uploaded.seek(0)
        return uploaded

    def validate_images(self, uploaded_images):
        if not uploaded_images:
            raise serializers.ValidationError(
                "Select at least one image or omit the image list."
            )
        if len(uploaded_images) > 4:
            raise serializers.ValidationError("A product can have at most 4 images.")
        validated = []
        for index, uploaded in enumerate(uploaded_images):
            try:
                validated.append(self._validate_image_file(uploaded))
            except serializers.ValidationError as exc:
                raise serializers.ValidationError(
                    {index: exc.detail}
                ) from exc
        return validated

    def validate_variants(self, rows):
        if not rows:
            if self.instance is None:
                raise serializers.ValidationError(
                    "Add at least one variant when using the multi-variant workflow."
                )
            # On update an explicitly empty list is an intentional removal.
            return []
        seen_ids = set()
        seen_skus = set()
        seen_barcodes = set()
        seen_combinations = set()
        errors = []
        for index, row in enumerate(rows):
            row_errors = {}
            variant_id, id_error = parse_variant_id(row.get("id"))
            if id_error:
                row_errors["id"] = id_error
            elif variant_id is not None:
                if self.instance is None:
                    row_errors["id"] = "New variants cannot include an ID."
                elif variant_id in seen_ids:
                    row_errors["id"] = "This variant ID is duplicated."
                else:
                    existing = ProductVariant.objects.filter(pk=variant_id).first()
                    if existing is None:
                        row_errors["id"] = "This variant no longer exists."
                    elif existing.product_id != self.instance.pk:
                        row_errors["id"] = "This variant belongs to another product."
                    seen_ids.add(variant_id)
            name = str(row.get("name", "")).strip()
            sku = str(row.get("sku", "")).strip().upper()
            barcode = str(row.get("barcode") or "").strip()
            attributes = row.get("attributes", {})
            if not name:
                row_errors["name"] = "Variant name is required."
            if not sku:
                row_errors["sku"] = "Variant SKU / item code is required."
            elif len(sku) > 64:
                row_errors["sku"] = "Variant SKU must be 64 characters or fewer."
            elif sku.casefold() in seen_skus:
                row_errors["sku"] = "This variant SKU is duplicated."
            else:
                product_matches = Product.objects.filter(sku__iexact=sku)
                variant_matches = ProductVariant.objects.filter(sku__iexact=sku)
                if self.instance:
                    product_matches = product_matches.exclude(pk=self.instance.pk)
                    variant_matches = variant_matches.exclude(product=self.instance)
                if (
                    product_matches.exists()
                    or variant_matches.exists()
                    or sku.casefold()
                    == str(self.initial_data.get("sku", "")).strip().casefold()
                ):
                    row_errors["sku"] = "A product or variant already uses this SKU."
            if barcode:
                if len(barcode) > 64:
                    row_errors["barcode"] = "Barcode must be 64 characters or fewer."
                elif barcode.casefold() in seen_barcodes:
                    row_errors["barcode"] = "This variant barcode is duplicated."
                else:
                    product_matches = Product.objects.filter(barcode__iexact=barcode)
                    variant_matches = ProductVariant.objects.filter(
                        barcode__iexact=barcode
                    )
                    if self.instance:
                        product_matches = product_matches.exclude(pk=self.instance.pk)
                        variant_matches = variant_matches.exclude(
                            product=self.instance
                        )
                    if (
                        product_matches.exists()
                        or variant_matches.exists()
                        or barcode.casefold()
                        == str(self.initial_data.get("barcode", "")).strip().casefold()
                    ):
                        row_errors["barcode"] = (
                            "A product or variant already uses this barcode."
                        )
            if not isinstance(attributes, dict) or not attributes:
                row_errors["attributes"] = "Add at least one variant attribute."
                normalized_attributes = {}
            else:
                normalized_attributes = {
                    str(key).strip().lower(): str(value).strip().casefold()
                    for key, value in attributes.items()
                    if str(key).strip() and str(value).strip()
                }
                if not normalized_attributes:
                    row_errors["attributes"] = "Variant attributes cannot be blank."
                elif (
                    len(normalized_attributes) > 8
                    or any(len(key) > 40 or len(value) > 80
                           for key, value in normalized_attributes.items())
                ):
                    row_errors["attributes"] = (
                        "Use up to 8 attributes; attribute names must be at most 40 "
                        "characters and values at most 80."
                    )
            combination = tuple(sorted(normalized_attributes.items()))
            if combination in seen_combinations:
                row_errors["attributes"] = "This option combination is duplicated."
            if len(name) > 120:
                row_errors["name"] = "Variant name must be 120 characters or fewer."
            price = row.get("sell_price")
            gst = row.get("gst_rate")
            for key, value, maximum, label in (
                ("sell_price", price, None, "Selling price"),
                ("gst_rate", gst, 100, "GST rate"),
            ):
                if value in (None, ""):
                    continue
                try:
                    decimal_value = Decimal(str(value))
                    if not decimal_value.is_finite() or decimal_value < 0:
                        raise ValueError
                    if maximum is not None and decimal_value > maximum:
                        raise ValueError
                    if decimal_value.as_tuple().exponent < -2:
                        raise ValueError
                    if key == "sell_price" and decimal_value > Decimal(
                        "9999999999.99"
                    ):
                        raise ValueError
                except (InvalidOperation, ValueError):
                    row_errors[key] = (
                        f"{label} must be a non-negative value with at most two decimal places"
                        + (" and no more than 100." if key == "gst_rate" else ".")
                    )
            seen_skus.add(sku.casefold())
            if barcode:
                seen_barcodes.add(barcode.casefold())
            seen_combinations.add(combination)
            errors.append(row_errors)
        if any(errors):
            raise serializers.ValidationError(errors)
        return rows

    def to_internal_value(self, data):
        if hasattr(data, "getlist"):
            variant_data = data.get("variants")
            normalized = {key: data.get(key) for key in data.keys()}
            image_list = data.getlist("images")
            if image_list:
                normalized["images"] = image_list
            if isinstance(variant_data, str):
                try:
                    normalized["variants"] = json.loads(variant_data)
                except (TypeError, ValueError) as exc:
                    raise serializers.ValidationError(
                        {"variants": "Variants must be a valid JSON array."}
                    ) from exc
            data = normalized
        elif isinstance(data.get("variants"), str):
            try:
                parsed = json.loads(data["variants"])
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(
                    {"variants": "Variants must be a valid JSON array."}
                ) from exc
            data = dict(data)
            data["variants"] = parsed
        return super().to_internal_value(data)

    def get_saved_variants(self, product):
        return ProductVariantSerializer(
            product.variants.all(), many=True, context=self.context
        ).data

    def get_gallery(self, product):
        request = self.context.get("request")
        images = []
        if product.image:
            url = product.image.url
            images.append(
                {
                    "id": None,
                    "url": request.build_absolute_uri(url) if request else url,
                    "alt_text": product.name,
                    "position": 0,
                    "is_primary": True,
                }
            )
        for item in product.gallery_images.all():
            url = item.image.url
            images.append(
                {
                    "id": item.pk,
                    "url": request.build_absolute_uri(url) if request else url,
                    "alt_text": item.alt_text or product.name,
                    "position": item.position,
                    "is_primary": False,
                }
            )
        return images

    def validate_sell_price(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Selling price cannot be negative.")
        return value

    def validate_gst_rate(self, value):
        if value is not None and not (0 <= value <= 100):
            raise serializers.ValidationError("GST rate must be between 0 and 100.")
        return value

    def validate(self, attrs):
        remove_image = attrs.get("remove_image", False)
        if remove_image and (attrs.get("image") or attrs.get("images")):
            raise serializers.ValidationError(
                {"image": "Choose either image replacement or image removal."}
            )
        if attrs.get("image") and attrs.get("images"):
            raise serializers.ValidationError(
                {"images": "Use either the legacy single image field or image gallery."}
            )
        self._validate_identifier_conflicts(attrs)
        self._validate_variant_removals(attrs)
        return attrs

    def _proposed_product_identifiers(self, attrs):
        sku = attrs.get("sku")
        if sku is None and self.instance is not None:
            sku = self.instance.sku
        barcode = attrs.get("barcode", _MISSING)
        if barcode is _MISSING:
            barcode = self.instance.barcode if self.instance is not None else None
        return (
            str(sku or "").strip().upper(),
            str(barcode or "").strip() or None,
        )

    def _validate_identifier_conflicts(self, attrs):
        product_sku, product_barcode = self._proposed_product_identifiers(attrs)
        if "variants" in attrs:
            rows = attrs["variants"]
            row_errors = [{} for _ in rows]
            for index, row in enumerate(rows):
                row_sku = str(row.get("sku", "")).strip().upper()
                row_barcode = str(row.get("barcode") or "").strip() or None
                if product_sku and row_sku == product_sku:
                    row_errors[index]["sku"] = "A variant cannot use the product SKU."
                if (
                    product_barcode
                    and row_barcode
                    and row_barcode.casefold() == product_barcode.casefold()
                ):
                    row_errors[index]["barcode"] = (
                        "A variant cannot use the product barcode."
                    )
            if any(row_errors):
                raise serializers.ValidationError({"variants": row_errors})
        elif self.instance is not None:
            remaining = self.instance.variants.all()
            if product_sku and remaining.filter(sku__iexact=product_sku).exists():
                raise serializers.ValidationError(
                    {"sku": "The product SKU is already used by one of its variants."}
                )
            if (
                product_barcode
                and remaining.filter(barcode__iexact=product_barcode).exists()
            ):
                raise serializers.ValidationError(
                    {
                        "barcode": (
                            "The product barcode is already used by one of its variants."
                        )
                    }
                )

    def _validate_variant_removals(self, attrs):
        if self.instance is None or "variants" not in attrs:
            return
        kept_ids = set()
        for row in attrs["variants"]:
            variant_id, error = parse_variant_id(row.get("id"))
            if variant_id is not None and error is None:
                kept_ids.add(variant_id)
        for variant in self.instance.variants.exclude(pk__in=kept_ids):
            message = variant_reference_error(variant)
            if message:
                raise serializers.ValidationError({"variants": message})

    def _sync_variants(self, product, rows):
        if rows is None:
            return
        planned = []
        kept_ids = []
        for row in rows:
            variant_id, error = parse_variant_id(row.get("id"))
            if error:
                raise serializers.ValidationError({"variants": error})
            values = {
                "name": str(row["name"]).strip(),
                "sku": str(row["sku"]).strip().upper(),
                "attributes": row.get("attributes", {}),
                "sell_price": row.get("sell_price") or None,
                "gst_rate": row.get("gst_rate") or None,
                "is_active": row.get("is_active", True),
            }
            if variant_id is None or "barcode" in row:
                values["barcode"] = clean_barcode(row.get("barcode"))
            if variant_id is not None:
                if not product.variants.filter(pk=variant_id).exists():
                    raise serializers.ValidationError(
                        {"variants": "This variant does not belong to this product."}
                    )
                kept_ids.append(variant_id)
            planned.append((variant_id, values))
        if len(kept_ids) != len(set(kept_ids)):
            raise serializers.ValidationError(
                {"variants": "A variant ID cannot appear more than once."}
            )
        removable = product.variants.exclude(pk__in=kept_ids).select_for_update()
        for variant in removable:
            message = variant_reference_error(variant)
            if message:
                raise serializers.ValidationError({"variants": message})
        # Remove reservations explicitly so SQLite's deferred foreign-key checks
        # never see a registry row pointing at a variant deleted in this request.
        CatalogBarcode.objects.filter(variant__in=removable).delete()
        removable.delete()

        # Temporarily free globally and locally unique identifiers so existing IDs
        # can swap SKUs, barcodes, or option combinations without colliding.
        for variant in ProductVariant.objects.filter(product=product).iterator():
            token = uuid.uuid4().hex
            temporary_barcode = f"__tmp_barcode_{token}"
            ProductVariant.objects.filter(pk=variant.pk).update(
                sku=f"__tmp_sku_{token}",
                barcode=temporary_barcode,
                combination_key=f"__tmp_combination_{token}",
            )
            reserve_barcode(variant, temporary_barcode, kind="variant")
        for variant_id, values in planned:
            if variant_id is None:
                variant = ProductVariant.objects.create(product=product, **values)
                sellable = ProductVariant._meta.get_field("is_active").to_python(
                    variant.is_active
                )
                if sellable:
                    assign_generated_barcode(variant, "variant")
                continue
            variant = ProductVariant.objects.get(pk=variant_id, product=product)
            for field, value in values.items():
                setattr(variant, field, value)
            variant.save()

    def create(self, validated_data):
        rows = validated_data.pop("variants", None)
        gallery = validated_data.pop("images", None)
        validated_data.pop("remove_image", None)
        image = validated_data.get("image")
        saved_image_names = []
        if gallery is not None:
            validated_data["image"] = gallery[0]
        validated_data.setdefault("image", "")
        product = Product(**validated_data)
        try:
            with transaction.atomic():
                product.save()
                if not rows and product.is_active and not clean_barcode(product.barcode):
                    assign_generated_barcode(product, "product")
                if gallery is not None:
                    saved_image_names.append(product.image.name)
                    for position, upload in enumerate(gallery[1:], start=1):
                        item = ProductImage.objects.create(
                            product=product,
                            image=upload,
                            alt_text=product.name,
                            position=position,
                        )
                        saved_image_names.append(item.image.name)
                self._sync_variants(product, rows)
            return product
        except (IntegrityError, OSError) as exc:
            candidate_names = set(saved_image_names)
            if product.image and (image or gallery):
                candidate_names.add(product.image.name)
            for name in candidate_names:
                delete_product_image_if_unreferenced(name)
            if isinstance(exc, IntegrityError):
                raise serializers.ValidationError(
                    {"variants": "A product or variant identifier is already in use."}
                ) from exc
            raise

    def update(self, instance, validated_data):
        rows = validated_data.pop("variants", None)
        gallery = validated_data.pop("images", None)
        remove_image = validated_data.pop("remove_image", False)
        old_image_name = instance.image.name if instance.image else ""
        image = validated_data.get("image")
        new_image_name = ""
        old_gallery_names = [
            item.image.name for item in instance.gallery_images.all() if item.image
        ]
        new_gallery_names = []
        if gallery is not None:
            validated_data["image"] = gallery[0]
            image = gallery[0]
        if remove_image:
            validated_data["image"] = ""
        try:
            with transaction.atomic():
                product = super().update(instance, validated_data)
                if image and product.image:
                    new_image_name = product.image.name
                if gallery is not None:
                    product.gallery_images.all().delete()
                    for position, upload in enumerate(gallery[1:], start=1):
                        item = ProductImage.objects.create(
                            product=product,
                            image=upload,
                            alt_text=product.name,
                            position=position,
                        )
                        new_gallery_names.append(item.image.name)
                    for old_name in [old_image_name, *old_gallery_names]:
                        if old_name and old_name not in {
                            product.image.name,
                            *(entry.image.name for entry in product.gallery_images.all()),
                        }:
                            transaction.on_commit(
                                lambda name=old_name: delete_product_image_if_unreferenced(
                                    name, except_product_id=product.pk
                                )
                            )
                elif remove_image:
                    product.gallery_images.all().delete()
                    for old_name in [old_image_name, *old_gallery_names]:
                        if old_name:
                            transaction.on_commit(
                                lambda name=old_name: delete_product_image_if_unreferenced(
                                    name, except_product_id=product.pk
                                )
                            )
                self._sync_variants(product, rows)
                current_image_name = product.image.name if product.image else ""
                if (
                    gallery is None
                    and not remove_image
                    and old_image_name
                    and old_image_name != current_image_name
                ):
                    transaction.on_commit(
                        lambda: delete_product_image_if_unreferenced(
                            old_image_name, except_product_id=product.pk
                        )
                    )
            return product
        except (IntegrityError, OSError) as exc:
            if image and instance.image and instance.image.name != old_image_name:
                new_image_name = instance.image.name
            for name in set(new_gallery_names + [new_image_name]):
                if name and name != old_image_name:
                    delete_product_image_if_unreferenced(name)
            if isinstance(exc, IntegrityError):
                raise serializers.ValidationError(
                    {"variants": "A product or variant identifier is already in use."}
                ) from exc
            raise


class ProductVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVariant
        fields = [
            "id",
            "name",
            "sku",
            "barcode",
            "attributes",
            "sell_price",
            "gst_rate",
            "is_active",
        ]


class UserSerializer(serializers.ModelSerializer):
    branch = BranchSerializer(read_only=True)
    role_label = serializers.SerializerMethodField()
    can_view_prescriptions = serializers.SerializerMethodField()
    can_record_prescriptions = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "role",
            "role_label",
            "branch",
            "is_staff",
            "is_superuser",
            "can_view_prescriptions",
            "can_record_prescriptions",
        ]

    def get_role_label(self, obj):
        return obj.get_role_display()

    def get_can_view_prescriptions(self, obj):
        return has_explicit_prescription_permission(obj, "view_prescription")

    def get_can_record_prescriptions(self, obj):
        return has_explicit_prescription_permission(obj, "add_prescription")


def customer_match_summary(customer):
    return {
        "id": customer.pk,
        "name": customer.name,
        "phone": customer.phone,
        "originating_branch": customer.originating_branch.code,
    }


class CustomerSerializer(serializers.ModelSerializer):
    originating_branch = BranchSerializer(read_only=True)
    originating_branch_code = serializers.CharField(
        source="originating_branch.code", read_only=True
    )
    branch = serializers.CharField(
        write_only=True, required=False, allow_blank=True
    )
    created_by = serializers.CharField(source="created_by.email", read_only=True)
    updated_by = serializers.CharField(source="updated_by.email", read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = Customer
        fields = [
            "id",
            "name",
            "phone",
            "email",
            "address",
            "originating_branch",
            "originating_branch_code",
            "branch",
            "is_active",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]

    def validate_name(self, value):
        text = str(value or "").strip()
        if len(text) < 2:
            raise serializers.ValidationError("Enter at least two characters.")
        return text

    def validate_phone(self, value):
        digits = normalize_phone_number(value)
        if not 8 <= len(digits) <= 15:
            raise serializers.ValidationError(
                "Enter a phone number with 8 to 15 digits."
            )
        return digits

    def validate_email(self, value):
        return str(value or "").strip().lower()

    def validate_address(self, value):
        return str(value or "").strip()

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        attrs["originating_branch"] = resolve_customer_origin_branch_for_write(
            request.user, attrs.get("branch")
        )
        attrs.pop("branch", None)

        phone = attrs.get("phone")
        if phone is not None:
            matches = Customer.objects.filter(phone=phone)
            if self.instance is not None:
                matches = matches.exclude(pk=self.instance.pk)
            duplicate = matches.select_related("originating_branch").first()
            if duplicate is not None:
                raise DuplicateCustomer(
                    {
                        "detail": "A customer with this phone number already exists.",
                        "match": customer_match_summary(duplicate),
                    }
                )
        return attrs

    def create(self, validated_data):
        actor = self.context["request"].user
        validated_data["created_by"] = actor
        validated_data["updated_by"] = actor
        try:
            return super().create(validated_data)
        except IntegrityError as exc:
            duplicate = Customer.objects.filter(
                phone=validated_data["phone"]
            ).select_related("originating_branch").first()
            detail = {
                "detail": "A customer with this phone number already exists."
            }
            if duplicate is not None:
                detail["match"] = customer_match_summary(duplicate)
            raise DuplicateCustomer(detail) from exc

    def update(self, instance, validated_data):
        # The originating branch is immutable after registration.
        validated_data.pop("originating_branch", None)
        validated_data["updated_by"] = self.context["request"].user
        try:
            return super().update(instance, validated_data)
        except IntegrityError as exc:
            duplicate = Customer.objects.filter(
                phone=validated_data["phone"]
            ).exclude(pk=instance.pk).select_related("originating_branch").first()
            detail = {
                "detail": "A customer with this phone number already exists."
            }
            if duplicate is not None:
                detail["match"] = customer_match_summary(duplicate)
            raise DuplicateCustomer(detail) from exc


class CustomerDuplicateCheckSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)

    def validate_phone(self, value):
        digits = normalize_phone_number(value)
        return digits


class PrescriptionSerializer(serializers.ModelSerializer):
    """Read/write contract for the dedicated prescription endpoints.

    Optical values are deliberately absent from the customer serializers.
    All writes create a new immutable version; corrections point to the prior
    version through ``supersedes``.
    """

    reference = serializers.SerializerMethodField()
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    branch = serializers.CharField(write_only=True, required=False, allow_blank=True)
    branch_code = serializers.CharField(source="branch.code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    supersedes_reference = serializers.SerializerMethodField()
    created_by = serializers.CharField(source="created_by.email", read_only=True)

    customer = serializers.PrimaryKeyRelatedField(queryset=Customer.objects.all())
    source = serializers.ChoiceField(
        choices=Prescription.SOURCE_CHOICES,
        required=False,
        default=Prescription.SOURCE_EXTERNAL,
    )
    supersedes = serializers.PrimaryKeyRelatedField(
        queryset=Prescription.objects.all(),
        required=False,
        allow_null=True,
    )

    od_sph = BlankAsNullDecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    od_cyl = BlankAsNullDecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    od_axis = BlankAsNullIntegerField(
        required=False, allow_null=True, min_value=0, max_value=180
    )
    od_add = BlankAsNullDecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    os_sph = BlankAsNullDecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    os_cyl = BlankAsNullDecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    os_axis = BlankAsNullIntegerField(
        required=False, allow_null=True, min_value=0, max_value=180
    )
    os_add = BlankAsNullDecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    pd = BlankAsNullDecimalField(
        max_digits=5, decimal_places=1, required=False, allow_null=True
    )

    class Meta:
        model = Prescription
        fields = [
            "id",
            "reference",
            "customer",
            "customer_name",
            "branch",
            "branch_code",
            "branch_name",
            "prescription_date",
            "source",
            "od_sph",
            "od_cyl",
            "od_axis",
            "od_add",
            "os_sph",
            "os_cyl",
            "os_axis",
            "os_add",
            "pd",
            "notes",
            "supersedes",
            "supersedes_reference",
            "created_by",
            "created_at",
        ]
        read_only_fields = ["id", "reference", "created_by", "created_at"]

    def get_reference(self, obj):
        return obj.reference

    def get_supersedes_reference(self, obj):
        return obj.supersedes.reference if obj.supersedes_id else None

    def validate_source(self, value):
        if value != Prescription.SOURCE_EXTERNAL:
            raise serializers.ValidationError(
                "Only externally sourced prescriptions are supported in this release."
            )
        return value

    def validate_notes(self, value):
        return str(value or "").strip()

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")

        branch = resolve_prescription_branch_for_write(
            request.user, attrs.get("branch")
        )
        attrs.pop("branch", None)
        attrs["branch"] = branch

        prior = attrs.get("supersedes")
        if prior is not None:
            customer = attrs.get("customer")
            if customer is None and self.instance is not None:
                customer = self.instance.customer
            if customer is None or prior.customer_id != customer.pk:
                raise serializers.ValidationError(
                    {"supersedes": "The prior prescription must belong to this customer."}
                )
            if (
                not request.user.can_view_all_branches
                and prior.branch_id != request.user.branch_id
            ):
                raise serializers.ValidationError(
                    {"supersedes": "The prior prescription is outside your branch scope."}
                )

        quarter_diopter_fields = (
            "od_sph",
            "od_cyl",
            "od_add",
            "os_sph",
            "os_cyl",
            "os_add",
        )
        for field_name in quarter_diopter_fields:
            value = attrs.get(field_name)
            if value is not None and value % Decimal("0.25") != 0:
                raise serializers.ValidationError(
                    {field_name: "Use quarter-diopter increments (0.25)."}
                )

        return attrs

    def create(self, validated_data):
        validated_data["created_by"] = self.context["request"].user
        return super().create(validated_data)


class StockSerializer(serializers.ModelSerializer):
    branch = BranchSerializer(read_only=True)
    product = ProductSerializer(read_only=True)
    variant = ProductVariantSerializer(read_only=True)
    item_label = serializers.SerializerMethodField()
    quantity_in_transit = serializers.SerializerMethodField()

    class Meta:
        model = BranchStock
        fields = [
            "id",
            "branch",
            "product",
            "variant",
            "item_label",
            "quantity_on_hand",
            "quantity_reserved",
            "quantity_available",
            "quantity_in_transit",
            "reorder_level",
            "updated_at",
        ]

    def get_item_label(self, obj):
        return obj.variant.sku if obj.variant_id else obj.product.sku

    def get_quantity_in_transit(self, obj):
        lines = StockTransferLine.objects.filter(
            transfer__source_branch=obj.branch,
            product=obj.product,
            variant=obj.variant,
        ).values_list(
            "quantity_dispatched", "quantity_received", "quantity_discrepancy"
        )
        return sum(
            max(0, dispatched - received - discrepancy)
            for dispatched, received, discrepancy in lines
        )


class StockMovementSerializer(serializers.ModelSerializer):
    branch = BranchSerializer(read_only=True)
    product = ProductSerializer(read_only=True)
    variant = ProductVariantSerializer(read_only=True)
    item = serializers.CharField(source="item_label", read_only=True)
    entry_type_label = serializers.SerializerMethodField()
    quantity_change = serializers.SerializerMethodField()
    actor = serializers.CharField(source="actor.email", read_only=True)
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "branch",
            "product",
            "variant",
            "item",
            "entry_type",
            "entry_type_label",
            "quantity_added",
            "quantity_removed",
            "quantity_change",
            "balance_before",
            "balance_after",
            "adjustment_reason",
            "actor",
            "actor_name",
            "posted_at",
            "reference",
            "note",
            "idempotency_key",
        ]

    def get_entry_type_label(self, obj):
        return obj.get_entry_type_display()

    def get_quantity_change(self, obj):
        return obj.quantity_added - obj.quantity_removed


class StockImportPreviewSerializer(serializers.Serializer):
    """Validate an uploaded workbook into a read-only opening-stock preview."""

    branch = serializers.CharField(required=False, allow_blank=True)
    file = serializers.FileField()
    retry_uuid = serializers.CharField(
        max_length=64, required=False, allow_blank=True, default=""
    )

    def validate_retry_uuid(self, value):
        if not str(value or "").strip():
            return str(uuid.uuid4())
        return validate_retry_uuid(value)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        branch = resolve_stock_branch_for_write(
            request.user, attrs.get("branch")
        )
        raw_rows = parse_workbook(attrs["file"])
        rows = validate_import_rows(branch, raw_rows)
        attrs["branch"] = branch
        attrs["rows"] = rows
        attrs["preview"] = preview_payload(
            branch,
            attrs["retry_uuid"],
            getattr(attrs["file"], "name", "workbook.xlsx"),
            rows,
        )
        return attrs


class StockImportConfirmRowSerializer(serializers.Serializer):
    row_number = PositiveWholeNumberField(min_value=1)
    identifier = serializers.CharField(max_length=64)
    variant_identifier = serializers.CharField(
        max_length=64, required=False, allow_blank=True, default=""
    )
    quantity = PositiveWholeNumberField(min_value=1)

    def validate_identifier(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Enter an item SKU or barcode.")
        return value


class StockImportConfirmSerializer(serializers.Serializer):
    """Revalidate and post previewed rows with one stable retry identifier."""

    branch = serializers.CharField(required=False, allow_blank=True)
    retry_uuid = serializers.CharField(max_length=64)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    rows = StockImportConfirmRowSerializer(many=True)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate_rows(self, value):
        if not value:
            raise serializers.ValidationError("Select at least one item row.")
        return value

    def validate(self, attrs):
        attrs["reference"] = (attrs.get("reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        return attrs

    def create(self, validated_data):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        return post_import_batch(request, validated_data)


class StockImportBatchRowSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    variant = serializers.SerializerMethodField()
    item = serializers.CharField(source="item_label", read_only=True)
    movement_id = serializers.IntegerField(source="stock_movement_id", read_only=True)
    balance_after = serializers.IntegerField(
        source="stock_movement.balance_after", read_only=True
    )

    class Meta:
        model = StockImportBatchRow
        fields = [
            "row_number",
            "identifier",
            "variant_identifier",
            "quantity",
            "product",
            "variant",
            "item",
            "movement_id",
            "balance_after",
        ]

    def get_product(self, obj):
        return {
            "id": obj.product_id,
            "sku": obj.product.sku,
            "name": obj.product.name,
        }

    def get_variant(self, obj):
        if obj.variant_id is None:
            return None
        return {
            "id": obj.variant_id,
            "sku": obj.variant.sku,
            "name": obj.variant.name,
        }


class StockImportBatchSerializer(serializers.ModelSerializer):
    branch = BranchSerializer(read_only=True)
    actor = serializers.CharField(source="actor.email", read_only=True)
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)
    rows = StockImportBatchRowSerializer(many=True, read_only=True)

    class Meta:
        model = StockImportBatch
        fields = [
            "id",
            "retry_uuid",
            "branch",
            "actor",
            "actor_name",
            "reference",
            "note",
            "row_count",
            "fingerprint",
            "created_at",
            "rows",
        ]


class StockTransferLineSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    variant = ProductVariantSerializer(read_only=True)
    item = serializers.CharField(source="item_label", read_only=True)
    quantity_outstanding = serializers.IntegerField(read_only=True)
    has_discrepancy = serializers.BooleanField(read_only=True)

    class Meta:
        model = StockTransferLine
        fields = [
            "id",
            "product",
            "variant",
            "item",
            "quantity_requested",
            "quantity_approved",
            "quantity_dispatched",
            "quantity_received",
            "quantity_discrepancy",
            "quantity_outstanding",
            "has_discrepancy",
        ]


class StockTransferEventSerializer(serializers.ModelSerializer):
    actor = serializers.CharField(source="actor.email", read_only=True)
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)

    class Meta:
        model = StockTransferEvent
        fields = [
            "id",
            "from_status",
            "to_status",
            "action",
            "actor",
            "actor_name",
            "note",
            "reference",
            "details",
            "created_at",
        ]


class StockTransferSerializer(serializers.ModelSerializer):
    source_branch = BranchSerializer(read_only=True)
    destination_branch = BranchSerializer(read_only=True)
    status_label = serializers.SerializerMethodField()
    lines = StockTransferLineSerializer(many=True, read_only=True)
    events = StockTransferEventSerializer(many=True, read_only=True)
    requested_by = serializers.CharField(source="requested_by.email", read_only=True)
    approved_by = serializers.CharField(source="approved_by.email", read_only=True)
    dispatched_by = serializers.CharField(source="dispatched_by.email", read_only=True)
    received_by = serializers.CharField(source="received_by.email", read_only=True)
    cancelled_by = serializers.CharField(source="cancelled_by.email", read_only=True)
    quantity_requested = serializers.IntegerField(read_only=True)
    quantity_approved = serializers.IntegerField(read_only=True)
    quantity_dispatched = serializers.IntegerField(read_only=True)
    quantity_received = serializers.IntegerField(read_only=True)
    quantity_discrepancy = serializers.IntegerField(read_only=True)
    quantity_in_transit = serializers.IntegerField(read_only=True)
    has_discrepancy = serializers.BooleanField(read_only=True)

    class Meta:
        model = StockTransfer
        fields = [
            "id",
            "reference",
            "source_branch",
            "destination_branch",
            "status",
            "status_label",
            "external_reference",
            "note",
            "quantity_requested",
            "quantity_approved",
            "quantity_dispatched",
            "quantity_received",
            "quantity_discrepancy",
            "quantity_in_transit",
            "has_discrepancy",
            "lines",
            "events",
            "requested_by",
            "approved_by",
            "dispatched_by",
            "received_by",
            "cancelled_by",
            "requested_at",
            "approved_at",
            "dispatched_at",
            "received_at",
            "cancelled_at",
            "updated_at",
        ]

    def get_status_label(self, obj):
        return obj.get_status_display()


class StockTransferCreateSerializer(serializers.Serializer):
    source_branch = serializers.CharField(max_length=64)
    destination_branch = serializers.CharField(max_length=64)
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )
    quantity = PositiveWholeNumberField(min_value=1)
    external_reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    retry_uuid = serializers.CharField(max_length=64)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        source, destination = resolve_transfer_branches_for_write(
            request.user, attrs.get("source_branch"), attrs.get("destination_branch")
        )
        attrs["source_branch"] = source
        attrs["destination_branch"] = destination
        attrs["variant"] = validate_stock_item(attrs["product"], attrs.get("variant"))
        attrs["external_reference"] = (attrs.get("external_reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        return attrs


class StockTransferReceiptLineSerializer(serializers.Serializer):
    line = serializers.PrimaryKeyRelatedField(queryset=StockTransferLine.objects.all())
    received_quantity = PositiveWholeNumberField(min_value=0, default=0)
    discrepancy_quantity = PositiveWholeNumberField(min_value=0, default=0)
    note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if (
            attrs.get("received_quantity", 0)
            + attrs.get("discrepancy_quantity", 0)
            < 1
        ):
            raise serializers.ValidationError(
                "Confirm a received or discrepancy quantity greater than zero."
            )
        return attrs


class StockTransferActionSerializer(serializers.Serializer):
    retry_uuid = serializers.CharField(max_length=64)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    quantity_approved = PositiveWholeNumberField(min_value=1, required=False)
    line = serializers.PrimaryKeyRelatedField(
        queryset=StockTransferLine.objects.all(), required=False
    )
    received_quantity = PositiveWholeNumberField(min_value=0, required=False)
    discrepancy_quantity = PositiveWholeNumberField(min_value=0, required=False)
    lines = StockTransferReceiptLineSerializer(many=True, required=False)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        attrs["reference"] = (attrs.get("reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        direct_values = [
            "line",
            "received_quantity",
            "discrepancy_quantity",
        ]
        has_direct = any(field in attrs for field in direct_values)
        if has_direct:
            if "lines" in attrs:
                raise serializers.ValidationError(
                    {"lines": "Use either one line or a lines array, not both."}
                )
            line = attrs.get("line")
            if line is None:
                raise serializers.ValidationError(
                    {"line": "Select the transfer line being received."}
                )
            receipt = {
                "line": line,
                "received_quantity": attrs.get("received_quantity", 0),
                "discrepancy_quantity": attrs.get("discrepancy_quantity", 0),
                "note": attrs.get("note", ""),
            }
            receipt = StockTransferReceiptLineSerializer().validate(receipt)
            attrs["lines"] = [receipt]
            for field in direct_values:
                attrs.pop(field, None)
        return attrs


class StockEntrySerializer(serializers.Serializer):
    """Validate and atomically post one branch stock entry."""

    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )
    entry_type = serializers.ChoiceField(choices=STOCK_ENTRY_TYPE_CHOICES)
    quantity = PositiveWholeNumberField(min_value=1)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    idempotency_key = serializers.CharField(max_length=64)

    def validate_idempotency_key(self, value):
        text = value.strip()
        try:
            parsed = uuid.UUID(text)
        except (ValueError, AttributeError, TypeError) as exc:
            raise serializers.ValidationError(
                "Provide a UUID retry identifier."
            ) from exc
        return str(parsed)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        branch = resolve_stock_branch_for_write(
            request.user, attrs.get("branch")
        )
        variant = validate_stock_item(attrs["product"], attrs.get("variant"))
        attrs["branch"] = branch
        attrs["variant"] = variant
        attrs["reference"] = (attrs.get("reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        return attrs

    def create(self, validated_data):
        branch = validated_data["branch"]
        product = validated_data["product"]
        variant = validated_data["variant"]
        quantity = validated_data["quantity"]
        actor = self.context["request"].user
        key = validated_data["idempotency_key"]
        expected = stock_entry_fingerprint(
            branch,
            product,
            variant,
            validated_data["entry_type"],
            quantity,
            validated_data["reference"],
            validated_data["note"],
            actor,
        )

        with transaction.atomic():
            existing = StockMovement.objects.select_for_update().filter(
                idempotency_key=key
            ).first()
            if existing is not None:
                return replay_or_conflict(existing, expected), True

            for attempt in range(2):
                try:
                    with transaction.atomic():
                        if (
                            validated_data["entry_type"] == ENTRY_OPENING
                            and stock_is_established(branch, product, variant)
                        ):
                            raise serializers.ValidationError(
                                {
                                    "entry_type": (
                                        "Opening Stock is only allowed before stock "
                                        "is established for this branch item. Use "
                                        "Stock Received instead."
                                    )
                                }
                            )
                        stock = locked_stock_row(branch, product, variant)
                        if stock is None:
                            stock = BranchStock.objects.create(
                                branch=branch,
                                product=product,
                                variant=variant,
                                quantity_on_hand=0,
                            )
                            stock = BranchStock.objects.select_for_update().get(
                                pk=stock.pk
                            )
                        balance_before = stock.quantity_on_hand
                        balance = balance_before + quantity
                        stock.quantity_on_hand = balance
                        stock.save(update_fields=["quantity_on_hand", "updated_at"])
                        movement = StockMovement.objects.create(
                            branch=branch,
                            product=product,
                            variant=variant,
                            entry_type=validated_data["entry_type"],
                            quantity_added=quantity,
                            balance_before=balance_before,
                            balance_after=balance,
                            reference=validated_data["reference"],
                            note=validated_data["note"],
                            actor=actor,
                            idempotency_key=key,
                        )
                    return movement, False
                except IntegrityError as exc:
                    existing = StockMovement.objects.select_for_update().filter(
                        idempotency_key=key
                    ).first()
                    if existing is not None:
                        return replay_or_conflict(existing, expected), True
                    if attempt == 0:
                        continue
                    raise serializers.ValidationError(
                        {"detail": "Stock changed concurrently; please retry."}
                    ) from exc


class StockAdjustmentSerializer(serializers.Serializer):
    """Validate and atomically post one signed branch stock adjustment.

    Permission assumptions:
    * Shop Managers may adjust only their assigned, active branch.
    * Super Admin may adjust any active branch but must state it explicitly.
    * Billing Staff and other roles cannot post adjustments.

    Returns and refunds are deliberately excluded from ``reason``; this slice
    only supports damage, count mismatch and correction adjustments.
    """

    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )
    quantity = SignedNonZeroWholeNumberField()
    reason = serializers.ChoiceField(choices=ADJUSTMENT_REASON_CHOICES)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    idempotency_key = serializers.CharField(max_length=64)

    def validate_idempotency_key(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        branch = resolve_stock_branch_for_write(request.user, attrs.get("branch"))
        variant = validate_stock_item(attrs["product"], attrs.get("variant"))
        attrs["branch"] = branch
        attrs["variant"] = variant
        attrs["reference"] = (attrs.get("reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        return attrs

    def create(self, validated_data):
        branch = validated_data["branch"]
        product = validated_data["product"]
        variant = validated_data["variant"]
        quantity = validated_data["quantity"]
        actor = self.context["request"].user
        key = validated_data["idempotency_key"]
        expected = stock_adjustment_fingerprint(
            branch,
            product,
            variant,
            quantity,
            validated_data["reason"],
            validated_data["reference"],
            validated_data["note"],
            actor,
        )

        with transaction.atomic():
            existing = StockMovement.objects.select_for_update().filter(
                idempotency_key=key
            ).first()
            if existing is not None:
                return replay_adjustment_or_conflict(existing, expected), True

            for attempt in range(2):
                try:
                    with transaction.atomic():
                        stock = locked_stock_row(branch, product, variant)
                        if stock is None:
                            stock = BranchStock.objects.create(
                                branch=branch,
                                product=product,
                                variant=variant,
                                quantity_on_hand=0,
                            )
                            stock = BranchStock.objects.select_for_update().get(
                                pk=stock.pk
                            )

                        before = stock.quantity_on_hand
                        after = before + quantity
                        if after < 0:
                            raise serializers.ValidationError(
                                {"quantity": "Adjustment cannot result in negative stock."}
                            )
                        if after < stock.quantity_reserved:
                            raise serializers.ValidationError(
                                {
                                    "quantity": (
                                        "Reduction would bring on-hand stock below "
                                        f"the {stock.quantity_reserved} units already "
                                        "reserved."
                                    )
                                }
                            )

                        stock.quantity_on_hand = after
                        stock.save(update_fields=["quantity_on_hand", "updated_at"])
                        movement = StockMovement.objects.create(
                            branch=branch,
                            product=product,
                            variant=variant,
                            entry_type=ENTRY_ADJUSTMENT,
                            quantity_added=quantity if quantity > 0 else 0,
                            quantity_removed=-quantity if quantity < 0 else 0,
                            balance_before=before,
                            balance_after=after,
                            adjustment_reason=validated_data["reason"],
                            reference=validated_data["reference"],
                            note=validated_data["note"],
                            actor=actor,
                            idempotency_key=key,
                        )
                    return movement, False
                except IntegrityError as exc:
                    existing = StockMovement.objects.select_for_update().filter(
                        idempotency_key=key
                    ).first()
                    if existing is not None:
                        return replay_adjustment_or_conflict(existing, expected), True
                    if attempt == 0:
                        continue
                    raise serializers.ValidationError(
                        {"detail": "Stock changed concurrently; please retry."}
                    ) from exc


class CustomerReturnWriteSerializer(serializers.Serializer):
    """Validate one return against a finalized invoice line.

    The selling branch is always taken from the invoice. A submitted branch is
    only an explicit confirmation and can never move the return elsewhere.
    Server-side eligibility and remaining quantities are rechecked under a row
    lock by ``create_customer_return`` before anything is written.
    """

    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    line = serializers.PrimaryKeyRelatedField(queryset=PosInvoiceLine.objects.all())
    quantity = PositiveWholeNumberField(min_value=1)
    reason = serializers.ChoiceField(choices=RETURN_REASON_CHOICES)
    condition = serializers.ChoiceField(choices=RETURN_CONDITION_CHOICES)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    retry_uuid = serializers.UUIDField()

    def validate(self, attrs):
        request = self.context.get("request")
        invoice = self.context.get("invoice")
        if request is None or invoice is None:
            raise serializers.ValidationError("Invoice request context is required.")
        if invoice.status == PosInvoice.STATUS_CANCELLED:
            raise serializers.ValidationError(
                {"invoice": "A cancelled invoice cannot accept a new stock return."}
            )

        invoice_line = attrs["line"]
        if invoice_line.invoice_id != invoice.pk:
            raise serializers.ValidationError(
                {"line": "Select a line from this invoice."}
            )

        branch = resolve_invoice_branch_for_write(
            request.user, invoice, attrs.get("branch")
        )
        state = line_return_state(invoice_line)
        if not state["eligible"]:
            raise serializers.ValidationError({"line": state["eligibility_reason"]})
        if attrs["quantity"] > state["returnable_quantity"]:
            raise serializers.ValidationError(
                {
                    "quantity": (
                        f"Only {state['returnable_quantity']} of "
                        f"{state['sold_quantity']} units remain eligible to return."
                    )
                }
            )

        attrs["invoice_line"] = attrs.pop("line")
        attrs["branch"] = branch
        attrs["reference"] = (attrs.get("reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        return attrs


class CustomerReturnSerializer(serializers.ModelSerializer):
    invoice = serializers.IntegerField(source="invoice_id", read_only=True)
    invoice_number = serializers.CharField(source="invoice.invoice_number", read_only=True)
    line = serializers.IntegerField(source="invoice_line_id", read_only=True)
    line_number = serializers.IntegerField(source="invoice_line.line_number", read_only=True)
    product_name = serializers.CharField(source="invoice_line.product_name", read_only=True)
    variant_name = serializers.CharField(source="invoice_line.variant_name", read_only=True)
    item = serializers.CharField(source="invoice_line.sku", read_only=True)
    branch = BranchSerializer(read_only=True)
    product = ProductSerializer(read_only=True)
    variant = ProductVariantSerializer(read_only=True)
    actor = serializers.CharField(source="actor.email", read_only=True)
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)
    stock_movement = serializers.IntegerField(
        source="stock_movement_id", read_only=True, allow_null=True
    )

    class Meta:
        model = CustomerReturn
        fields = [
            "id",
            "invoice",
            "invoice_number",
            "line",
            "line_number",
            "product_name",
            "variant_name",
            "item",
            "branch",
            "product",
            "variant",
            "actor",
            "actor_name",
            "quantity",
            "reason",
            "condition",
            "reference",
            "note",
            "stock_movement",
            "created_at",
        ]


def validate_pos_sale_item(product, variant):
    """Return item-level sale issues without attributing legacy stock to variants."""
    issues = []
    if not product.is_active:
        issues.append("This product is inactive and cannot be sold.")
    if product.variants.exists():
        if variant is None:
            issues.append("Select the exact variant for this product.")
        else:
            if variant.product_id != product.pk:
                issues.append("This variant does not belong to the selected product.")
            if not variant.is_active:
                issues.append("This variant is inactive and cannot be sold.")
    elif variant is not None:
        issues.append("This product has no variants; omit the variant.")
    return issues


def prescription_snapshot(prescription):
    """Freeze the exact optical version attached to a fulfillment line."""
    if prescription is None:
        return {}
    return {
        "id": prescription.pk,
        "reference": prescription.reference,
        "prescription_date": prescription.prescription_date.isoformat(),
        "source": prescription.source,
        "notes": prescription.notes,
        "od_sph": str(prescription.od_sph) if prescription.od_sph is not None else None,
        "od_cyl": str(prescription.od_cyl) if prescription.od_cyl is not None else None,
        "od_axis": prescription.od_axis,
        "od_add": str(prescription.od_add) if prescription.od_add is not None else None,
        "os_sph": str(prescription.os_sph) if prescription.os_sph is not None else None,
        "os_cyl": str(prescription.os_cyl) if prescription.os_cyl is not None else None,
        "os_axis": prescription.os_axis,
        "os_add": str(prescription.os_add) if prescription.os_add is not None else None,
        "pd": str(prescription.pd) if prescription.pd is not None else None,
        "supersedes_id": prescription.supersedes_id,
        "supersedes_reference": (
            prescription.supersedes.reference
            if prescription.supersedes_id
            else None
        ),
    }


def external_prescription_issues(request, branch, customer, prescription):
    """Validate clinical access and customer/branch match for a lens line."""
    issues = []
    if prescription is None:
        issues.append("Attach the saved external prescription for this line.")
        return issues
    if prescription.source != Prescription.SOURCE_EXTERNAL:
        issues.append("Only a saved external prescription can be linked to sourcing.")
    if customer is None:
        issues.append("Select a customer before linking a prescription.")
    elif prescription.customer_id != customer.pk:
        issues.append("The selected prescription belongs to another customer.")
    if prescription.branch_id != branch.pk:
        raise PermissionDenied("Prescriptions are scoped to their recording branch.")
    if not has_explicit_prescription_permission(request.user, "view_prescription"):
        raise PermissionDenied("You are not authorized to link prescriptions.")
    return issues


class PosQuoteLineSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )
    promotion = serializers.PrimaryKeyRelatedField(
        queryset=Promotion.objects.all(), required=False, allow_null=True
    )
    quantity = PositiveWholeNumberField(min_value=1)
    fulfillment = serializers.ChoiceField(
        choices=FULFILLMENT_CHOICES, required=False, default=FULFILLMENT_IN_STOCK
    )
    prescription = serializers.PrimaryKeyRelatedField(
        queryset=Prescription.objects.all(), required=False, allow_null=True
    )
    lab_or_supplier = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    expected_date = serializers.DateField(required=False, allow_null=True)


class PosQuoteSerializer(serializers.Serializer):
    """Read-only quote using the same configured GST and rounding rules as sales."""

    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    customer = serializers.PrimaryKeyRelatedField(
        queryset=Customer.objects.all(), required=False, allow_null=True
    )
    lines = PosQuoteLineSerializer(many=True)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")

        branch = resolve_stock_branch_for_write(
            request.user, attrs.get("branch")
        )
        attrs["branch"] = branch

        lines = attrs.get("lines") or []
        if not lines:
            raise serializers.ValidationError(
                {"lines": "Add at least one item to the cart."}
            )

        grouped = {}
        order = []
        for line in lines:
            product = line["product"]
            variant = line.get("variant")
            promotion = line.get("promotion")
            prescription = line.get("prescription")
            fulfillment = line.get("fulfillment", FULFILLMENT_IN_STOCK)
            lab_or_supplier = (line.get("lab_or_supplier") or "").strip()
            expected_date = line.get("expected_date")
            key = (
                product.pk,
                variant.pk if variant is not None else None,
                promotion.pk if promotion is not None else 0,
                fulfillment,
                prescription.pk if prescription is not None else None,
                lab_or_supplier,
                expected_date.isoformat() if expected_date else "",
            )
            if key not in grouped:
                grouped[key] = {
                    "product": product,
                    "variant": variant,
                    "promotion": promotion,
                    "quantity": 0,
                    "fulfillment": fulfillment,
                    "prescription": prescription,
                    "lab_or_supplier": lab_or_supplier,
                    "expected_date": expected_date,
                }
                order.append(key)
            grouped[key]["quantity"] += line["quantity"]

        product_ids = [
            entry["product"].pk
            for entry in grouped.values()
            if entry["fulfillment"] == FULFILLMENT_IN_STOCK
        ]
        stock_rows = BranchStock.objects.filter(
            branch=branch, product_id__in=product_ids
        ).values_list(
            "product_id", "variant_id", "quantity_on_hand", "quantity_reserved"
        )
        stock_map = {
            (product_id, variant_id): max(0, on_hand - reserved)
            for product_id, variant_id, on_hand, reserved in stock_rows
        }

        quote_lines = []
        blocking_issues = []
        for position, key in enumerate(order, start=1):
            entry = grouped[key]
            product = entry["product"]
            variant = entry["variant"]
            promotion = entry["promotion"]
            quantity = entry["quantity"]
            prescription = entry["prescription"]
            fulfillment = entry["fulfillment"]
            expected_date = entry["expected_date"]
            issues = validate_pos_sale_item(product, variant)
            promotion_issue = None
            if promotion is not None:
                promotion_issue = promotion_eligibility_issue(
                    promotion, product, variant, branch
                )
                if promotion_issue:
                    issues.append(
                        f"Promotion '{promotion.name}' is not eligible: {promotion_issue}"
                    )

            available = 0
            needs_sourcing = fulfillment == FULFILLMENT_EXTERNAL
            if needs_sourcing:
                issues.extend(
                    external_prescription_issues(
                        request, branch, attrs.get("customer"), prescription
                    )
                )
            elif not issues:
                available = stock_map.get(
                    (product.pk, variant.pk if variant is not None else None), 0
                )
                if available < quantity:
                    issues.append(
                        f"Only {available} available at {branch.code}; "
                        f"{quantity} requested."
                    )

            price = (
                variant.sell_price
                if variant is not None and variant.sell_price is not None
                else product.sell_price
            )
            gst_rate = (
                variant.gst_rate
                if variant is not None and variant.gst_rate is not None
                else product.gst_rate
            )
            line_subtotal = (price * quantity).quantize(Decimal("0.01"))

            for message in issues:
                blocking_issues.append(
                    {
                        "line": position,
                        "sku": (variant.sku if variant is not None else product.sku),
                        "message": message,
                    }
                )

            quote_lines.append(
                {
                    "line": position,
                    "product": product.pk,
                    "variant": variant.pk if variant is not None else None,
                    "name": product.name,
                    "variant_name": variant.name if variant is not None else None,
                    "promotion": promotion.pk if promotion is not None else None,
                    "promotion_name": promotion.name if promotion is not None else None,
                    "discount_percent": (
                        str(promotion.discount_percent)
                        if promotion is not None and not promotion_issue
                        else "0.00"
                    ),
                    "promotion_issue": promotion_issue,
                    "sku": variant.sku if variant is not None else product.sku,
                    "barcode": variant.barcode if variant is not None else product.barcode,
                    "quantity": quantity,
                    "fulfillment": fulfillment,
                    "needs_sourcing": needs_sourcing,
                    "prescription": prescription.pk if prescription is not None else None,
                    "prescription_reference": (
                        prescription.reference if prescription is not None else None
                    ),
                    "lab_or_supplier": entry["lab_or_supplier"],
                    "expected_date": expected_date.isoformat() if expected_date else None,
                    "available_quantity": available,
                    "sufficient": not issues,
                    "unit_price": str(price.quantize(Decimal("0.01"))),
                    "price_source": (
                        "variant" if variant is not None and variant.sell_price is not None
                        else "product"
                    ),
                    "gst_rate": str(gst_rate),
                    "line_subtotal": str(line_subtotal),
                    "issues": issues,
                }
            )

        subtotal = sum(
            (Decimal(line["line_subtotal"]) for line in quote_lines), Decimal("0.00")
        ).quantize(Decimal("0.01"))
        rules = pos_rules()
        calculated_lines = []
        if rules.get("gst_price_basis") in {"inclusive", "exclusive"}:
            for line in quote_lines:
                calculated = calculate_line(
                    line["unit_price"],
                    line["gst_rate"],
                    line["quantity"],
                    rules,
                    discount_percent=line["discount_percent"],
                )
                if calculated is None:
                    calculated_lines = []
                    break
                line.update({key: str(value) for key, value in calculated.items()})
                calculated_lines.append(calculated)
        totals = calculate_totals(calculated_lines, rules) if calculated_lines else None
        customer = attrs.get("customer")
        unresolved_rules = missing_pos_rules(rules)
        discount_total = sum(
            (Decimal(line.get("discount_amount", "0.00")) for line in quote_lines),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"))
        eligible_offers = [
            serialize_eligible_promotion(promotion)
            for promotion in eligible_promotions(branch)
        ]

        attrs["quote"] = {
            "type": "read_only_checkout_quote",
            "branch": BranchSerializer(branch).data,
            "customer": (
                customer_match_summary(customer) if customer is not None else None
            ),
            "actor": request.user.email,
            "status": "blocked" if blocking_issues else "ready_for_review",
            "lines": quote_lines,
            "subtotal": str(subtotal),
            "discount": str(discount_total),
            "eligible_offers": eligible_offers,
            "gst_price_basis": rules.get("gst_price_basis"),
            "taxable_subtotal": (
                str(totals["taxable_subtotal"]) if totals is not None else None
            ),
            "gst_amount": str(totals["gst_amount"]) if totals is not None else None,
            "round_off": str(totals["round_off"]) if totals is not None else None,
            "final_payable": str(totals["total"]) if totals is not None else None,
            "final_payable_status": (
                "ready_for_finalization"
                if totals is not None and finalization_ready(rules)
                else "pending_business_rules"
            ),
            "finalization_enabled": finalization_ready(rules),
            "payment_methods": rules.get("payment_methods") or [],
            "payment_reference_required": rules.get(
                "payment_reference_required"
            )
            or [],
            "blocking_issues": blocking_issues,
            "unresolved_rules": unresolved_rules,
            "notes": [
                "Prices are the current shared catalog prices; no client totals were accepted.",
                "No invoice, payment or stock movement is created by a quote.",
                "Legacy product-level stock is never assigned to a variant.",
            ],
        }
        return attrs


class PosSaleLineSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )
    promotion = serializers.PrimaryKeyRelatedField(
        queryset=Promotion.objects.all(), required=False, allow_null=True
    )
    quantity = PositiveWholeNumberField(min_value=1)
    fulfillment = serializers.ChoiceField(
        choices=FULFILLMENT_CHOICES, required=False, default=FULFILLMENT_IN_STOCK
    )
    prescription = serializers.PrimaryKeyRelatedField(
        queryset=Prescription.objects.all(), required=False, allow_null=True
    )
    lab_or_supplier = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    expected_date = serializers.DateField(required=False, allow_null=True)


class PosPaymentTenderSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=PosPayment.METHOD_CHOICES)
    amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )


class PosFinalizeSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    customer = serializers.PrimaryKeyRelatedField(queryset=Customer.objects.all())
    sales_executive = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True)
    )
    lines = PosSaleLineSerializer(many=True)
    payments = PosPaymentTenderSerializer(many=True, required=False)
    # Legacy single-tender request remains accepted as one full payment.
    payment_method = serializers.ChoiceField(
        choices=PosPayment.METHOD_CHOICES, required=False
    )
    payment_reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    retry_uuid = serializers.UUIDField()

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        branch = resolve_stock_branch_for_write(request.user, attrs.get("branch"))
        executive = attrs["sales_executive"]
        if executive.role not in {"staff", "manager"} or executive.branch_id != branch.pk:
            raise serializers.ValidationError(
                {
                    "sales_executive": (
                        "Select an active sales executive assigned to the selling branch."
                    )
                }
            )
        if not attrs["customer"].is_active:
            raise serializers.ValidationError({"customer": "Select an active customer."})
        if not attrs["lines"]:
            raise serializers.ValidationError({"lines": "Add at least one item."})
        for index, line in enumerate(attrs["lines"], start=1):
            promotion = line.get("promotion")
            if promotion is not None:
                issue = promotion_eligibility_issue(
                    promotion, line["product"], line.get("variant"), branch
                )
                if issue:
                    raise serializers.ValidationError(
                        {
                            "lines": [
                                f"Line {index}: promotion '{promotion.name}' is not eligible: {issue}"
                            ]
                        }
                    )
            prescription = line.get("prescription")
            fulfillment = line.get("fulfillment", FULFILLMENT_IN_STOCK)
            if fulfillment == FULFILLMENT_EXTERNAL:
                issues = external_prescription_issues(
                    request, branch, attrs["customer"], prescription
                )
                if issues:
                    raise serializers.ValidationError(
                        {"lines": [f"Line {index}: {issue}" for issue in issues]}
                    )
                line["prescription_snapshot"] = prescription_snapshot(prescription)
                line["lab_or_supplier"] = (line.get("lab_or_supplier") or "").strip()
            elif prescription is not None:
                raise serializers.ValidationError(
                    {
                        "lines": [
                            f"Line {index}: A prescription can only be attached to an externally sourced line."
                        ]
                    }
                )
        if not attrs.get("payments"):
            if attrs.get("payment_method"):
                attrs["payments"] = [
                    {
                        "method": attrs.pop("payment_method"),
                        "amount": None,
                        "reference": attrs.pop("payment_reference", "").strip(),
                    }
                ]
            else:
                raise serializers.ValidationError(
                    {"payments": "Provide at least one payment tender."}
                )
        elif not attrs["payments"]:
            raise serializers.ValidationError(
                {"payments": "Provide at least one payment tender."}
            )
        for payment in attrs["payments"]:
            payment["reference"] = payment.get("reference", "").strip()
        attrs.pop("payment_reference", None)
        attrs["branch"] = branch
        return attrs


class PosBalanceCollectionSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    payments = PosPaymentTenderSerializer(many=True)
    retry_uuid = serializers.UUIDField()

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        if not attrs["payments"]:
            raise serializers.ValidationError(
                {"payments": "Provide at least one payment tender."}
            )
        for payment in attrs["payments"]:
            payment["reference"] = payment.get("reference", "").strip()
        attrs["branch"] = resolve_stock_branch_for_write(
            request.user, attrs.get("branch")
        )
        return attrs


class PosRefundTenderSerializer(serializers.Serializer):
    """One explicit refund tender against an original payment tender mode."""

    payment = serializers.PrimaryKeyRelatedField(
        queryset=PosPayment.objects.all(), required=False, allow_null=True
    )
    method = serializers.ChoiceField(
        choices=[
            choice
            for choice in REFUND_METHOD_CHOICES
            if choice[0] != REFUND_METHOD_SPLIT
        ]
    )
    amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )


class PosRefundCreateSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    tenders = PosRefundTenderSerializer(many=True)
    reason = serializers.ChoiceField(
        choices=REFUND_REASON_CHOICES, default=REFUND_REASON_CHOICES[0][0]
    )
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    retry_uuid = serializers.UUIDField()

    def validate(self, attrs):
        request = self.context.get("request")
        invoice = self.context.get("invoice")
        if request is None or invoice is None:
            raise serializers.ValidationError("Invoice request context is required.")
        if not attrs["tenders"]:
            raise serializers.ValidationError(
                {"tenders": "Provide at least one refund tender."}
            )

        branch = resolve_invoice_branch_for_write(
            request.user, invoice, attrs.get("branch")
        )
        if (
            invoice.status == PosInvoice.STATUS_CANCELLED
            and "reason" not in self.initial_data
        ):
            attrs["reason"] = REFUND_REASON_INVOICE_CANCELLATION

        amount = sum((tender["amount"] for tender in attrs["tenders"]), Decimal("0.00"))
        available = remaining_refundable(invoice)
        if amount > available:
            raise serializers.ValidationError(
                {
                    "tenders": (
                        f"Refund cannot exceed the remaining refundable amount of "
                        f"{available}."
                    )
                }
            )

        method_limits = remaining_refundable_by_method(invoice)
        requested_by_method = {}
        for tender in attrs["tenders"]:
            tender["reference"] = tender.get("reference", "").strip()
            if tender["method"] != PosPayment.METHOD_CASH and not tender["reference"]:
                raise serializers.ValidationError(
                    {
                        "tenders": (
                            f"A reference is required for {tender['method']} refunds."
                        )
                    }
                )
            payment = tender.get("payment")
            if payment is not None and payment.invoice_id != invoice.pk:
                raise serializers.ValidationError(
                    {"tenders": "Select a payment from this invoice."}
                )
            if payment is not None and payment.method != tender["method"]:
                raise serializers.ValidationError(
                    {"tenders": "The selected payment does not match this refund mode."}
                )
            if tender["method"] not in method_limits:
                raise serializers.ValidationError(
                    {
                        "tenders": (
                            f"{tender['method']} was not one of the original payment "
                            "tender modes."
                        )
                    }
                )
            requested_by_method[tender["method"]] = (
                requested_by_method.get(tender["method"], Decimal("0.00"))
                + tender["amount"]
            )

        for method, requested in requested_by_method.items():
            if requested > method_limits[method]:
                raise serializers.ValidationError(
                    {
                        "tenders": (
                            f"Refund by {method} cannot exceed the remaining "
                            f"{method_limits[method]} for that original tender."
                        )
                    }
                )

        attrs["branch"] = branch
        attrs["reference"] = attrs.get("reference", "").strip()
        attrs["note"] = attrs.get("note", "").strip()
        return attrs


class PosInvoiceCancelSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    reason = serializers.ChoiceField(
        choices=CANCELLATION_REASON_CHOICES,
        default=CANCELLATION_REASON_CHOICES[0][0],
    )
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    retry_uuid = serializers.UUIDField()

    def validate(self, attrs):
        request = self.context.get("request")
        invoice = self.context.get("invoice")
        if request is None or invoice is None:
            raise serializers.ValidationError("Invoice request context is required.")
        attrs["branch"] = resolve_invoice_branch_for_write(
            request.user, invoice, attrs.get("branch")
        )
        attrs["reference"] = attrs.get("reference", "").strip()
        attrs["note"] = attrs.get("note", "").strip()
        return attrs


class PosRefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = PosRefund
        fields = [
            "id",
            "batch",
            "invoice",
            "payment",
            "method",
            "amount",
            "reference",
            "refunded_at",
        ]


class PosRefundBatchSerializer(serializers.ModelSerializer):
    refunds = PosRefundSerializer(many=True, read_only=True)

    class Meta:
        model = PosRefundBatch
        fields = [
            "id",
            "invoice",
            "branch",
            "cancellation",
            "method",
            "amount",
            "reason",
            "reference",
            "note",
            "original_payment_snapshot",
            "split_tender_policy",
            "retry_uuid",
            "refunded_at",
            "refunds",
        ]


class InvoiceCancellationSerializer(serializers.ModelSerializer):
    refund = PosRefundBatchSerializer(read_only=True)

    class Meta:
        model = InvoiceCancellation
        fields = [
            "id",
            "invoice",
            "branch",
            "actor",
            "reason",
            "reference",
            "note",
            "retry_uuid",
            "cancelled_at",
            "payment_snapshot",
            "outstanding_at_cancellation",
            "stock_reversal_summary",
            "refund",
        ]


class PendingSourcingSerializer(serializers.ModelSerializer):
    item_name = serializers.SerializerMethodField()

    class Meta:
        model = PendingSourcing
        fields = [
            "id",
            "lab_or_supplier",
            "requested_date",
            "expected_date",
            "status",
            "received_at",
            "received_quantity",
            "stock_movement",
            "item_name",
            "created_at",
            "updated_at",
        ]

    def get_item_name(self, obj):
        item = obj.order_line
        return (
            item.variant.name
            if item.variant_id
            else item.product.name
        )


class OrderStatusEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)

    class Meta:
        model = OrderStatusEvent
        fields = [
            "id",
            "from_status",
            "to_status",
            "action",
            "actor",
            "actor_name",
            "note",
            "reference",
            "created_at",
        ]


class OrderLineSerializer(serializers.ModelSerializer):
    prescription_reference = serializers.SerializerMethodField()
    prescription_snapshot = serializers.SerializerMethodField()
    sourcing = serializers.SerializerMethodField()

    class Meta:
        model = OrderLine
        fields = [
            "id",
            "invoice_line",
            "line_number",
            "product",
            "variant",
            "quantity",
            "fulfillment",
            "prescription",
            "prescription_reference",
            "prescription_snapshot",
            "lab_or_supplier",
            "requested_date",
            "expected_date",
            "stock_deducted",
            "sourced_stock_posted",
            "sourcing",
        ]

    def get_prescription_reference(self, obj):
        return obj.prescription.reference if obj.prescription_id else None

    def get_prescription_snapshot(self, obj):
        request = self.context.get("request")
        if request is None or not has_explicit_prescription_permission(
            request.user, "view_prescription"
        ):
            return None
        return obj.prescription_snapshot

    def get_sourcing(self, obj):
        sourcing = getattr(obj, "sourcing", None)
        if sourcing is None:
            return None
        return PendingSourcingSerializer(sourcing).data


class OrderSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.invoice_number", read_only=True)
    invoice_total = serializers.DecimalField(
        source="invoice.total", max_digits=14, decimal_places=2, read_only=True
    )
    invoice_paid = serializers.DecimalField(
        source="invoice.paid", max_digits=14, decimal_places=2, read_only=True
    )
    invoice_balance = serializers.SerializerMethodField()
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    branch_code = serializers.CharField(source="branch.code", read_only=True)
    elapsed_days = serializers.SerializerMethodField()
    lines = OrderLineSerializer(many=True, read_only=True)
    events = OrderStatusEventSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "branch",
            "branch_code",
            "invoice",
            "invoice_number",
            "invoice_total",
            "invoice_paid",
            "invoice_balance",
            "customer",
            "customer_name",
            "sales_executive",
            "created_by",
            "status",
            "requested_at",
            "expected_date",
            "sent_to_lab_at",
            "received_at",
            "fitting_at",
            "ready_at",
            "delivered_at",
            "updated_at",
            "elapsed_days",
            "lines",
            "events",
        ]

    def get_invoice_balance(self, obj):
        return str(obj.invoice.total - obj.invoice.paid)

    def get_elapsed_days(self, obj):
        from django.utils import timezone

        end = obj.delivered_at or timezone.now()
        return max((end - obj.requested_at).days, 0)


class OrderActionSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    status = serializers.ChoiceField(
        choices=ORDER_STATUS_CHOICES, required=False
    )
    lab_or_supplier = serializers.CharField(
        max_length=120, required=False, allow_blank=True
    )
    expected_date = serializers.DateField(required=False, allow_null=True)
    received_quantity = PositiveWholeNumberField(min_value=1, required=False)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    payments = PosPaymentTenderSerializer(many=True, required=False)
    retry_uuid = serializers.UUIDField()


class OpticoTokenObtainPairSerializer(TokenObtainPairSerializer):
    """JWT login that also returns the authenticated user's branch context."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["email"] = user.email
        token["role"] = user.role
        token["branch_id"] = str(user.branch_id) if user.branch_id else None
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = UserSerializer(self.user).data
        return data


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = [
            "id",
            "code",
            "name",
            "gstin",
            "phone",
            "email",
            "address",
            "is_active",
        ]


class VendorBillLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    variant_name = serializers.SerializerMethodField()
    item_label = serializers.ReadOnlyField()
    line_total = serializers.ReadOnlyField()
    received = serializers.SerializerMethodField()
    returned_quantity = serializers.SerializerMethodField()
    returnable_quantity = serializers.SerializerMethodField()

    class Meta:
        model = VendorBillLine
        fields = [
            "id",
            "line_number",
            "product",
            "product_name",
            "variant",
            "variant_name",
            "item_label",
            "quantity",
            "unit_cost",
            "line_total",
            "stock_movement",
            "received",
            "returned_quantity",
            "returnable_quantity",
        ]

    def get_variant_name(self, obj):
        return obj.variant.name if obj.variant_id else ""

    def get_received(self, obj):
        return bool(obj.stock_movement_id)

    def get_returned_quantity(self, obj):
        return obj.supplier_return_lines.aggregate(total=Sum("quantity"))["total"] or 0

    def get_returnable_quantity(self, obj):
        if not obj.stock_movement_id:
            return 0
        returned = self.get_returned_quantity(obj)
        return max(0, obj.quantity - returned)


class VendorBillPaymentSerializer(serializers.ModelSerializer):
    recorded_by_email = serializers.EmailField(
        source="recorded_by.email", read_only=True
    )

    class Meta:
        model = VendorBillPayment
        fields = [
            "id",
            "amount",
            "method",
            "reference",
            "paid_at",
            "recorded_by",
            "recorded_by_email",
            "retry_uuid",
        ]


class SupplierReturnLineSerializer(serializers.ModelSerializer):
    line_number = serializers.IntegerField(source="bill_line.line_number", read_only=True)
    item_label = serializers.CharField(source="bill_line.item_label", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    variant_name = serializers.SerializerMethodField()
    unit_cost = serializers.SerializerMethodField()
    credit_amount = serializers.SerializerMethodField()

    class Meta:
        model = SupplierReturnLine
        fields = [
            "id",
            "bill_line",
            "line_number",
            "item_label",
            "product",
            "product_name",
            "variant",
            "variant_name",
            "quantity",
            "unit_cost",
            "credit_amount",
            "stock_movement",
        ]

    def get_variant_name(self, obj):
        return obj.variant.name if obj.variant_id else ""

    def get_unit_cost(self, obj):
        return f"{obj.bill_line.unit_cost:.2f}"

    def get_credit_amount(self, obj):
        return f"{(Decimal(obj.quantity) * obj.bill_line.unit_cost):.2f}"


class SupplierReturnCreditSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)
    credit_amount = serializers.SerializerMethodField()
    applied_amount = serializers.SerializerMethodField()
    unapplied_amount = serializers.SerializerMethodField()

    class Meta:
        model = SupplierReturnCredit
        fields = [
            "id",
            "return_batch",
            "bill",
            "branch",
            "credit_amount",
            "applied_amount",
            "unapplied_amount",
            "payment",
            "reference",
            "retry_uuid",
            "confirmed_at",
            "actor",
            "actor_email",
        ]

    def get_credit_amount(self, obj):
        return f"{obj.credit_amount:.2f}"

    def get_applied_amount(self, obj):
        return f"{obj.applied_amount:.2f}"

    def get_unapplied_amount(self, obj):
        return f"{obj.unapplied_amount:.2f}"


class SupplierReturnSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)
    credit_amount = serializers.SerializerMethodField()
    credit_status = serializers.SerializerMethodField()
    pending_credit_amount = serializers.SerializerMethodField()
    lines = SupplierReturnLineSerializer(many=True, read_only=True)
    credit = SupplierReturnCreditSerializer(read_only=True)

    class Meta:
        model = SupplierReturnBatch
        fields = [
            "id",
            "bill",
            "branch",
            "return_number",
            "reason",
            "reference",
            "note",
            "actor",
            "actor_email",
            "created_at",
            "retry_uuid",
            "credit_amount",
            "credit_status",
            "pending_credit_amount",
            "lines",
            "credit",
        ]

    def get_credit_amount(self, obj):
        return f"{obj.credit_amount:.2f}"

    def get_credit_status(self, obj):
        return "confirmed" if hasattr(obj, "credit") else "pending"

    def get_pending_credit_amount(self, obj):
        if hasattr(obj, "credit"):
            return "0.00"
        return f"{obj.credit_amount:.2f}"


class VendorBillSerializer(serializers.ModelSerializer):
    branch_code = serializers.CharField(source="branch.code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    supplier_code = serializers.CharField(source="supplier.code", read_only=True)
    paid_amount = serializers.SerializerMethodField()
    outstanding_amount = serializers.SerializerMethodField()
    item_count = serializers.SerializerMethodField()
    received = serializers.SerializerMethodField()
    created_by_email = serializers.EmailField(
        source="created_by.email", read_only=True
    )
    lines = VendorBillLineSerializer(many=True, read_only=True)
    payments = VendorBillPaymentSerializer(many=True, read_only=True)
    supplier_returns = SupplierReturnSerializer(many=True, read_only=True)
    supplier_return_summary = serializers.SerializerMethodField()

    class Meta:
        model = VendorBill
        fields = [
            "id",
            "bill_number",
            "branch",
            "branch_code",
            "branch_name",
            "supplier",
            "supplier_code",
            "supplier_name",
            "supplier_invoice_ref",
            "bill_date",
            "total_amount",
            "paid_amount",
            "outstanding_amount",
            "settlement_status",
            "item_count",
            "received",
            "received_at",
            "note",
            "lines",
            "payments",
            "supplier_returns",
            "supplier_return_summary",
            "created_by_email",
            "created_at",
        ]

    def get_paid_amount(self, obj):
        return f"{obj.paid_amount:.2f}"

    def get_outstanding_amount(self, obj):
        return f"{obj.outstanding_amount:.2f}"

    def get_item_count(self, obj):
        if "lines" in getattr(obj, "_prefetched_objects_cache", {}):
            return len(obj.lines.all())
        return obj.lines.count()

    def get_received(self, obj):
        return bool(obj.received_at)

    def get_supplier_return_summary(self, obj):
        batches = list(obj.supplier_returns.all())
        pending = Decimal("0.00")
        confirmed = Decimal("0.00")
        applied = Decimal("0.00")
        unapplied = Decimal("0.00")
        for batch in batches:
            credit = getattr(batch, "credit", None)
            amount = Decimal(batch.credit_amount)
            if credit is None:
                pending += amount
            else:
                confirmed += Decimal(credit.credit_amount)
                applied += Decimal(credit.applied_amount)
                unapplied += Decimal(credit.unapplied_amount)
        return {
            "return_count": len(batches),
            "pending_credit_amount": f"{pending:.2f}",
            "confirmed_credit_amount": f"{confirmed:.2f}",
            "applied_credit_amount": f"{applied:.2f}",
            "unapplied_credit_amount": f"{unapplied:.2f}",
        }


class VendorBillWriteLineSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )
    quantity = PositiveWholeNumberField(min_value=1)
    unit_cost = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )


class VendorBillCreateSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    supplier = serializers.PrimaryKeyRelatedField(
        queryset=Supplier.objects.filter(is_active=True)
    )
    supplier_invoice_ref = serializers.CharField(max_length=120)
    bill_date = serializers.DateField()
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    lines = VendorBillWriteLineSerializer(many=True)
    retry_uuid = serializers.CharField(max_length=64)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        if not attrs.get("lines"):
            raise serializers.ValidationError(
                {"lines": "Provide at least one bill line."}
            )
        attrs["branch"] = resolve_stock_branch_for_write(
            request.user, attrs.get("branch")
        )
        attrs["supplier_invoice_ref"] = attrs["supplier_invoice_ref"].strip()
        attrs["note"] = attrs.get("note", "").strip()
        seen = set()
        for line in attrs["lines"]:
            try:
                line["variant"] = validate_stock_item(
                    line["product"], line.get("variant")
                )
            except serializers.ValidationError as exc:
                raise serializers.ValidationError({"lines": exc.detail}) from exc
            key = (line["product"].pk, line["variant"].pk if line["variant"] else None)
            if key in seen:
                raise serializers.ValidationError(
                    {"lines": "Each product or variant may appear only once per bill."}
                )
            seen.add(key)
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        bill, replayed = create_vendor_bill(validated_data, request.user)
        return bill, replayed


class VendorBillReceiveSerializer(serializers.Serializer):
    retry_uuid = serializers.CharField(max_length=64)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def create(self, validated_data):
        request = self.context["request"]
        bill, receipt, replayed = receive_vendor_bill(
            self.context["bill"],
            validated_data,
            request.user,
            {"request": request},
        )
        return bill, receipt, replayed


class VendorBillPaymentCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    method = serializers.ChoiceField(choices=VENDOR_PAYMENT_METHOD_CHOICES)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    retry_uuid = serializers.CharField(max_length=64)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def create(self, validated_data):
        request = self.context["request"]
        bill, payment, replayed = pay_vendor_bill(
            self.context["bill"], validated_data, request.user
        )
        return bill, payment, replayed


class SupplierReturnWriteLineSerializer(serializers.Serializer):
    bill_line = serializers.PrimaryKeyRelatedField(
        queryset=VendorBillLine.objects.all()
    )
    quantity = PositiveWholeNumberField(min_value=1)


class SupplierReturnCreateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=SUPPLIER_RETURN_REASON_CHOICES)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(
        style={"base_template": "textarea.html"},
        required=False,
        allow_blank=True,
        default="",
    )
    lines = SupplierReturnWriteLineSerializer(many=True)
    retry_uuid = serializers.CharField(max_length=64)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        bill = self.context.get("bill")
        if bill is None:
            raise serializers.ValidationError("Vendor bill context is required.")
        if not attrs.get("lines"):
            raise serializers.ValidationError(
                {"lines": "Select at least one bill line to return."}
            )
        seen = set()
        for item in attrs["lines"]:
            line = item["bill_line"]
            if line.bill_id != bill.pk:
                raise serializers.ValidationError(
                    {"lines": "Every return line must belong to this vendor bill."}
                )
            if line.pk in seen:
                raise serializers.ValidationError(
                    {"lines": "Each bill line may appear only once per return."}
                )
            seen.add(line.pk)
        attrs["reference"] = attrs.get("reference", "").strip()
        attrs["note"] = attrs.get("note", "").strip()
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        bill, return_batch, replayed = create_supplier_return(
            self.context["bill"], validated_data, request.user
        )
        return bill, return_batch, replayed


class SupplierReturnCreditCreateSerializer(serializers.Serializer):
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    retry_uuid = serializers.CharField(max_length=64)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def create(self, validated_data):
        request = self.context["request"]
        bill, return_batch, credit, replayed = confirm_supplier_return_credit(
            self.context["bill"],
            self.context["return_batch"],
            validated_data,
            request.user,
        )
        return bill, return_batch, credit, replayed


class PromotionItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)

    class Meta:
        model = PromotionItem
        fields = ["id", "product", "variant", "product_name", "variant_name"]
        read_only_fields = fields


class PromotionWriteItemSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.all(), required=False, allow_null=True
    )

    def validate(self, attrs):
        variant = attrs.get("variant")
        if variant is not None and variant.product_id != attrs["product"].pk:
            raise serializers.ValidationError(
                {"variant": "This variant does not belong to the selected product."}
            )
        return attrs


class PromotionSerializer(serializers.ModelSerializer):
    branch_code = serializers.SerializerMethodField()
    branch_name = serializers.SerializerMethodField()
    items = PromotionItemSerializer(many=True, read_only=True)
    created_by_name = serializers.CharField(
        source="created_by.full_name", read_only=True
    )
    updated_by_name = serializers.CharField(
        source="updated_by.full_name", read_only=True
    )

    class Meta:
        model = Promotion
        fields = [
            "id",
            "name",
            "branch",
            "branch_code",
            "branch_name",
            "start_date",
            "end_date",
            "discount_percent",
            "is_active",
            "items",
            "retry_uuid",
            "created_by",
            "created_by_name",
            "updated_by",
            "updated_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_branch_code(self, obj):
        return obj.branch.code if obj.branch_id else "ALL"

    def get_branch_name(self, obj):
        return obj.branch.name if obj.branch_id else "All branches"


class PromotionWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    discount_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0.01"), max_value=Decimal("100")
    )
    is_active = serializers.BooleanField(required=False, default=True)
    items = PromotionWriteItemSerializer(many=True)
    retry_uuid = serializers.CharField(required=False)

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        # PATCH requests may omit business fields; validate and fingerprint the
        # effective record after layering the submitted values onto the stored
        # promotion so partial updates keep their existing scope and dates.
        if self.instance is not None:
            current = {
                "name": self.instance.name,
                "branch": (
                    self.instance.branch.code if self.instance.branch_id else ""
                ),
                "start_date": self.instance.start_date,
                "end_date": self.instance.end_date,
                "discount_percent": self.instance.discount_percent,
                "is_active": self.instance.is_active,
                "items": [
                    {"product": item.product, "variant": item.variant}
                    for item in self.instance.items.select_related("product", "variant")
                ],
            }
            attrs = {**current, **attrs}
        if attrs["end_date"] < attrs["start_date"]:
            raise serializers.ValidationError(
                {"end_date": "End date cannot be before start date."}
            )
        if not attrs.get("items"):
            raise serializers.ValidationError({"items": "Select at least one item."})
        seen = set()
        for item in attrs["items"]:
            key = (
                item["product"].pk,
                item["variant"].pk if item.get("variant") else 0,
            )
            if key in seen:
                raise serializers.ValidationError(
                    {"items": "Each product/variant may appear only once."}
                )
            seen.add(key)
        attrs["branch"] = resolve_promotion_scope_for_write(
            request.user, attrs.get("branch")
        )
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        if not validated_data.get("retry_uuid"):
            raise serializers.ValidationError(
                {"retry_uuid": "Provide a UUID retry identifier."}
            )
        fingerprint = promotion_fingerprint(validated_data, request.user)
        existing = Promotion.objects.filter(retry_uuid=validated_data["retry_uuid"]).first()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise StockConflict()
            existing._replayed = True
            return existing
        items = validated_data.pop("items")
        promotion = Promotion.objects.create(
            **validated_data,
            request_fingerprint=fingerprint,
            created_by=request.user,
            updated_by=request.user,
        )
        PromotionItem.objects.bulk_create(
            [PromotionItem(promotion=promotion, **item) for item in items]
        )
        return promotion

    def update(self, instance, validated_data):
        request = self.context["request"]
        fingerprint = promotion_fingerprint(validated_data, request.user)
        items = validated_data.pop("items", None)
        validated_data.pop("retry_uuid", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.updated_by = request.user
        instance.request_fingerprint = fingerprint
        instance.save()
        if items is not None:
            instance.items.all().delete()
            PromotionItem.objects.bulk_create(
                [PromotionItem(promotion=instance, **item) for item in items]
            )
        return instance


class DailyExpenseSerializer(serializers.ModelSerializer):
    branch_code = serializers.CharField(source="branch.code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    category_label = serializers.SerializerMethodField()
    payment_method_label = serializers.SerializerMethodField()
    recorded_by_name = serializers.CharField(
        source="recorded_by.full_name", read_only=True
    )

    class Meta:
        model = DailyExpense
        fields = [
            "id",
            "branch",
            "branch_code",
            "branch_name",
            "expense_date",
            "category",
            "category_label",
            "amount",
            "payment_method",
            "payment_method_label",
            "reference",
            "note",
            "recorded_by",
            "recorded_by_name",
            "retry_uuid",
            "created_at",
        ]
        read_only_fields = fields

    def get_category_label(self, obj):
        return dict(EXPENSE_CATEGORY_CHOICES).get(obj.category, obj.category)

    def get_payment_method_label(self, obj):
        return dict(EXPENSE_PAYMENT_METHOD_CHOICES).get(
            obj.payment_method, obj.payment_method
        )


class DailyExpenseWriteSerializer(serializers.Serializer):
    branch = serializers.CharField(required=False, allow_blank=True, write_only=True)
    expense_date = serializers.DateField()
    category = serializers.ChoiceField(choices=EXPENSE_CATEGORY_CHOICES)
    amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    payment_method = serializers.ChoiceField(choices=EXPENSE_PAYMENT_METHOD_CHOICES)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    note = serializers.CharField(required=False, allow_blank=True, default="")
    retry_uuid = serializers.CharField()

    def validate_retry_uuid(self, value):
        return validate_retry_uuid(value)

    def validate(self, attrs):
        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError("Request context is required.")
        attrs["branch"] = resolve_stock_branch_for_write(
            request.user, attrs.get("branch")
        )
        attrs["reference"] = (attrs.get("reference") or "").strip()
        attrs["note"] = (attrs.get("note") or "").strip()
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        fingerprint = expense_fingerprint(validated_data, request.user)
        existing = DailyExpense.objects.filter(
            retry_uuid=validated_data["retry_uuid"]
        ).first()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise StockConflict()
            existing._replayed = True
            return existing
        expense = DailyExpense.objects.create(
            **validated_data,
            request_fingerprint=fingerprint,
            recorded_by=request.user,
        )
        return expense
