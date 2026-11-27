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
