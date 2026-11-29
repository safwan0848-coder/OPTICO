"""Milestone 1 shared masters, customers and branch stock."""
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q, Sum
import json
import uuid

ROLE_STAFF = "staff"
ROLE_MANAGER = "manager"
ROLE_SUPER_ADMIN = "super_admin"

ROLE_CHOICES = [
    (ROLE_STAFF, "Billing Staff / Sales Executive"),
    (ROLE_MANAGER, "Shop Manager"),
    (ROLE_SUPER_ADMIN, "Super Admin / Head Office"),
]

ENTRY_OPENING = "opening_stock"
ENTRY_RECEIVED = "stock_received"
ENTRY_SALE = "sale_deduction"
ENTRY_TRANSFER_OUT = "transfer_out"
ENTRY_TRANSFER_IN = "transfer_in"
ENTRY_ADJUSTMENT = "stock_adjustment"
ENTRY_CUSTOMER_RETURN = "customer_return"
ENTRY_SUPPLIER_RETURN = "supplier_return"
ENTRY_TYPE_CHOICES = [
    (ENTRY_OPENING, "Opening Stock"),
    (ENTRY_RECEIVED, "Stock Received"),
    (ENTRY_SALE, "POS Sale Deduction"),
    (ENTRY_TRANSFER_OUT, "Stock Transfer Out"),
    (ENTRY_TRANSFER_IN, "Stock Transfer In"),
    (ENTRY_ADJUSTMENT, "Stock Adjustment"),
    (ENTRY_CUSTOMER_RETURN, "Customer Return"),
    (ENTRY_SUPPLIER_RETURN, "Supplier Return"),
]
_ADJUSTMENT_REASON_DAMAGE = "damage"
_ADJUSTMENT_REASON_COUNT_MISMATCH = "count_mismatch"
_ADJUSTMENT_REASON_CORRECTION = "correction"
ADJUSTMENT_REASON_CHOICES = [
    (_ADJUSTMENT_REASON_DAMAGE, "Damage"),
    (_ADJUSTMENT_REASON_COUNT_MISMATCH, "Count Mismatch"),
    (_ADJUSTMENT_REASON_CORRECTION, "Correction"),
]
RETURN_REASON_CHANGED_MIND = "changed_mind"
RETURN_REASON_DEFECTIVE = "defective"
RETURN_REASON_WRONG_ITEM = "wrong_item"
RETURN_REASON_OTHER = "other"
RETURN_REASON_CHOICES = [
    (RETURN_REASON_CHANGED_MIND, "Changed Mind"),
    (RETURN_REASON_DEFECTIVE, "Defective Item"),
    (RETURN_REASON_WRONG_ITEM, "Wrong Item"),
    (RETURN_REASON_OTHER, "Other"),
]
RETURN_CONDITION_RESELLABLE = "resellable"
RETURN_CONDITION_NON_RESELLABLE = "non_resellable"
RETURN_CONDITION_CHOICES = [
    (RETURN_CONDITION_RESELLABLE, "Resellable"),
    (RETURN_CONDITION_NON_RESELLABLE, "Non-resellable"),
]

REFUND_REASON_CUSTOMER_REQUEST = "customer_request"
REFUND_REASON_INVOICE_CANCELLATION = "invoice_cancellation"
REFUND_REASON_OTHER = "other"
REFUND_REASON_CHOICES = [
    (REFUND_REASON_CUSTOMER_REQUEST, "Customer request"),
    (REFUND_REASON_INVOICE_CANCELLATION, "Invoice cancellation"),
    (REFUND_REASON_OTHER, "Other"),
]
REFUND_METHOD_SPLIT = "split"
REFUND_METHOD_CHOICES = [
    ("cash", "Cash"),
    ("card", "Card"),
    ("upi", "UPI"),
    ("gpay", "GPay"),
    (REFUND_METHOD_SPLIT, "Split tender"),
]

EXPENSE_CATEGORY_PACKAGING = "packaging_consumables"
EXPENSE_CATEGORY_ELECTRICITY = "electricity"
EXPENSE_CATEGORY_MAINTENANCE = "store_maintenance"
EXPENSE_CATEGORY_MARKETING = "marketing_sms"
EXPENSE_CATEGORY_RENT = "showroom_rent"
EXPENSE_CATEGORY_SALARIES = "salaries_incentives"
EXPENSE_CATEGORY_OFFICE_SUPPLIES = "office_supplies"
EXPENSE_CATEGORY_OTHER = "other"
EXPENSE_CATEGORY_CHOICES = [
    (EXPENSE_CATEGORY_PACKAGING, "Packaging & Consumables"),
    (EXPENSE_CATEGORY_ELECTRICITY, "Electricity (BESCOM)"),
    (EXPENSE_CATEGORY_MAINTENANCE, "Store Maintenance"),
    (EXPENSE_CATEGORY_MARKETING, "Marketing & SMS"),
    (EXPENSE_CATEGORY_RENT, "Showroom Rent"),
    (EXPENSE_CATEGORY_SALARIES, "Salaries & Incentives"),
    (EXPENSE_CATEGORY_OFFICE_SUPPLIES, "Office Supplies"),
    (EXPENSE_CATEGORY_OTHER, "Other"),
]

EXPENSE_PAYMENT_CASH = "cash_drawer"
EXPENSE_PAYMENT_PETTY_CASH = "petty_cash"
EXPENSE_PAYMENT_UPI = "upi"
EXPENSE_PAYMENT_BANK_TRANSFER = "bank_transfer"
EXPENSE_PAYMENT_CORPORATE_CARD = "corporate_card"
EXPENSE_PAYMENT_OTHER = "other"
EXPENSE_PAYMENT_METHOD_CHOICES = [
    (EXPENSE_PAYMENT_CASH, "Cash Drawer"),
    (EXPENSE_PAYMENT_PETTY_CASH, "Petty Cash #01"),
    (EXPENSE_PAYMENT_UPI, "UPI (GPay / PhonePe)"),
    (EXPENSE_PAYMENT_BANK_TRANSFER, "Bank Transfer (NEFT/RTGS)"),
    (EXPENSE_PAYMENT_CORPORATE_CARD, "Corporate Credit Card"),
    (EXPENSE_PAYMENT_OTHER, "Other"),
]

