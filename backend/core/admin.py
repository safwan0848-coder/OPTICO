from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import (
    Branch,
    BranchStock,
    Customer,
    Prescription,
    Product,
    ProductImage,
    ProductVariant,
    StockMovement,
    StockTransfer,
    StockTransferEvent,
    StockTransferLine,
    User,
)


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "is_active")
    search_fields = ("code", "name")
    list_filter = ("is_active",)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "role", "branch")}),
        (
            "Permissions",
            {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
        ),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "role", "branch", "password1", "password2"),
            },
        ),
    )
    list_display = ("email", "full_name", "role", "branch", "is_active")
    list_filter = ("role", "is_active", "branch")
    search_fields = ("email", "full_name")
    ordering = ("email",)


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "phone",
        "email",
        "originating_branch",
        "created_at",
        "is_active",
    )
    search_fields = ("name", "phone", "email")
    list_filter = ("originating_branch", "is_active")
    readonly_fields = ("created_at", "updated_at", "created_by", "updated_by")


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "customer",
        "branch",
        "prescription_date",
        "source",
        "created_by",
        "supersedes",
    )
    list_filter = ("branch", "source", "prescription_date")
    search_fields = ("customer__name", "customer__phone", "notes")
    readonly_fields = ("created_by", "created_at", "updated_at")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "category", "brand", "sell_price", "is_active")
    search_fields = ("sku", "name", "brand")


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "product", "barcode", "is_active")
    search_fields = ("sku", "barcode", "name", "product__name")


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    list_display = ("product", "position", "alt_text", "created_at")
    search_fields = ("product__sku", "product__name", "alt_text")


@admin.register(BranchStock)
class BranchStockAdmin(admin.ModelAdmin):
    list_display = (
        "branch",
        "product",
        "variant",
        "quantity_on_hand",
        "reorder_level",
    )
    list_filter = ("branch",)
    search_fields = ("product__sku", "product__name", "variant__sku")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        "posted_at",
        "branch",
        "product",
        "variant",
        "entry_type",
        "quantity_added",
        "balance_after",
        "actor",
        "reference",
    )
    list_filter = ("branch", "entry_type")
    search_fields = (
        "product__sku",
        "product__name",
        "variant__sku",
        "reference",
        "actor__email",
    )
    readonly_fields = ("posted_at", "idempotency_key")


class StockTransferLineInline(admin.TabularInline):
    model = StockTransferLine
    extra = 0
    fields = (
        "product",
        "variant",
        "quantity_requested",
        "quantity_approved",
        "quantity_dispatched",
        "quantity_received",
        "quantity_discrepancy",
    )
    readonly_fields = (
        "quantity_requested",
        "quantity_approved",
        "quantity_dispatched",
        "quantity_received",
        "quantity_discrepancy",
    )


@admin.register(StockTransfer)
class StockTransferAdmin(admin.ModelAdmin):
    inlines = (StockTransferLineInline,)
    list_display = (
        "reference",
        "source_branch",
        "destination_branch",
        "status",
        "requested_by",
        "requested_at",
        "dispatched_at",
        "received_at",
    )
    list_filter = ("status", "source_branch", "destination_branch")
    search_fields = (
        "reference",
        "external_reference",
        "source_branch__code",
        "destination_branch__code",
        "lines__product__sku",
        "lines__variant__sku",
    )
    readonly_fields = (
        "reference",
        "requested_at",
        "approved_at",
        "dispatched_at",
        "received_at",
        "cancelled_at",
        "updated_at",
        "retry_uuid",
        "request_fingerprint",
    )


@admin.register(StockTransferEvent)
class StockTransferEventAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "transfer",
        "action",
        "from_status",
        "to_status",
        "actor",
    )
    list_filter = ("action", "to_status")
    search_fields = ("transfer__reference", "actor__email", "reference")
    readonly_fields = ("created_at", "retry_uuid", "request_fingerprint", "details")