CANCELLATION_REASON_CUSTOMER_REQUEST = "customer_request"
CANCELLATION_REASON_DATA_ERROR = "data_error"
CANCELLATION_REASON_OTHER = "other"
CANCELLATION_REASON_CHOICES = [
    (CANCELLATION_REASON_CUSTOMER_REQUEST, "Customer request"),
    (CANCELLATION_REASON_DATA_ERROR, "Data entry error"),
    (CANCELLATION_REASON_OTHER, "Other"),
]

# Refunds are posted against the original tender modes and capped per mode.
# ``UNRESOLVED`` remains for audit rows created before that policy was fixed.
SPLIT_TENDER_POLICY_ORIGINAL_MODES = "original_modes"
SPLIT_TENDER_POLICY_UNRESOLVED = "unresolved"

_MANUAL_ENTRY_EXCLUSIONS = {
    ENTRY_SALE,
    ENTRY_TRANSFER_OUT,
    ENTRY_TRANSFER_IN,
    ENTRY_ADJUSTMENT,
    ENTRY_CUSTOMER_RETURN,
    ENTRY_SUPPLIER_RETURN,
}
STOCK_ENTRY_TYPE_CHOICES = [
    choice for choice in ENTRY_TYPE_CHOICES if choice[0] not in _MANUAL_ENTRY_EXCLUSIONS
]

FULFILLMENT_IN_STOCK = "in_stock"
FULFILLMENT_EXTERNAL = "external_sourcing"
FULFILLMENT_CHOICES = [
    (FULFILLMENT_IN_STOCK, "In stock"),
    (FULFILLMENT_EXTERNAL, "External sourcing"),
]

ORDER_AWAITING_SOURCING = "awaiting_sourcing"
ORDER_SENT_TO_LAB = "sent_to_lab"
ORDER_RECEIVED = "received"
ORDER_FITTING = "fitting"
ORDER_READY = "ready"
ORDER_DELIVERED = "delivered"
ORDER_STATUS_CHOICES = [
    (ORDER_AWAITING_SOURCING, "Awaiting Sourcing"),
    (ORDER_SENT_TO_LAB, "Sent to Lab"),
    (ORDER_RECEIVED, "Received"),
    (ORDER_FITTING, "Fitting"),
    (ORDER_READY, "Ready"),
    (ORDER_DELIVERED, "Delivered"),
]
ALLOWED_ORDER_TRANSITIONS = {
    ORDER_AWAITING_SOURCING: {ORDER_SENT_TO_LAB},
    ORDER_SENT_TO_LAB: {ORDER_RECEIVED},
    ORDER_RECEIVED: {ORDER_FITTING},
    ORDER_FITTING: {ORDER_READY},
    ORDER_READY: {ORDER_DELIVERED},
    ORDER_DELIVERED: set(),
}

TRANSFER_REQUESTED = "requested"
TRANSFER_APPROVED = "approved"
TRANSFER_DISPATCHED = "dispatched"
TRANSFER_RECEIVED = "received"
TRANSFER_CANCELLED = "cancelled"
TRANSFER_STATUS_CHOICES = [
    (TRANSFER_REQUESTED, "Requested"),
    (TRANSFER_APPROVED, "Approved"),
    (TRANSFER_DISPATCHED, "Dispatched"),
    (TRANSFER_RECEIVED, "Received"),
    (TRANSFER_CANCELLED, "Cancelled"),
]
ALLOWED_TRANSFER_TRANSITIONS = {
    TRANSFER_REQUESTED: {TRANSFER_APPROVED, TRANSFER_CANCELLED},
    TRANSFER_APPROVED: {TRANSFER_DISPATCHED, TRANSFER_CANCELLED},
    TRANSFER_DISPATCHED: {TRANSFER_RECEIVED},
    TRANSFER_RECEIVED: set(),
    TRANSFER_CANCELLED: set(),
}


def normalize_phone_number(value):
    """Reduce a phone number to comparable digits for chain-wide lookup."""
    text = str(value or "").strip()
    if not text:
        return ""
    digits = "".join(character for character in text if character.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits


def catalog_image_path(instance, filename):
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else "img"
    if suffix not in {"jpg", "jpeg", "png", "webp"}:
        suffix = "img"
    return f"catalog/products/{uuid.uuid4().hex}.{suffix}"


class Branch(models.Model):
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=120)
    invoice_prefix = models.CharField(max_length=8, unique=True, blank=True, default="")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        if not self.invoice_prefix:
            suggested = next(
                (
                    character.upper()
                    for character in self.name.strip()
                    if character.isalnum()
                ),
                self.code[:1],
            )
            candidate = suggested
            suffix = 2
            while Branch.objects.exclude(pk=self.pk).filter(
                invoice_prefix=candidate
            ).exists():
                candidate = f"{suggested}{suffix}"
                suffix += 1
            self.invoice_prefix = candidate
        else:
            self.invoice_prefix = self.invoice_prefix.strip().upper()
        super().save(*args, **kwargs)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("role", ROLE_SUPER_ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("role") != ROLE_SUPER_ADMIN:
            raise ValueError("A superuser must have the super_admin role")
        if not extra_fields.get("is_staff") or not extra_fields.get("is_superuser"):
            raise ValueError("A superuser must have is_staff and is_superuser set")
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=32, choices=ROLE_CHOICES, default=ROLE_STAFF)
    branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="users",
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.email

    @property
    def can_view_all_branches(self):
        return self.is_superuser or self.role == ROLE_SUPER_ADMIN


class Product(models.Model):
    sku = models.CharField(max_length=64, unique=True)
    barcode = models.CharField(max_length=64, unique=True, null=True, blank=True)
    name = models.CharField(max_length=200)
    category = models.CharField(max_length=64, blank=True)
    brand = models.CharField(max_length=120, blank=True)
    sell_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    image = models.ImageField(upload_to=catalog_image_path, blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sku"]

    def __str__(self):
        return f"{self.sku} - {self.name}"

    def save(self, *args, **kwargs):
        self.sku = self.sku.strip().upper()
        if self.barcode:
            self.barcode = self.barcode.strip() or None
        else:
            self.barcode = None
        super().save(*args, **kwargs)
        from .barcode_service import reserve_barcode

        reserve_barcode(self, self.barcode, kind="product")


class ProductImage(models.Model):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="gallery_images"
    )
    image = models.ImageField(upload_to=catalog_image_path)
    alt_text = models.CharField(max_length=200, blank=True)
    position = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "position"], name="uniq_product_image_position"
            )
        ]


class ProductVariant(models.Model):
    """A sellable SKU option belonging to a shared catalog product."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="variants"
    )
    name = models.CharField(max_length=120)
    sku = models.CharField(max_length=64, unique=True)
    barcode = models.CharField(max_length=64, unique=True, null=True, blank=True)
    attributes = models.JSONField(default=dict)
    combination_key = models.CharField(max_length=512)
    sell_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    gst_rate = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sku"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "combination_key"],
                name="uniq_product_variant_combination",
            )
        ]

    def save(self, *args, **kwargs):
        self.sku = self.sku.strip().upper()
        self.barcode = (self.barcode or "").strip() or None
        normalized = {
            str(key).strip().lower(): str(value).strip().casefold()
            for key, value in (self.attributes or {}).items()
            if str(key).strip() and str(value).strip()
        }
        self.attributes = normalized
        self.combination_key = json.dumps(
            normalized, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        )
        super().save(*args, **kwargs)
        from .barcode_service import reserve_barcode

        reserve_barcode(self, self.barcode, kind="variant")

    def __str__(self):
        return f"{self.sku} - {self.name}"


class BarcodeSequence(models.Model):
    """Durable allocation row; each insert consumes one unique generated code."""

    class Meta:
        ordering = ["pk"]


class CatalogBarcode(models.Model):
    """Case-folded reservation shared by products and variants."""

    code_key = models.CharField(max_length=64, unique=True)
    product = models.OneToOneField(
        Product,
        on_delete=models.CASCADE,
        related_name="barcode_registration",
        null=True,
        blank=True,
    )
    variant = models.OneToOneField(
        ProductVariant,
        on_delete=models.CASCADE,
        related_name="barcode_registration",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code_key"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(product__isnull=False, variant__isnull=True)
                    | Q(product__isnull=True, variant__isnull=False)
                ),
                name="catalog_barcode_has_exactly_one_owner",
            )
        ]

    def __str__(self):
        return self.code_key


class BranchStock(models.Model):
    """A branch balance for one catalog product or one exact variant.

    Rows with ``variant=None`` are legacy product-level stock. They stay visible
    in stock reports but are never assigned to a variant without a reliable
    mapping. New entries for multi-variant products always use a variant row.
    """

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="stock")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="stock")
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="variant_stock",
    )
    quantity_on_hand = models.PositiveIntegerField(default=0)
    quantity_reserved = models.PositiveIntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["branch__code", "product__sku", "variant__sku"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "product", "variant"],
                condition=Q(variant__isnull=False),
                name="uniq_branch_product_variant_stock",
            ),
            models.UniqueConstraint(
                fields=["branch", "product"],
                condition=Q(variant__isnull=True),
                name="uniq_branch_product_legacy_stock",
            ),
        ]
        indexes = [models.Index(fields=["branch", "product", "variant"])]

    @property
    def quantity_available(self):
        """Units that may still be sold or newly reserved.

        Approved transfers reserve source stock without reducing on-hand, so
        every sellable-stock calculation must exclude those units.
        """

        return max(0, self.quantity_on_hand - self.quantity_reserved)

    def __str__(self):
        item = self.variant.sku if self.variant_id else self.product.sku
        return f"{self.branch.code}:{item} = {self.quantity_on_hand}"


class StockMovement(models.Model):
    """An auditable, retry-safe stock entry for one branch item."""

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="stock_movements"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_movements"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    entry_type = models.CharField(max_length=32, choices=ENTRY_TYPE_CHOICES)
    quantity_added = models.PositiveIntegerField()
    quantity_removed = models.PositiveIntegerField(default=0)
    balance_before = models.PositiveIntegerField(null=True, blank=True)
    balance_after = models.PositiveIntegerField()
    adjustment_reason = models.CharField(max_length=32, blank=True, default="")
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="stock_movements"
    )
    posted_at = models.DateTimeField(auto_now_add=True)
    idempotency_key = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ["-posted_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "posted_at"]),
            models.Index(fields=["branch", "product", "variant"]),
        ]

    def __str__(self):
        item = self.variant.sku if self.variant_id else self.product.sku
        delta = (
            f"-{self.quantity_removed}"
            if self.quantity_removed
            else f"+{self.quantity_added}"
        )
        return f"{self.branch.code}:{item} {delta} ({self.entry_type})"

    @property
    def item_label(self):
        if self.variant_id:
            return f"{self.product.name} · {self.variant.name} ({self.variant.sku})"
        return f"{self.product.name} ({self.product.sku})"


class Customer(models.Model):
    """One shared customer identity; visits and future orders carry their own branch."""

    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15, unique=True)
    email = models.EmailField(blank=True, default="")
    address = models.TextField(blank=True, default="")
    originating_branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="originated_customers",
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="customers_created",
    )
    updated_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="customers_updated",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [
            models.Index(fields=["name"]),
            models.Index(fields=["originating_branch", "created_at"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.phone})"

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.phone = normalize_phone_number(self.phone)
        self.email = self.email.strip().lower()
        self.address = self.address.strip()
        super().save(*args, **kwargs)


class BranchInvoiceSequence(models.Model):
    """Transactional branch/reset-period invoice sequence."""

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="invoice_sequences"
    )
    year = models.PositiveSmallIntegerField()
    last_sequence = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "year"], name="uniq_branch_invoice_sequence_year"
            )
        ]


class PosInvoice(models.Model):
    """Finalized, immutable sale header with the applied rule snapshot."""

    STATUS_PARTIALLY_PAID = "partially_paid"
    STATUS_PAID = "paid"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PARTIALLY_PAID, "Partially Paid"),
        (STATUS_PAID, "Paid"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    invoice_number = models.CharField(max_length=80, unique=True)
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="pos_invoices"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="pos_invoices"
    )
    sales_executive = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="pos_sales_executed"
    )
    operator = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="pos_sales_operated"
    )
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    taxable_subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    gst_amount = models.DecimalField(max_digits=14, decimal_places=2)
    round_off = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    total = models.DecimalField(max_digits=14, decimal_places=2)
    paid = models.DecimalField(max_digits=14, decimal_places=2)
    rules_snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["branch", "-created_at"])]


class PosInvoiceLine(models.Model):
    """Price/tax snapshots copied onto an issued invoice line."""

    invoice = models.ForeignKey(
        PosInvoice, on_delete=models.PROTECT, related_name="lines"
    )
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    variant = models.ForeignKey(
        ProductVariant, null=True, blank=True, on_delete=models.PROTECT
    )
    line_number = models.PositiveSmallIntegerField()
    product_name = models.CharField(max_length=200)
    variant_name = models.CharField(max_length=120, blank=True, default="")
    sku = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64, blank=True, default="")
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2)
    taxable_value = models.DecimalField(max_digits=14, decimal_places=2)
    gst_amount = models.DecimalField(max_digits=14, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    price_source = models.CharField(max_length=16)
    # Deliberately plain snapshots: editing or deleting the promotion must never
    # change a finalized invoice.
    promotion_id = models.PositiveIntegerField(null=True, blank=True)
    promotion_name = models.CharField(max_length=160, blank=True, default="")
    discount_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )

    class Meta:
        ordering = ["line_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "line_number"], name="uniq_invoice_line_number"
            )
        ]


class CustomerReturn(models.Model):
    """One retry-safe customer return against an exact finalized sale line.

    The invoice and its payment records are never mutated. A resellable return
    links to one positive stock movement; a non-resellable return is recorded
    without creating any sellable-stock movement.
    """

    invoice = models.ForeignKey(
        PosInvoice, on_delete=models.PROTECT, related_name="customer_returns"
    )
    invoice_line = models.ForeignKey(
        PosInvoiceLine, on_delete=models.PROTECT, related_name="customer_returns"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="customer_returns"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="customer_returns"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="customer_returns",
    )
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="customer_returns"
    )
    quantity = models.PositiveIntegerField()
    reason = models.CharField(max_length=32, choices=RETURN_REASON_CHOICES)
    condition = models.CharField(max_length=24, choices=RETURN_CONDITION_CHOICES)
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    stock_movement = models.OneToOneField(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="customer_return",
    )
    cancellation = models.ForeignKey(
        "InvoiceCancellation",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_reversals",
    )
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "-created_at"]),
            models.Index(fields=["invoice", "invoice_line"]),
        ]

    def __str__(self):
        item = self.variant.sku if self.variant_id else self.product.sku
        return f"Return {self.pk} - {self.invoice.invoice_number} / {item} x{self.quantity}"


class PosPayment(models.Model):
    """One tender line in an atomic payment collection."""

    METHOD_CASH = "cash"
    METHOD_CARD = "card"
    METHOD_UPI = "upi"
    METHOD_GPAY = "gpay"
    METHOD_CHOICES = [
        (METHOD_CASH, "Cash"),
        (METHOD_CARD, "Card"),
        (METHOD_UPI, "UPI"),
        (METHOD_GPAY, "GPay"),
    ]

    batch = models.ForeignKey(
        "PosPaymentBatch", on_delete=models.PROTECT, related_name="payments"
    )
    invoice = models.ForeignKey(
        PosInvoice, on_delete=models.PROTECT, related_name="payments"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="pos_payments"
    )
    method = models.CharField(max_length=16, choices=METHOD_CHOICES)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=120, blank=True, default="")
    collected_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="pos_payments_collected"
    )
    collected_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class PosPaymentBatch(models.Model):
    """Idempotency boundary for a multi-tender payment collection."""

    KIND_SALE = "sale"
    KIND_BALANCE = "balance"
    KIND_CHOICES = [
        (KIND_SALE, "Sale settlement"),
        (KIND_BALANCE, "Balance collection"),
    ]

    invoice = models.ForeignKey(
        PosInvoice, on_delete=models.PROTECT, related_name="payment_batches"
    )
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class InvoiceCancellation(models.Model):
    """Authoritative audit entry for reversing a finalized invoice.

    The invoice's money and stock fields are not deleted or rewritten. This
    entry records the payment and outstanding snapshots at cancellation time
    and which line quantities were restocked through the existing
    customer-return ledger. Money refunds are posted later as separate
    ``PosRefundBatch`` rows that link back to this cancellation.
    """

    invoice = models.OneToOneField(
        PosInvoice, on_delete=models.PROTECT, related_name="cancellation"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="invoice_cancellations"
    )
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="invoice_cancellations"
    )
    reason = models.CharField(max_length=32, choices=CANCELLATION_REASON_CHOICES)
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    payment_snapshot = models.JSONField(default=list)
    outstanding_at_cancellation = models.DecimalField(max_digits=14, decimal_places=2)
    stock_reversal_summary = models.JSONField(default=list)
    # Legacy single-refund link. New partial refunds use the reverse FK
    # ``refund_batches`` so that several posted refunds stay auditable.
    refund_batch = models.OneToOneField(
        "PosRefundBatch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cancellation_record",
    )
    cancelled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cancelled_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "-cancelled_at"]),
        ]

    def __str__(self):
        return f"Cancellation {self.pk} - {self.invoice.invoice_number}"


class PosRefundBatch(models.Model):
    """Retry boundary and audit snapshot for one or more refund tenders."""

    invoice = models.ForeignKey(
        PosInvoice, on_delete=models.PROTECT, related_name="refund_batches"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="pos_refund_batches"
    )
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="pos_refund_batches"
    )
    cancellation = models.ForeignKey(
        InvoiceCancellation,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="refund_batches",
    )
    method = models.CharField(max_length=16, choices=REFUND_METHOD_CHOICES)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=32, choices=REFUND_REASON_CHOICES)
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    original_payment_snapshot = models.JSONField(default=list)
    split_tender_policy = models.CharField(
        max_length=16, default=SPLIT_TENDER_POLICY_ORIGINAL_MODES
    )
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    refunded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-refunded_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "-refunded_at"]),
            models.Index(fields=["invoice", "-refunded_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="pos_refund_batch_amount_positive"
            )
        ]

    def __str__(self):
        return f"Refund batch {self.pk} - {self.invoice.invoice_number}"


class PosRefund(models.Model):
    """One posted tender refund, linked to the original payment when selected."""

    batch = models.ForeignKey(
        PosRefundBatch, on_delete=models.PROTECT, related_name="refunds"
    )
    invoice = models.ForeignKey(
        PosInvoice, on_delete=models.PROTECT, related_name="refunds"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="pos_refunds"
    )
    payment = models.ForeignKey(
        PosPayment,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    method = models.CharField(max_length=16, choices=REFUND_METHOD_CHOICES)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=120, blank=True, default="")
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="pos_refunds"
    )
    refunded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="pos_refund_amount_positive"
            )
        ]

    def __str__(self):
        return f"Refund {self.pk} - {self.invoice.invoice_number} / {self.method}"


class Prescription(models.Model):
    """An immutable optical prescription version with correction lineage.

    Corrections are recorded as new rows rather than edits so the values used
    on an earlier prescription remain available for audit and service history.
    """

    SOURCE_EXTERNAL = "external"
    SOURCE_IN_STORE = "in_store"
    SOURCE_CHOICES = [
        (SOURCE_EXTERNAL, "External prescription"),
        (SOURCE_IN_STORE, "In-store refraction"),
    ]

    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="prescriptions",
    )
    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="prescriptions",
    )
    prescription_date = models.DateField()
    source = models.CharField(
        max_length=16,
        choices=SOURCE_CHOICES,
        default=SOURCE_EXTERNAL,
    )
    notes = models.TextField(blank=True, default="")

    od_sph = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    od_cyl = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    od_axis = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(180)],
    )
    od_add = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    os_sph = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    os_cyl = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    os_axis = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(180)],
    )
    os_add = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    pd = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)

    supersedes = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="corrections",
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="prescriptions_recorded",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-prescription_date", "-id"]
        indexes = [
            models.Index(
                fields=["customer", "-prescription_date", "-id"],
                name="core_presc_customer_date_idx",
            ),
            models.Index(
                fields=["branch", "-prescription_date", "-id"],
                name="core_presc_branch_date_idx",
            ),
        ]

    def __str__(self):
        return f"RX-{self.pk:06d} - {self.customer.name} ({self.prescription_date})"

    @property
    def reference(self):
        return f"RX-{self.pk:06d}"


class Order(models.Model):
    """Fulfillment header created for invoices that need external sourcing.

    Invoice, payment and catalog snapshots remain immutable; every fulfillment
    state change lives here and on the related order rows.
    """

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="orders"
    )
    invoice = models.OneToOneField(
        PosInvoice, on_delete=models.PROTECT, related_name="order"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="orders"
    )
    sales_executive = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="orders_executed"
    )
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="orders_created"
    )
    status = models.CharField(
        max_length=32,
        choices=ORDER_STATUS_CHOICES,
        default=ORDER_AWAITING_SOURCING,
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    expected_date = models.DateField(null=True, blank=True)
    sent_to_lab_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    fitting_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-requested_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "status", "-requested_at"]),
            models.Index(fields=["customer", "-requested_at"]),
            models.Index(fields=["invoice"]),
        ]

    def __str__(self):
        return f"Order {self.pk} - {self.invoice.invoice_number} ({self.status})"


class OrderLine(models.Model):
    """One invoice line mirrored into the fulfillment workflow."""

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="lines")
    invoice_line = models.OneToOneField(
        PosInvoiceLine, on_delete=models.PROTECT, related_name="order_line"
    )
    line_number = models.PositiveSmallIntegerField()
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="order_lines"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="order_lines",
    )
    quantity = models.PositiveIntegerField()
    fulfillment = models.CharField(max_length=24, choices=FULFILLMENT_CHOICES)
    prescription = models.ForeignKey(
        Prescription,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="order_lines",
    )
    prescription_snapshot = models.JSONField(default=dict)
    lab_or_supplier = models.CharField(max_length=120, blank=True, default="")
    requested_date = models.DateField(null=True, blank=True)
    expected_date = models.DateField(null=True, blank=True)
    stock_deducted = models.BooleanField(default=False)
    sourced_stock_posted = models.BooleanField(default=False)

    class Meta:
        ordering = ["order_id", "line_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "line_number"], name="uniq_order_line_number"
            )
        ]

    def __str__(self):
        return f"Order {self.order_id} line {self.line_number} ({self.fulfillment})"


class PendingSourcing(models.Model):
    """One externally sourced line awaiting lab receipt and stock issue."""

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="pending_sourcings"
    )
    order = models.ForeignKey(
        Order, on_delete=models.PROTECT, related_name="sourcings"
    )
    order_line = models.OneToOneField(
        OrderLine, on_delete=models.PROTECT, related_name="sourcing"
    )
    lab_or_supplier = models.CharField(max_length=120, blank=True, default="")
    requested_date = models.DateField(null=True, blank=True)
    expected_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=32,
        choices=ORDER_STATUS_CHOICES,
        default=ORDER_AWAITING_SOURCING,
    )
    received_at = models.DateTimeField(null=True, blank=True)
    received_quantity = models.PositiveIntegerField(default=0)
    stock_movement = models.ForeignKey(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sourced_lines",
    )
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="sourcings_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-requested_date", "-id"]
        indexes = [
            models.Index(fields=["branch", "status", "-requested_date"]),
            models.Index(fields=["order", "status"]),
        ]

    def __str__(self):
        return f"Sourcing {self.pk} - {self.lab_or_supplier or 'Unassigned'} ({self.status})"


class OrderStatusEvent(models.Model):
    """Replay-safe audit trail for staff fulfillment updates."""

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="events")
    from_status = models.CharField(max_length=32, blank=True, default="")
    to_status = models.CharField(max_length=32, choices=ORDER_STATUS_CHOICES)
    action = models.CharField(max_length=24, default="status")
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="order_status_events"
    )
    note = models.TextField(blank=True, default="")
    reference = models.CharField(max_length=120, blank=True, default="")
    request_fingerprint = models.CharField(max_length=64)
    retry_uuid = models.UUIDField(unique=True, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["order", "created_at"])]

    def __str__(self):
        return f"{self.order_id}: {self.from_status or '-'} -> {self.to_status}"


class StockTransfer(models.Model):
    """An auditable inter-branch stock movement between two active branches.

    Approval reserves source stock; dispatch converts the reservation into an
    on-hand deduction and in-transit quantity; receipt posts only the confirmed
    quantity at the destination. Short or damaged units stay visible on lines
    and in the event trail instead of disappearing.
    """

    reference = models.CharField(max_length=64, unique=True)
    source_branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="transfers_out"
    )
    destination_branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="transfers_in"
    )
    status = models.CharField(
        max_length=32,
        choices=TRANSFER_STATUS_CHOICES,
        default=TRANSFER_REQUESTED,
    )
    external_reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    requested_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="transfers_requested"
    )
    approved_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transfers_approved",
    )
    dispatched_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transfers_dispatched",
    )
    received_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transfers_received",
    )
    cancelled_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transfers_cancelled",
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-requested_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_branch=models.F("destination_branch")),
                name="transfer_source_and_destination_must_differ",
            )
        ]
        indexes = [
            models.Index(fields=["source_branch", "status", "-requested_at"]),
            models.Index(fields=["destination_branch", "status", "-requested_at"]),
        ]

    @property
    def quantity_requested(self):
        return sum(line.quantity_requested for line in self.lines.all())

    @property
    def quantity_approved(self):
        return sum(line.quantity_approved for line in self.lines.all())

    @property
    def quantity_dispatched(self):
        return sum(line.quantity_dispatched for line in self.lines.all())

    @property
    def quantity_received(self):
        return sum(line.quantity_received for line in self.lines.all())

    @property
    def quantity_discrepancy(self):
        return sum(line.quantity_discrepancy for line in self.lines.all())

    @property
    def quantity_in_transit(self):
        return sum(line.quantity_outstanding for line in self.lines.all())

    @property
    def has_discrepancy(self):
        return any(line.has_discrepancy for line in self.lines.all())

    def __str__(self):
        return f"{self.reference} ({self.status})"


class StockTransferLine(models.Model):
    """One exact catalog product or variant on a stock transfer."""

    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.PROTECT, related_name="lines"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="transfer_lines"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transfer_lines",
    )
    quantity_requested = models.PositiveIntegerField()
    quantity_approved = models.PositiveIntegerField(default=0)
    quantity_dispatched = models.PositiveIntegerField(default=0)
    quantity_received = models.PositiveIntegerField(default=0)
    quantity_discrepancy = models.PositiveIntegerField(default=0)
    stock_movement_out = models.ForeignKey(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transfer_out_lines",
    )
    receipt_movements = models.ManyToManyField(
        StockMovement, related_name="transfer_receipt_lines", blank=True
    )

    class Meta:
        ordering = ["transfer_id", "id"]

    @property
    def quantity_outstanding(self):
        """Dispatched units that are neither confirmed nor formally short."""

        return max(
            0,
            self.quantity_dispatched
            - self.quantity_received
            - self.quantity_discrepancy,
        )

    @property
    def has_discrepancy(self):
        return self.quantity_discrepancy > 0

    @property
    def item_label(self):
        if self.variant_id:
            return f"{self.product.name} · {self.variant.name} ({self.variant.sku})"
        return f"{self.product.name} ({self.product.sku})"

    def __str__(self):
        return f"{self.transfer.reference}: {self.item_label}"


class StockTransferEvent(models.Model):
    """Replay-safe audit trail for every transfer transition."""

    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.PROTECT, related_name="events"
    )
    from_status = models.CharField(max_length=32, blank=True, default="")
    to_status = models.CharField(max_length=32, choices=TRANSFER_STATUS_CHOICES)
    action = models.CharField(max_length=24)
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="transfer_events"
    )
    note = models.TextField(blank=True, default="")
    reference = models.CharField(max_length=120, blank=True, default="")
    details = models.JSONField(default=dict)
    request_fingerprint = models.CharField(max_length=64)
    retry_uuid = models.UUIDField(unique=True, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["transfer", "created_at"])]

    def __str__(self):
        return f"{self.transfer.reference}: {self.from_status or '-'} -> {self.to_status}"


class StockImportBatch(models.Model):
    """One posted Excel opening-stock import with a stable retry identifier."""

    retry_uuid = models.UUIDField(unique=True)
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="stock_import_batches"
    )
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="stock_import_batches"
    )
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    fingerprint = models.CharField(max_length=64)
    row_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Excel import {self.retry_uuid} ({self.branch.code})"


class StockImportBatchRow(models.Model):
    """One validated workbook row and its single auditable stock movement."""

    batch = models.ForeignKey(
        StockImportBatch, on_delete=models.PROTECT, related_name="rows"
    )
    row_number = models.PositiveIntegerField()
    identifier = models.CharField(max_length=64)
    variant_identifier = models.CharField(max_length=64, blank=True, default="")
    quantity = models.PositiveIntegerField()
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_import_rows"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_import_rows",
    )
    stock_movement = models.OneToOneField(
        StockMovement, on_delete=models.PROTECT, related_name="import_row"
    )

    class Meta:
        ordering = ["row_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "row_number"],
                name="uniq_stock_import_batch_row_number",
            )
        ]

    @property
    def item_label(self):
        if self.variant_id:
            return f"{self.product.name} · {self.variant.name} ({self.variant.sku})"
        return f"{self.product.name} ({self.product.sku})"

    def __str__(self):
        return f"Row {self.row_number}: {self.item_label} +{self.quantity}"


VENDOR_PAYMENT_CASH = "cash"
VENDOR_PAYMENT_CARD = "card"
VENDOR_PAYMENT_UPI = "upi"
VENDOR_PAYMENT_BANK_TRANSFER = "bank_transfer"
VENDOR_PAYMENT_CHEQUE = "cheque"
VENDOR_PAYMENT_SUPPLIER_CREDIT = "supplier_credit"
VENDOR_PAYMENT_METHOD_CHOICES = [
    (VENDOR_PAYMENT_CASH, "Cash"),
    (VENDOR_PAYMENT_CARD, "Card"),
    (VENDOR_PAYMENT_UPI, "UPI"),
    (VENDOR_PAYMENT_BANK_TRANSFER, "Bank Transfer"),
    (VENDOR_PAYMENT_CHEQUE, "Cheque"),
    (VENDOR_PAYMENT_SUPPLIER_CREDIT, "Supplier Credit"),
]


class Supplier(models.Model):
    """A minimal vendor master for purchase bills.

    The pre-v1 codebase had only free-text ``lab_or_supplier`` values on order
    records; none could safely anchor a bill, receipt or settlement ledger.
    """

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=180)
    gstin = models.CharField(max_length=32, blank=True, default="")
    phone = models.CharField(max_length=15, blank=True, default="")
    email = models.EmailField(max_length=180, blank=True, default="")
    address = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class VendorBill(models.Model):
    """A supplier invoice recorded against one branch.

    Saving a bill creates no stock movement. Stock changes only when the full
    bill is received through ``receive_vendor_bill``.
    """

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="vendor_bills"
    )
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="vendor_bills"
    )
    bill_number = models.CharField(max_length=32, unique=True)
    supplier_invoice_ref = models.CharField(max_length=120)
    bill_date = models.DateField()
    total_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    note = models.TextField(blank=True, default="")
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="vendor_bills_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-bill_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "supplier", "supplier_invoice_ref"],
                name="uniq_vendor_bill_branch_supplier_invoice",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gt=0),
                name="vendor_bill_total_amount_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["branch", "-bill_date"]),
            models.Index(fields=["supplier", "-bill_date"]),
        ]

    @property
    def paid_amount(self):
        return self.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    @property
    def outstanding_amount(self):
        return max(Decimal("0.00"), self.total_amount - self.paid_amount)

    @property
    def settlement_status(self):
        paid = self.paid_amount
        if paid <= 0:
            return "unpaid"
        if paid >= self.total_amount:
            return "paid"
        return "partially_paid"

    def __str__(self):
        return f"{self.bill_number} ({self.supplier_invoice_ref})"


class VendorBillLine(models.Model):
    """One bill line for a catalog product or an exact active variant."""

    bill = models.ForeignKey(
        VendorBill, on_delete=models.PROTECT, related_name="lines"
    )
    line_number = models.PositiveIntegerField()
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="vendor_bill_lines"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vendor_bill_lines",
    )
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )
    unit_cost = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    stock_movement = models.OneToOneField(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vendor_bill_line",
    )

    class Meta:
        ordering = ["line_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["bill", "line_number"], name="uniq_vendor_bill_line_number"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="vendor_bill_line_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gt=0), name="vendor_bill_line_unit_cost_positive"
            ),
        ]

    @property
    def line_total(self):
        return Decimal(self.quantity) * self.unit_cost

    @property
    def item_label(self):
        if self.variant_id:
            return f"{self.product.name} · {self.variant.name} ({self.variant.sku})"
        return f"{self.product.name} ({self.product.sku})"

    def __str__(self):
        return f"{self.bill.bill_number} line {self.line_number}: {self.item_label}"


class VendorBillPayment(models.Model):
    """One replay-safe settlement against a vendor bill."""

    bill = models.ForeignKey(
        VendorBill, on_delete=models.PROTECT, related_name="payments"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="vendor_bill_payments"
    )
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    method = models.CharField(max_length=24, choices=VENDOR_PAYMENT_METHOD_CHOICES)
    reference = models.CharField(max_length=120, blank=True, default="")
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    recorded_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="vendor_bill_payments"
    )
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="vendor_bill_payment_amount_positive"
            )
        ]
        indexes = [
            models.Index(fields=["branch", "-paid_at"]),
            models.Index(fields=["bill", "-paid_at"]),
        ]

    def __str__(self):
        return f"Payment {self.amount} for {self.bill.bill_number}"


class VendorBillReceipt(models.Model):
    """Idempotency boundary for the full-bill goods receipt action."""

    bill = models.OneToOneField(
        VendorBill, on_delete=models.PROTECT, related_name="receipt"
    )
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    received_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="vendor_bill_receipts"
    )
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"Receipt for {self.bill.bill_number}"


SUPPLIER_RETURN_REASON_DEFECTIVE = "defective"
SUPPLIER_RETURN_REASON_WRONG_ITEM = "wrong_item"
SUPPLIER_RETURN_REASON_DAMAGED = "damaged"
SUPPLIER_RETURN_REASON_OTHER = "other"
SUPPLIER_RETURN_REASON_CHOICES = [
    (SUPPLIER_RETURN_REASON_DEFECTIVE, "Defective"),
    (SUPPLIER_RETURN_REASON_WRONG_ITEM, "Wrong item supplied"),
    (SUPPLIER_RETURN_REASON_DAMAGED, "Damaged in transit"),
    (SUPPLIER_RETURN_REASON_OTHER, "Other"),
]


class SupplierReturnBatch(models.Model):
    """One replay-safe stock return against a received vendor bill.

    Stock reversal and supplier credit confirmation are deliberately separate:
    this record holds the stock event, while ``SupplierReturnCredit`` records
    when the financial credit was applied to the bill.
    """

    bill = models.ForeignKey(
        VendorBill, on_delete=models.PROTECT, related_name="supplier_returns"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="supplier_returns"
    )
    return_number = models.CharField(max_length=32, unique=True)
    reason = models.CharField(max_length=32, choices=SUPPLIER_RETURN_REASON_CHOICES)
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="supplier_returns"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "-created_at"]),
            models.Index(fields=["bill", "-created_at"]),
        ]

    @property
    def credit_amount(self):
        return sum(
            (
                Decimal(line.quantity) * line.bill_line.unit_cost
                for line in self.lines.select_related("bill_line")
            ),
            Decimal("0.00"),
        )

    def __str__(self):
        return f"Supplier return {self.return_number} for {self.bill.bill_number}"


class SupplierReturnLine(models.Model):
    """One returned unit quantity linked to an exact received bill line."""

    batch = models.ForeignKey(
        SupplierReturnBatch, on_delete=models.PROTECT, related_name="lines"
    )
    bill_line = models.ForeignKey(
        VendorBillLine, on_delete=models.PROTECT, related_name="supplier_return_lines"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="supplier_return_lines"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="supplier_return_lines",
    )
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    stock_movement = models.OneToOneField(
        StockMovement,
        on_delete=models.PROTECT,
        related_name="supplier_return_line",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["batch_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "bill_line"], name="uniq_supplier_return_batch_line"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="supplier_return_line_quantity_positive"
            ),
        ]

    def __str__(self):
        return f"{self.batch.return_number} · {self.bill_line.item_label} × {self.quantity}"


class SupplierReturnCredit(models.Model):
    """One replay-safe credit confirmation for a stock supplier return."""

    return_batch = models.OneToOneField(
        SupplierReturnBatch, on_delete=models.PROTECT, related_name="credit"
    )
    bill = models.ForeignKey(
        VendorBill, on_delete=models.PROTECT, related_name="supplier_return_credits"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="supplier_return_credits"
    )
    credit_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    applied_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    unapplied_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    payment = models.ForeignKey(
        VendorBillPayment,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="supplier_return_credits",
    )
    reference = models.CharField(max_length=120, blank=True, default="")
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    actor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="supplier_return_credits"
    )
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-confirmed_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(credit_amount__gt=0), name="supplier_credit_amount_positive"
            ),
            models.CheckConstraint(
                condition=Q(applied_amount__gte=0), name="supplier_credit_applied_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(unapplied_amount__gte=0),
                name="supplier_credit_unapplied_non_negative",
            ),
        ]
        indexes = [
            models.Index(fields=["branch", "-confirmed_at"]),
            models.Index(fields=["bill", "-confirmed_at"]),
        ]

    def __str__(self):
        return (
            f"Credit {self.credit_amount} for {self.return_batch.return_number} "
            f"(applied {self.applied_amount}, unapplied {self.unapplied_amount})"
        )


class Promotion(models.Model):
    """Dated percentage discount, scoped to one branch or all branches."""

    name = models.CharField(max_length=160)
    branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="promotions",
        help_text="Leave blank for a chain-wide promotion.",
    )
    start_date = models.DateField()
    end_date = models.DateField()
    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("100"))],
    )
    is_active = models.BooleanField(default=True)
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="promotions_created"
    )
    updated_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="promotions_updated"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="promotion_end_date_not_before_start",
            ),
            models.CheckConstraint(
                condition=Q(discount_percent__gt=0), name="promotion_percent_positive"
            ),
            models.CheckConstraint(
                condition=Q(discount_percent__lte=100), name="promotion_percent_max_100"
            ),
        ]
        indexes = [
            models.Index(fields=["branch", "-start_date"]),
            models.Index(fields=["is_active", "start_date", "end_date"]),
        ]

    def __str__(self):
        scope = self.branch.code if self.branch_id else "ALL"
        return f"{self.name} ({self.discount_percent}% {scope})"


class PromotionItem(models.Model):
    """One selected product, optionally narrowed to an exact variant."""

    promotion = models.ForeignKey(
        Promotion, on_delete=models.CASCADE, related_name="items"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="promotion_items"
    )
    variant = models.ForeignKey(
        ProductVariant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="promotion_items",
    )

    class Meta:
        ordering = ["promotion_id", "product_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["promotion", "product", "variant"],
                name="uniq_promotion_item_product_variant",
            )
        ]

    def __str__(self):
        suffix = f" / {self.variant.name}" if self.variant_id else ""
        return f"{self.product.name}{suffix}"


class DailyExpense(models.Model):
    """One audited branch expense recorded by an authorized manager."""

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="daily_expenses"
    )
    expense_date = models.DateField()
    category = models.CharField(max_length=32, choices=EXPENSE_CATEGORY_CHOICES)
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    payment_method = models.CharField(
        max_length=32, choices=EXPENSE_PAYMENT_METHOD_CHOICES
    )
    reference = models.CharField(max_length=120, blank=True, default="")
    note = models.TextField(blank=True, default="")
    retry_uuid = models.UUIDField(unique=True)
    request_fingerprint = models.CharField(max_length=64)
    recorded_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="daily_expenses_recorded"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-expense_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="daily_expense_amount_positive"
            )
        ]
        indexes = [
            models.Index(fields=["branch", "-expense_date"]),
            models.Index(fields=["expense_date", "category"]),
        ]

    def __str__(self):
        return f"{self.expense_date} {self.category} {self.amount}"
