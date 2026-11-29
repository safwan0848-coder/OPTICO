"""Milestone 1 acceptance checks for JWT login and branch-wise stock visibility."""
from datetime import date, datetime, time as datetime_time, timedelta
from decimal import Decimal
from io import BytesIO
import json
import tempfile
import threading
import time
import uuid
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import Sum
from django.test import TestCase, TransactionTestCase
from django.test.utils import override_settings
from django.utils import timezone
from PIL import Image
from openpyxl import Workbook, load_workbook
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from .models import (
    Branch,
    BranchStock,
    CatalogBarcode,
    CANCELLATION_REASON_CUSTOMER_REQUEST,
    FULFILLMENT_EXTERNAL,
    ORDER_AWAITING_SOURCING,
    ORDER_DELIVERED,
    ORDER_FITTING,
    ORDER_READY,
    ORDER_RECEIVED,
    ORDER_SENT_TO_LAB,
    Order,
    OrderLine,
    OrderStatusEvent,
    PendingSourcing,
    PosInvoice,
    PosInvoiceLine,
    PosPaymentBatch,
    PosPayment,
    Customer,
    CustomerReturn,
    Prescription,
    Product,
    ProductImage,
    ProductVariant,
    StockImportBatch,
    StockImportBatchRow,
    StockMovement,
    StockTransfer,
    StockTransferEvent,
    Supplier,
    VENDOR_PAYMENT_CASH,
    VENDOR_PAYMENT_SUPPLIER_CREDIT,
    VendorBill,
    VendorBillLine,
    VendorBillPayment,
    VendorBillReceipt,
    StockTransferLine,
    User,
    ROLE_MANAGER,
    ROLE_STAFF,
    ROLE_SUPER_ADMIN,
    ENTRY_SUPPLIER_RETURN,
    EXPENSE_CATEGORY_MARKETING,
    EXPENSE_CATEGORY_RENT,
    EXPENSE_PAYMENT_BANK_TRANSFER,
    EXPENSE_PAYMENT_UPI,
    DailyExpense,
    Promotion,
    PromotionItem,
    SUPPLIER_RETURN_REASON_DEFECTIVE,
    SUPPLIER_RETURN_REASON_WRONG_ITEM,
    SupplierReturnBatch,
    SupplierReturnCredit,
    SupplierReturnLine,
    REFUND_METHOD_SPLIT,
    REFUND_REASON_CUSTOMER_REQUEST,
    REFUND_REASON_INVOICE_CANCELLATION,
    SPLIT_TENDER_POLICY_ORIGINAL_MODES,
    InvoiceCancellation,
    PosRefund,
    PosRefundBatch,
)
from .barcode_service import assign_generated_barcode
from .code128 import code128_svg, decode_svg
from .excel_import_service import (
    TEMPLATE_HEADERS,
    movement_idempotency_key,
    resolve_item,
)


class MilestoneOneAuthTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = "StaffA@12345"
        cls.branch_a = Branch.objects.create(code="A", name="Branch A")
        cls.user = User.objects.create_user(
            email="staff.a@optico.local",
            password=cls.password,
            full_name="Branch A Staff",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )

    def test_login_returns_jwt_and_branch_context(self):
        response = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": self.password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["email"], self.user.email)
        self.assertEqual(response.data["user"]["role"], ROLE_STAFF)
        self.assertEqual(response.data["user"]["branch"]["code"], "A")

    def test_invalid_password_is_rejected(self):
        response = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_requires_jwt(self):
        unauthenticated = self.client.get("/api/auth/me/")
        self.assertEqual(unauthenticated.status_code, status.HTTP_401_UNAUTHORIZED)

        login = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": self.password},
            format="json",
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["branch"]["code"], "A")


class BranchStockVisibilityTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="A", name="Branch A")
        cls.branch_b = Branch.objects.create(code="B", name="Branch B")
        cls.product = Product.objects.create(
            sku="OPT-SAMPLE-001",
            name="Sample Frame",
            sell_price=Decimal("4990.00"),
        )
        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a, product=cls.product, quantity_on_hand=5
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b, product=cls.product, quantity_on_hand=3
        )

        cls.staff_a = User.objects.create_user(
            "staff.a@optico.local", "StaffA@12345", full_name="A Staff",
            role=ROLE_STAFF, branch=cls.branch_a,
        )
        cls.staff_b = User.objects.create_user(
            "staff.b@optico.local", "StaffB@12345", full_name="B Staff",
            role=ROLE_STAFF, branch=cls.branch_b,
        )
        cls.manager_a = User.objects.create_user(
            "manager.a@optico.local", "ManagerA@12345", full_name="A Manager",
            role=ROLE_MANAGER, branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "admin@optico.local", "Admin@12345", full_name="Head Office",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def test_staff_a_sees_only_branch_a_stock(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        response = self.client.get("/api/stock/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["branch"]["code"], "A")
        self.assertEqual(response.data[0]["product"]["sku"], "OPT-SAMPLE-001")
        self.assertEqual(response.data[0]["quantity_on_hand"], 5)

    def test_staff_b_sees_only_branch_b_stock(self):
        self.authenticate("staff.b@optico.local", "StaffB@12345")
        response = self.client.get("/api/stock/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["branch"]["code"], "B")
        self.assertEqual(response.data[0]["quantity_on_hand"], 3)

    def test_manager_is_also_branch_scoped(self):
        self.authenticate("manager.a@optico.local", "ManagerA@12345")
        response = self.client.get("/api/stock/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual([row["branch"]["code"] for row in response.data], ["A"])

    def test_staff_branch_override_is_rejected(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        for override in ("B", str(self.branch_b.pk), "all"):
            with self.subTest(override=override):
                response = self.client.get("/api/stock/", {"branch": override})
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_staff_can_request_own_branch_explicitly(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        response = self.client.get("/api/stock/", {"branch": "A"})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)

    def test_staff_cannot_read_other_branch_stock_detail(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        response = self.client.get(f"/api/stock/{self.stock_b.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        own = self.client.get(f"/api/stock/{self.stock_a.pk}/")
        self.assertEqual(own.status_code, status.HTTP_200_OK)
        self.assertEqual(own.data["quantity_on_hand"], 5)

    def test_super_admin_sees_both_branches(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.get("/api/stock/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        rows = {row["branch"]["code"]: row["quantity_on_hand"] for row in response.data}
        self.assertEqual(rows, {"A": 5, "B": 3})

    def test_super_admin_can_filter_one_branch(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.get("/api/stock/", {"branch": "B"})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["branch"]["code"], "B")
        self.assertEqual(response.data[0]["quantity_on_hand"], 3)

    def test_branch_list_is_scoped(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        staff_response = self.client.get("/api/branches/")
        self.assertEqual(staff_response.status_code, status.HTTP_200_OK)
        self.assertEqual([row["code"] for row in staff_response.data], ["A"])

        self.authenticate("admin@optico.local", "Admin@12345")
        admin_response = self.client.get("/api/branches/")
        self.assertEqual(admin_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            sorted(row["code"] for row in admin_response.data), ["A", "B"]
        )


class BranchManagementApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch = Branch.objects.create(
            code="OLD", name="Old Branch", invoice_prefix="OLD"
        )
        cls.staff = User.objects.create_user(
            "branch.staff@optico.local",
            "StaffA@12345",
            full_name="Branch Staff",
            role=ROLE_STAFF,
            branch=cls.branch,
        )
        cls.manager = User.objects.create_user(
            "branch.manager@optico.local",
            "ManagerA@12345",
            full_name="Branch Manager",
            role=ROLE_MANAGER,
            branch=cls.branch,
        )
        cls.admin = User.objects.create_superuser(
            "branch.admin@optico.local",
            "Admin@12345",
            full_name="Branch Admin",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {response.data['access']}"
        )

    def test_super_admin_can_create_edit_and_reactivate_branch(self):
        self.authenticate("branch.admin@optico.local", "Admin@12345")
        created = self.client.post(
            "/api/branches/",
            {
                "code": "  north-2 ",
                "name": "North Optical",
                "address": "12 Sample Road",
                "phone": "+91 90000 00000",
            },
            format="json",
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        branch_id = created.data["id"]
        self.assertEqual(created.data["code"], "NORTH-2")
        self.assertEqual(created.data["invoice_prefix"], "N")
        self.assertEqual(created.data["suggested_invoice_prefix"], "N")

        updated = self.client.patch(
            f"/api/branches/{branch_id}/",
            {"invoice_prefix": " n2 ", "address": "Updated address"},
            format="json",
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.data)
        self.assertEqual(updated.data["invoice_prefix"], "N2")
        self.assertEqual(updated.data["address"], "Updated address")

        deactivated = self.client.patch(
            f"/api/branches/{branch_id}/", {"is_active": False}, format="json"
        )
        self.assertEqual(deactivated.status_code, status.HTTP_200_OK)
        self.assertFalse(deactivated.data["is_active"])
        self.assertNotIn(
            branch_id, [row["id"] for row in self.client.get("/api/branches/").data]
        )
        self.assertIn(
            branch_id,
            [
                row["id"]
                for row in self.client.get(
                    "/api/branches/", {"include_inactive": "true"}
                ).data
            ],
        )

        reactivated = self.client.patch(
            f"/api/branches/{branch_id}/", {"is_active": True}, format="json"
        )
        self.assertEqual(reactivated.status_code, status.HTTP_200_OK)
        self.assertTrue(reactivated.data["is_active"])

    def test_duplicate_code_and_invoice_prefix_are_rejected(self):
        self.authenticate("branch.admin@optico.local", "Admin@12345")
        duplicate_code = self.client.post(
            "/api/branches/",
            {"code": "old", "name": "Another Branch", "invoice_prefix": "X"},
            format="json",
        )
        self.assertEqual(duplicate_code.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("code", duplicate_code.data)

        duplicate_prefix = self.client.post(
            "/api/branches/",
            {"code": "NEW", "name": "New Branch", "invoice_prefix": "old"},
            format="json",
        )
        self.assertEqual(duplicate_prefix.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("invoice_prefix", duplicate_prefix.data)

    def test_manager_and_staff_cannot_write_branches(self):
        payload = {"code": "NEW", "name": "New Branch", "invoice_prefix": "NEW"}
        for email, password in (
            ("branch.manager@optico.local", "ManagerA@12345"),
            ("branch.staff@optico.local", "StaffA@12345"),
        ):
            with self.subTest(email=email):
                self.authenticate(email, password)
                self.assertEqual(
                    self.client.post("/api/branches/", payload, format="json").status_code,
                    status.HTTP_403_FORBIDDEN,
                )
                self.assertEqual(
                    self.client.patch(
                        f"/api/branches/{self.branch.pk}/",
                        {"is_active": False},
                        format="json",
                    ).status_code,
                    status.HTTP_403_FORBIDDEN,
                )


class ModelConstraintTests(TestCase):
    def test_one_stock_row_per_branch_and_product(self):
        branch = Branch.objects.create(code="A", name="Branch A")
        product = Product.objects.create(sku="SKU-1", name="Product")
        BranchStock.objects.create(branch=branch, product=product, quantity_on_hand=1)
        with self.assertRaises(Exception):
            BranchStock.objects.create(
                branch=branch, product=product, quantity_on_hand=2
            )


class ProductCatalogApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="A", name="Branch A")
        cls.branch_b = Branch.objects.create(code="B", name="Branch B")
        cls.product = Product.objects.create(
            sku="OPT-FRAME-001",
            barcode="8900000000011",
            name="Ray-Ban Clubmaster",
            category="Frames",
            brand="Ray-Ban",
            sell_price=Decimal("4990.00"),
            gst_rate=Decimal("18.00"),
        )
        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.product,
            quantity_on_hand=5,
            reorder_level=2,
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b,
            product=cls.product,
            quantity_on_hand=3,
            reorder_level=2,
        )
        cls.staff = User.objects.create_user(
            "staff.a@optico.local",
            "StaffA@12345",
            full_name="A Staff",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager = User.objects.create_user(
            "manager.a@optico.local",
            "ManagerA@12345",
            full_name="A Manager",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "admin@optico.local",
            "Admin@12345",
            full_name="Head Office",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def product_payload(self, **overrides):
        payload = {
            "sku": "OPT-LENS-002",
            "barcode": "8900000000028",
            "name": "Essilor Crizal Lens",
            "category": "Lenses",
            "brand": "Essilor",
            "sell_price": "1250.00",
            "gst_rate": "18.00",
            "is_active": True,
        }
        payload.update(overrides)
        return payload

    def test_catalog_requires_authentication(self):
        response = self.client.get("/api/products/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_staff_can_list_shared_catalog_with_own_branch_stock(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        response = self.client.get("/api/products/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)
        row = response.data[0]
        self.assertEqual(row["sku"], "OPT-FRAME-001")
        self.assertEqual(row["barcode"], "8900000000011")
        self.assertEqual(row["stock_on_hand"], 5)
        self.assertEqual(row["name"], "Ray-Ban Clubmaster")

    def test_super_admin_sees_combined_stock_on_hand(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.get("/api/products/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data[0]["stock_on_hand"], 8)

    def test_search_by_name_sku_barcode_and_brand(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        for query in ("Clubmaster", "opt-frame-001", "8900000000011", "ray-ban"):
            with self.subTest(query=query):
                response = self.client.get("/api/products/", {"q": query})
                self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
                self.assertEqual(len(response.data), 1)
                self.assertEqual(response.data[0]["id"], self.product.pk)

    def test_search_filters_and_no_results(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        filters = [
            {"category": "Frames"},
            {"brand": "ray-ban"},
            {"status": "active"},
        ]
        for params in filters:
            with self.subTest(params=params):
                response = self.client.get("/api/products/", params)
                self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
                self.assertEqual(len(response.data), 1)

        empty = self.client.get("/api/products/", {"q": "does-not-exist"})
        self.assertEqual(empty.status_code, status.HTTP_200_OK)
        self.assertEqual(empty.data, [])

    def test_staff_and_manager_cannot_create_products(self):
        for email, password in (
            ("staff.a@optico.local", "StaffA@12345"),
            ("manager.a@optico.local", "ManagerA@12345"),
        ):
            with self.subTest(email=email):
                self.authenticate(email, password)
                response = self.client.post(
                    "/api/products/", self.product_payload(), format="json"
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(Product.objects.count(), 1)

    def test_super_admin_can_create_product(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.post(
            "/api/products/", self.product_payload(), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["sku"], "OPT-LENS-002")
        self.assertEqual(response.data["barcode"], "8900000000028")
        self.assertEqual(response.data["stock_on_hand"], 0)

        listing = self.client.get("/api/products/")
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(len(listing.data), 2)
        self.assertIn("OPT-LENS-002", [row["sku"] for row in listing.data])

    def test_duplicate_sku_is_rejected_case_insensitively(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.post(
            "/api/products/",
            self.product_payload(sku="opt-frame-001", barcode=""),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("sku", response.data)

    def test_duplicate_barcode_is_rejected(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.post(
            "/api/products/",
            self.product_payload(barcode="8900000000011"),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("barcode", response.data)

    def test_blank_barcode_is_generated_and_distinct(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        first = self.client.post(
            "/api/products/", self.product_payload(barcode=""), format="json"
        )
        second = self.client.post(
            "/api/products/",
            self.product_payload(sku="OPT-LENS-003", barcode=""),
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.data)
        self.assertTrue(first.data["barcode"])
        self.assertTrue(second.data["barcode"])
        self.assertNotEqual(first.data["barcode"], second.data["barcode"])

    def test_super_admin_can_edit_product_without_changing_stock(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.patch(
            f"/api/products/{self.product.pk}/",
            {
                "name": "Ray-Ban Clubmaster Classic",
                "sell_price": "5250.00",
                "quantity_on_hand": 999,
                "stock_on_hand": 999,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.product.refresh_from_db()
        self.stock_a.refresh_from_db()
        self.stock_b.refresh_from_db()
        self.assertEqual(self.product.name, "Ray-Ban Clubmaster Classic")
        self.assertEqual(self.product.sell_price, Decimal("5250.00"))
        self.assertEqual(self.stock_a.quantity_on_hand, 5)
        self.assertEqual(self.stock_b.quantity_on_hand, 3)
        self.assertEqual(response.data["stock_on_hand"], 8)

    def test_staff_cannot_edit_product(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        response = self.client.patch(
            f"/api/products/{self.product.pk}/",
            {"name": "Unauthorized rename"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, "Ray-Ban Clubmaster")

    def test_invalid_gst_is_rejected(self):
        self.authenticate("admin@optico.local", "Admin@12345")
        response = self.client.post(
            "/api/products/", self.product_payload(gst_rate="150.00"), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("gst_rate", response.data)

    def test_facets_are_scoped_and_include_catalog_stats(self):
        self.authenticate("staff.a@optico.local", "StaffA@12345")
        response = self.client.get("/api/products/facets/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["categories"], ["Frames"])
        self.assertEqual(response.data["brands"], ["Ray-Ban"])
        self.assertEqual(
            response.data["stats"],
            {
                "total": 1,
                "active": 1,
                "in_stock": 1,
                "catalog_value": "24950.00",
            },
        )

        self.authenticate("admin@optico.local", "Admin@12345")
        admin_response = self.client.get("/api/products/facets/")
        self.assertEqual(admin_response.status_code, status.HTTP_200_OK)
        self.assertEqual(admin_response.data["stats"]["catalog_value"], "39920.00")


class ProductMediaAndVariantApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch = Branch.objects.create(code="A", name="Branch A")
        cls.staff = User.objects.create_user(
            "image.staff@optico.local",
            "StaffA@12345",
            full_name="Image Staff",
            role=ROLE_STAFF,
            branch=cls.branch,
        )
        cls.admin = User.objects.create_superuser(
            "image.admin@optico.local",
            "Admin@12345",
            full_name="Image Admin",
            role=ROLE_SUPER_ADMIN,
        )

    def setUp(self):
        self.temp_media = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_media.cleanup)
        override = override_settings(MEDIA_ROOT=self.temp_media.name)
        override.enable()
        self.addCleanup(override.disable)

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    @staticmethod
    def png_upload(name="product.png", size=(16, 12)):
        output = BytesIO()
        Image.new("RGB", size, color=(14, 99, 152)).save(output, format="PNG")
        return SimpleUploadedFile(name, output.getvalue(), content_type="image/png")

    def payload(self, **overrides):
        data = {
            "name": "Variant Frame",
            "sku": "VARIANT-FRAME",
            "barcode": "9900000000001",
            "category": "Frames",
            "brand": "Optico Demo",
            "sell_price": "1250.00",
            "gst_rate": "5.00",
            "is_active": "true",
        }
        data.update(overrides)
        return data

    def test_upload_persists_and_is_served_from_media_url(self):
        self.authenticate(self.admin)
        response = self.client.post(
            "/api/products/",
            self.payload(image=self.png_upload()),
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        product = Product.objects.get(pk=response.data["id"])
        self.assertTrue(product.image.name.startswith("catalog/products/"))
        self.assertNotIn("product.png", product.image.name)
        self.assertTrue(product.image.storage.exists(product.image.name))
        with product.image.open("rb") as saved:
            self.assertTrue(saved.read().startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn("/media/catalog/products/", response.data["image"])

    def test_product_gallery_upload_persists_up_to_four_product_images(self):
        self.authenticate(self.admin)
        response = self.client.post(
            "/api/products/",
            self.payload(
                images=[
                    self.png_upload(f"catalog-{index}.png", size=(16 + index, 12))
                    for index in range(4)
                ]
            ),
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(len(response.data["gallery"]), 4)
        self.assertTrue(response.data["gallery"][0]["is_primary"])
        self.assertFalse(response.data["gallery"][1]["is_primary"])
        self.assertEqual(ProductImage.objects.filter(product_id=response.data["id"]).count(), 3)
        self.assertTrue(all("/media/catalog/products/" in image["url"] for image in response.data["gallery"]))

        too_many = self.client.post(
            "/api/products/",
            self.payload(
                sku="TOO-MANY-IMAGES",
                barcode="",
                images=[
                    self.png_upload(f"extra-{index}.png")
                    for index in range(5)
                ],
            ),
            format="multipart",
        )
        self.assertEqual(too_many.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("images", too_many.data)

    def test_image_validation_rejects_empty_oversized_corrupt_and_renamed_files(self):
        self.authenticate(self.admin)
        invalid = [
            SimpleUploadedFile("empty.png", b"", content_type="image/png"),
            SimpleUploadedFile(
                "large.png",
                b"x" * (5 * 1024 * 1024 + 1),
                content_type="image/png",
            ),
            SimpleUploadedFile("corrupt.png", b"not really png", content_type="image/png"),
            SimpleUploadedFile("renamed.jpg", b"plain text", content_type="image/jpeg"),
            SimpleUploadedFile("vector.svg", b"<svg/>", content_type="image/svg+xml"),
        ]
        for index, upload in enumerate(invalid):
            with self.subTest(filename=upload.name):
                response = self.client.post(
                    "/api/products/",
                    self.payload(
                        sku=f"BAD-IMAGE-{index}",
                        barcode="",
                        image=upload,
                    ),
                    format="multipart",
                )
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.data
                )
                self.assertIn("image", response.data)
        self.assertFalse(Product.objects.exists())

    def test_variant_create_search_and_atomic_row_validation(self):
        self.authenticate(self.admin)
        variants = [
            {
                "name": "Tortoise / 50-22",
                "sku": "VARIANT-FRAME-TOR-50",
                "barcode": "9900000000002",
                "attributes": {"color": "Tortoise", "eye_size": "50"},
                "sell_price": "1250.00",
                "gst_rate": "5.00",
            },
            {
                "name": "Matte Navy / 52-20",
                "sku": "VARIANT-FRAME-NAV-52",
                "barcode": "9900000000003",
                "attributes": {"color": "Matte Navy", "eye_size": "52"},
                "sell_price": "1299.00",
                "gst_rate": "5.00",
            },
        ]
        response = self.client.post(
            "/api/products/",
            self.payload(variants=__import__("json").dumps(variants)),
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        product_id = response.data["id"]
        detail = self.client.get(f"/api/products/{product_id}/")
        self.assertEqual(len(detail.data["saved_variants"]), 2)
        search = self.client.get("/api/products/", {"q": "9900000000003"})
        self.assertEqual([item["id"] for item in search.data], [product_id])

        invalid = [
            variants[0],
            {**variants[1], "sku": "VARIANT-FRAME-OTHER", "attributes": variants[0]["attributes"]},
        ]
        failed = self.client.post(
            "/api/products/",
            self.payload(sku="INVALID-PARENT", barcode="", variants=__import__("json").dumps(invalid)),
            format="multipart",
        )
        self.assertEqual(failed.status_code, status.HTTP_400_BAD_REQUEST, failed.data)
        self.assertIn("variants", failed.data)
        self.assertFalse(Product.objects.filter(sku="INVALID-PARENT").exists())

    def test_zero_variants_and_duplicate_variant_identifiers_are_rejected(self):
        self.authenticate(self.admin)
        for sku, variants in (
            ("EMPTY-VARIANTS", []),
            (
                "DUPLICATE-VARIANTS",
                [
                    {
                        "name": "Black",
                        "sku": "DUP-VAR-1",
                        "barcode": "9900000000091",
                        "attributes": {"color": "Black"},
                    },
                    {
                        "name": "Blue",
                        "sku": "DUP-VAR-1",
                        "barcode": "9900000000091",
                        "attributes": {"color": "Blue"},
                    },
                ],
            ),
        ):
            response = self.client.post(
                "/api/products/",
                self.payload(sku=sku, barcode="", variants=__import__("json").dumps(variants)),
                format="multipart",
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Product.objects.exists())

    def test_edit_keeps_image_without_reupload_and_replaces_or_removes_it(self):
        self.authenticate(self.admin)
        created = self.client.post(
            "/api/products/",
            self.payload(image=self.png_upload()),
            format="multipart",
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        product_id = created.data["id"]
        old_name = Product.objects.get(pk=product_id).image.name
        unchanged = self.client.patch(
            f"/api/products/{product_id}/",
            {"name": "Updated without image change"},
            format="json",
        )
        self.assertEqual(unchanged.status_code, status.HTTP_200_OK)
        self.assertEqual(Product.objects.get(pk=product_id).image.name, old_name)
        self.assertTrue(self.client.get(unchanged.data["image"]).content)

        rejected = self.client.patch(
            f"/api/products/{product_id}/",
            {
                "name": "Must not persist",
                "image": SimpleUploadedFile(
                    "bad.png", b"not an image", content_type="image/png"
                ),
            },
            format="multipart",
        )
        self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)
        saved_after_rejection = Product.objects.get(pk=product_id)
        self.assertEqual(saved_after_rejection.name, "Updated without image change")
        self.assertEqual(saved_after_rejection.image.name, old_name)

        with self.captureOnCommitCallbacks(execute=True):
            replaced = self.client.patch(
                f"/api/products/{product_id}/",
                {"image": self.png_upload("replacement.png", size=(20, 20))},
                format="multipart",
            )
        self.assertEqual(replaced.status_code, status.HTTP_200_OK, replaced.data)
        product = Product.objects.get(pk=product_id)
        self.assertNotEqual(product.image.name, old_name)
        self.assertFalse(product.image.storage.exists(old_name))
        replacement_name = product.image.name
        with product.image.open("rb") as saved:
            self.assertTrue(saved.read().startswith(b"\x89PNG\r\n\x1a\n"))

        with self.captureOnCommitCallbacks(execute=True):
            removed = self.client.patch(
                f"/api/products/{product_id}/",
                {"remove_image": "true"},
                format="multipart",
            )
        self.assertEqual(removed.status_code, status.HTTP_200_OK, removed.data)
        self.assertFalse(removed.data["image"])
        self.assertFalse(product.image.storage.exists(replacement_name))

    def test_staff_cannot_upload_replace_or_remove_images(self):
        product = Product.objects.create(sku="STAFF-IMAGE", name="Protected image")
        self.authenticate(self.staff)
        upload = self.client.patch(
            f"/api/products/{product.pk}/",
            {"image": self.png_upload()},
            format="multipart",
        )
        removal = self.client.patch(
            f"/api/products/{product.pk}/",
            {"remove_image": "true"},
            format="multipart",
        )
        self.assertEqual(upload.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(removal.status_code, status.HTTP_403_FORBIDDEN)
        product.refresh_from_db()
        self.assertFalse(product.image)


class ProductVariantPersistenceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="A", name="Branch A")
        cls.branch_b = Branch.objects.create(code="B", name="Branch B")
        cls.admin = User.objects.create_superuser(
            "stable.admin@optico.local",
            "Admin@12345",
            full_name="Stability Admin",
            role=ROLE_SUPER_ADMIN,
        )
        cls.staff = User.objects.create_user(
            "stable.staff@optico.local",
            "StaffA@12345",
            full_name="Stability Staff",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )

    def setUp(self):
        self.temp_media = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_media.cleanup)
        override = override_settings(MEDIA_ROOT=self.temp_media.name)
        override.enable()
        self.addCleanup(override.disable)

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    @staticmethod
    def png_upload(name="product.png", size=(16, 12)):
        output = BytesIO()
        Image.new("RGB", size, color=(22, 108, 164)).save(output, format="PNG")
        return SimpleUploadedFile(name, output.getvalue(), content_type="image/png")

    def create_product(self, sku, barcode_prefix, name="Stability frame"):
        self.authenticate(self.admin)
        variants = [
            {
                "name": "Black / 50",
                "sku": f"{sku}-BLK50",
                "barcode": f"{barcode_prefix}0001",
                "attributes": {"color": "Black", "size": "50"},
                "sell_price": "1250.00",
                "gst_rate": "5.00",
            },
            {
                "name": "Navy / 52",
                "sku": f"{sku}-NAV52",
                "barcode": f"{barcode_prefix}0002",
                "attributes": {"color": "Navy", "size": "52"},
                "sell_price": "1299.00",
                "gst_rate": "5.00",
            },
        ]
        created = self.client.post(
            "/api/products/",
            {
                "name": name,
                "sku": sku,
                "barcode": f"{barcode_prefix}0000",
                "category": "Frames",
                "brand": "Synthetic QA",
                "sell_price": "1250.00",
                "gst_rate": "5.00",
                "images": [
                    self.png_upload(f"{sku}-one.png"),
                    self.png_upload(f"{sku}-two.png", size=(18, 14)),
                ],
                "variants": json.dumps(variants),
            },
            format="multipart",
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        product_id = created.data["id"]
        product = Product.objects.get(pk=product_id)
        BranchStock.objects.create(
            branch=self.branch_a,
            product=product,
            quantity_on_hand=7,
            reorder_level=2,
        )
        BranchStock.objects.create(
            branch=self.branch_b,
            product=product,
            quantity_on_hand=3,
            reorder_level=1,
        )
        return product_id, product, variants

    def detail(self, product_id):
        return self.client.get(f"/api/products/{product_id}/")

    def snapshot(self, product):
        product.refresh_from_db()
        return {
            "name": product.name,
            "image": product.image.name,
            "gallery": list(
                ProductImage.objects.filter(product=product)
                .order_by("id")
                .values_list("id", "image", "position")
            ),
            "stock": list(
                BranchStock.objects.filter(product=product)
                .order_by("id")
                .values_list("id", "quantity_on_hand", "reorder_level", "updated_at")
            ),
            "variants": list(
                ProductVariant.objects.filter(product=product)
                .order_by("id")
                .values_list("id", "sku", "barcode", "attributes", "combination_key")
            ),
        }

    def detail_variant_ids(self, product_id):
        detail = self.detail(product_id)
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        return [row["id"] for row in detail.data["saved_variants"]]

    def test_image_replacement_and_product_only_edits_preserve_variant_ids(self):
        product_id, product, _ = self.create_product("STAB-IMAGE", "9911")
        ids_before = self.detail_variant_ids(product_id)
        self.assertEqual(len(ids_before), 2)
        before = self.snapshot(product)

        with self.captureOnCommitCallbacks(execute=True):
            replaced = self.client.patch(
                f"/api/products/{product_id}/",
                {"image": self.png_upload("replacement.png", size=(20, 18))},
                format="multipart",
            )
        self.assertEqual(replaced.status_code, status.HTTP_200_OK, replaced.data)
        self.assertEqual(self.detail_variant_ids(product_id), ids_before)
        after_image = self.snapshot(product)
        self.assertNotEqual(after_image["image"], before["image"])
        self.assertEqual(after_image["gallery"], before["gallery"])
        self.assertEqual(after_image["stock"], before["stock"])
        self.assertEqual(after_image["variants"], before["variants"])

        product_only = self.client.patch(
            f"/api/products/{product_id}/",
            {"name": "Stability frame updated", "brand": "Synthetic QA 2"},
            format="json",
        )
        self.assertEqual(product_only.status_code, status.HTTP_200_OK, product_only.data)
        self.assertEqual(self.detail_variant_ids(product_id), ids_before)
        after_product_only = self.snapshot(product)
        self.assertEqual(after_product_only["name"], "Stability frame updated")
        self.assertEqual(after_product_only["image"], after_image["image"])
        self.assertEqual(after_product_only["gallery"], before["gallery"])
        self.assertEqual(after_product_only["stock"], before["stock"])
        self.assertEqual(after_product_only["variants"], before["variants"])

        self.authenticate(self.staff)
        denied = self.client.patch(
            f"/api/products/{product_id}/",
            {
                "name": "Staff must not write",
                "image": self.png_upload("staff.png"),
                "variants": json.dumps([]),
            },
            format="multipart",
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN, denied.data)
        self.assertEqual(self.snapshot(product), after_product_only)

    def test_resending_unchanged_variants_preserves_both_ids(self):
        product_id, product, _ = self.create_product("STAB-RESEND", "9922")
        detail = self.detail(product_id)
        ids_before = [row["id"] for row in detail.data["saved_variants"]]
        rows = [dict(row) for row in detail.data["saved_variants"]]
        before = self.snapshot(product)

        response = self.client.patch(
            f"/api/products/{product_id}/",
            {"variants": rows},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(self.detail_variant_ids(product_id), ids_before)
        after = self.snapshot(product)
        self.assertEqual(after["variants"], before["variants"])
        self.assertEqual(after["gallery"], before["gallery"])
        self.assertEqual(after["stock"], before["stock"])

    def test_edited_variant_keeps_id_and_one_new_variant_is_created(self):
        product_id, product, _ = self.create_product("STAB-EDIT", "9933")
        detail = self.detail(product_id)
        rows = [dict(row) for row in detail.data["saved_variants"]]
        first_id = rows[0]["id"]
        second_id = rows[1]["id"]
        edited_sku = "STAB-EDIT-BLK50-V2"
        rows[0]["sku"] = edited_sku
        rows[0]["attributes"] = {"color": "Ink", "size": "50"}
        rows.append(
            {
                "name": "Grey / 54",
                "sku": "STAB-EDIT-GRY54",
                "barcode": "99330003",
                "attributes": {"color": "Grey", "size": "54"},
                "sell_price": "1399.00",
                "gst_rate": "5.00",
            }
        )

        response = self.client.patch(
            f"/api/products/{product_id}/",
            {"variants": rows},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        after_detail = self.detail(product_id)
        by_sku = {
            row["sku"]: row for row in after_detail.data["saved_variants"]
        }
        self.assertEqual(len(by_sku), 3)
        self.assertEqual(by_sku[edited_sku]["id"], first_id)
        self.assertEqual(by_sku["STAB-EDIT-NAV52"]["id"], second_id)
        self.assertEqual(
            by_sku[edited_sku]["attributes"], {"color": "ink", "size": "50"}
        )
        self.assertNotIn(by_sku["STAB-EDIT-GRY54"]["id"], {first_id, second_id})
        self.assertEqual(ProductVariant.objects.filter(product_id=product_id).count(), 3)
        self.assertEqual(
            len(set(row["id"] for row in after_detail.data["saved_variants"]) - {first_id, second_id}),
            1,
        )
        self.assertEqual(ProductImage.objects.filter(product_id=product_id).count(), 1)
        self.assertEqual(BranchStock.objects.filter(product_id=product_id).count(), 2)

    def test_explicit_removal_and_rejected_updates_have_no_partial_writes(self):
        product_id, product, _ = self.create_product("STAB-REMOVE", "9944")
        other_id, other_product, _ = self.create_product("STAB-OTHER", "9955")
        detail = self.detail(product_id)
        rows = [dict(row) for row in detail.data["saved_variants"]]
        before = self.snapshot(product)
        foreign_id = ProductVariant.objects.filter(product_id=other_id).first().pk

        foreign_rows = [dict(rows[0]), dict(rows[1])]
        foreign_rows[1]["id"] = foreign_id
        duplicate_rows = [dict(rows[0]), dict(rows[0])]
        unknown_rows = [dict(rows[0]), dict(rows[1])]
        unknown_rows[1]["id"] = 999999
        invalid_rows = [dict(rows[0]), dict(rows[1])]
        invalid_rows[1]["sku"] = ""

        for label, submitted in (
            ("foreign", foreign_rows),
            ("duplicate", duplicate_rows),
            ("unknown", unknown_rows),
            ("invalid", invalid_rows),
        ):
            with self.subTest(case=label):
                response = self.client.patch(
                    f"/api/products/{product_id}/",
                    {
                        "name": "Must not persist",
                        "variants": submitted,
                    },
                    format="json",
                )
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.data
                )
                self.assertIn("variants", response.data)
                self.assertEqual(self.snapshot(product), before)

        with patch(
            "core.serializers.variant_reference_labels",
            return_value=["sale lines"],
        ):
            blocked = self.client.patch(
                f"/api/products/{product_id}/",
                {"variants": []},
                format="json",
            )
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST, blocked.data)
        self.assertIn("sale lines", str(blocked.data))
        self.assertIn("cannot be removed", str(blocked.data))
        self.assertEqual(self.snapshot(product), before)

        multipart_removed = self.client.patch(
            f"/api/products/{product_id}/",
            {"variants": json.dumps([])},
            format="multipart",
        )
        self.assertEqual(
            multipart_removed.status_code, status.HTTP_200_OK, multipart_removed.data
        )
        self.assertEqual(ProductVariant.objects.filter(product_id=product_id).count(), 0)

        removed = self.client.patch(
            f"/api/products/{product_id}/",
            {"variants": []},
            format="json",
        )
        self.assertEqual(removed.status_code, status.HTTP_200_OK, removed.data)
        self.assertEqual(ProductVariant.objects.filter(product_id=product_id).count(), 0)
        after = self.snapshot(product)
        self.assertEqual(after["gallery"], before["gallery"])
        self.assertEqual(after["stock"], before["stock"])
        self.assertEqual(after["image"], before["image"])
        self.assertEqual(
            ProductVariant.objects.filter(product_id=other_id).count(), 2
        )
        self.assertEqual(other_product.sku, "STAB-OTHER")


class StockEntryApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="A", name="Branch A")
        cls.branch_b = Branch.objects.create(code="B", name="Branch B")
        cls.inactive_branch = Branch.objects.create(
            code="X", name="Inactive Branch", is_active=False
        )

        cls.simple = Product.objects.create(
            sku="OPT-STK-SIMPLE",
            barcode="8901111111111",
            name="Simple Frame",
        )
        cls.varied = Product.objects.create(
            sku="OPT-STK-VARIED",
            barcode="8902222222222",
            name="Varied Frame",
        )
        cls.black = ProductVariant.objects.create(
            product=cls.varied,
            name="Black",
            sku="OPT-STK-VARIED-BLK",
            barcode="8903333333333",
            attributes={"color": "black"},
        )
        cls.gold = ProductVariant.objects.create(
            product=cls.varied,
            name="Gold",
            sku="OPT-STK-VARIED-GLD",
            barcode="8904444444444",
            attributes={"color": "gold"},
        )
        cls.new_product = Product.objects.create(
            sku="OPT-STK-NEW", name="New Frame"
        )
        cls.other_product = Product.objects.create(
            sku="OPT-STK-OTHER", name="Other Frame"
        )
        cls.other_variant = ProductVariant.objects.create(
            product=cls.other_product,
            name="Other Blue",
            sku="OPT-STK-OTHER-BLU",
            attributes={"color": "blue"},
        )

        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.simple,
            quantity_on_hand=5,
            reorder_level=2,
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b,
            product=cls.simple,
            quantity_on_hand=2,
            reorder_level=1,
        )

        cls.staff_a = User.objects.create_user(
            "stock.staff.a@optico.local",
            "StaffA@12345",
            full_name="Stock Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_a = User.objects.create_user(
            "stock.manager.a@optico.local",
            "ManagerA@12345",
            full_name="Stock Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "stock.admin@optico.local",
            "Admin@12345",
            full_name="Head Office Stock",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def entry_payload(self, **overrides):
        payload = {
            "product": self.simple.pk,
            "entry_type": "stock_received",
            "quantity": 3,
            "reference": "PO-1001",
            "note": "Synthetic receipt",
            "idempotency_key": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def post_entry(self, payload):
        return self.client.post("/api/stock/entries/", payload, format="json")

    def snapshot(self):
        return {
            "stock": list(
                BranchStock.objects.order_by("id").values_list(
                    "id",
                    "branch_id",
                    "product_id",
                    "variant_id",
                    "quantity_on_hand",
                )
            ),
            "movements": list(
                StockMovement.objects.order_by("id").values_list(
                    "id",
                    "branch_id",
                    "product_id",
                    "variant_id",
                    "entry_type",
                    "quantity_added",
                    "balance_after",
                    "actor_id",
                    "reference",
                    "note",
                    "idempotency_key",
                )
            ),
        }

    def test_opening_stock_creates_once_and_replay_does_not_add_again(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        payload = self.entry_payload(
            product=self.new_product.pk,
            branch="A",
            entry_type="opening_stock",
            quantity=7,
            reference="OPEN-7",
            note="Initial count",
        )
        response = self.post_entry(payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["entry_type"], "opening_stock")
        self.assertEqual(response.data["quantity_added"], 7)
        self.assertEqual(response.data["balance_after"], 7)
        self.assertEqual(response.data["actor"], self.manager_a.email)
        self.assertEqual(response.data["reference"], "OPEN-7")
        self.assertIsNotNone(response.data["posted_at"])

        stock = BranchStock.objects.get(
            branch=self.branch_a,
            product=self.new_product,
            variant__isnull=True,
        )
        self.assertEqual(stock.quantity_on_hand, 7)
        self.assertEqual(StockMovement.objects.count(), 1)

        replay = self.post_entry(payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 7)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_stock_received_adds_three_to_five_and_leaves_other_branch_untouched(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        response = self.post_entry(
            self.entry_payload(branch="A", quantity=3, reference="PO-3")
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["balance_after"], 8)
        self.assertEqual(response.data["entry_type"], "stock_received")

        self.stock_a.refresh_from_db()
        self.stock_b.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 8)
        self.assertEqual(self.stock_b.quantity_on_hand, 2)
        self.assertEqual(StockMovement.objects.count(), 1)
        movement = StockMovement.objects.get()
        self.assertEqual(movement.branch_id, self.branch_a.pk)
        self.assertEqual(movement.quantity_added, 3)
        self.assertEqual(movement.balance_after, 8)
        self.assertEqual(movement.actor_id, self.manager_a.pk)

    def test_barcode_lookup_and_variant_receipt_use_stable_variant_id(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        for query in (self.varied.name, self.varied.sku):
            with self.subTest(query=query):
                search = self.client.get(
                    "/api/stock/items/", {"branch": "A", "q": query}
                )
                self.assertEqual(search.status_code, status.HTTP_200_OK, search.data)
                self.assertEqual(search.data["products"][0]["id"], self.varied.pk)
        lookup = self.client.get(
            "/api/stock/items/", {"branch": "A", "q": self.black.barcode}
        )
        self.assertEqual(lookup.status_code, status.HTTP_200_OK, lookup.data)
        self.assertEqual(len(lookup.data["products"]), 1)
        found = lookup.data["products"][0]
        self.assertEqual(found["id"], self.varied.pk)
        self.assertTrue(found["has_variants"])
        self.assertEqual(
            [variant["id"] for variant in found["variants"]],
            [self.black.pk, self.gold.pk],
        )

        response = self.post_entry(
            self.entry_payload(
                product=self.varied.pk,
                variant=self.black.pk,
                branch="A",
                quantity=4,
                reference="VAR-4",
            )
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["variant"]["id"], self.black.pk)
        self.assertIn("OPT-STK-VARIED-BLK", response.data["item"])

        variant_stock = BranchStock.objects.get(
            branch=self.branch_a, product=self.varied, variant=self.black
        )
        self.assertEqual(variant_stock.quantity_on_hand, 4)
        self.assertFalse(
            BranchStock.objects.filter(
                branch=self.branch_a, product=self.varied, variant=self.gold
            ).exists()
        )
        movement = StockMovement.objects.get()
        self.assertEqual(movement.variant_id, self.black.pk)

    def test_opening_stock_is_rejected_when_branch_item_is_already_established(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        response = self.post_entry(
            self.entry_payload(
                branch="A", entry_type="opening_stock", quantity=1
            )
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("entry_type", response.data)
        self.assertEqual(self.snapshot(), before)

        first = self.post_entry(
            self.entry_payload(
                product=self.new_product.pk,
                branch="A",
                entry_type="opening_stock",
                quantity=2,
            )
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        after_first = self.snapshot()
        second = self.post_entry(
            self.entry_payload(
                product=self.new_product.pk,
                branch="A",
                entry_type="opening_stock",
                quantity=3,
            )
        )
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.snapshot(), after_first)

    def test_invalid_quantities_are_rejected_without_writes(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        cases = [
            {"quantity": 0},
            {"quantity": -1},
            {"quantity": 1.5},
            {"quantity": "3.5"},
            {"quantity": True},
            {"quantity": ""},
            {"quantity": None},
        ]
        for case in cases:
            with self.subTest(case=case):
                payload = self.entry_payload(**case)
                response = self.post_entry(payload)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("quantity", response.data)
                self.assertEqual(self.snapshot(), before)
        missing = self.entry_payload()
        missing.pop("quantity")
        response = self.post_entry(missing)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", response.data)
        self.assertEqual(self.snapshot(), before)

    def test_invalid_product_variant_pairs_are_rejected_without_writes(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        cases = [
            {"product": self.varied.pk},
            {"product": self.simple.pk, "variant": self.black.pk},
            {"product": self.varied.pk, "variant": self.other_variant.pk},
            {"product": 999999},
            {"product": self.varied.pk, "variant": 999999},
        ]
        for case in cases:
            with self.subTest(case=case):
                response = self.post_entry(self.entry_payload(**case))
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(self.snapshot(), before)

    def test_role_and_branch_permissions_are_enforced(self):
        before = self.snapshot()

        self.authenticate("stock.staff.a@optico.local", "StaffA@12345")
        staff_write = self.post_entry(self.entry_payload())
        self.assertEqual(staff_write.status_code, status.HTTP_403_FORBIDDEN)
        staff_lookup = self.client.get(
            "/api/stock/items/", {"branch": "B", "q": "Simple"}
        )
        self.assertEqual(staff_lookup.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        for override in ("B", str(self.branch_b.pk), "all"):
            with self.subTest(override=override):
                response = self.post_entry(
                    self.entry_payload(branch=override)
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.snapshot(), before)

        self.authenticate("stock.admin@optico.local", "Admin@12345")
        no_branch = self.post_entry(self.entry_payload())
        self.assertEqual(no_branch.status_code, status.HTTP_400_BAD_REQUEST)
        inactive = self.post_entry(
            self.entry_payload(branch=self.inactive_branch.code)
        )
        self.assertEqual(inactive.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.snapshot(), before)

        approved = self.post_entry(
            self.entry_payload(branch="B", quantity=3, reference="HQ-B")
        )
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)
        self.stock_b.refresh_from_db()
        self.assertEqual(self.stock_b.quantity_on_hand, 5)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_conflicting_retry_identifier_is_rejected_without_another_post(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        key = str(uuid.uuid4())
        first = self.post_entry(
            self.entry_payload(idempotency_key=key, quantity=3)
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        after_first = self.snapshot()

        different_quantity = self.post_entry(
            self.entry_payload(idempotency_key=key, quantity=4)
        )
        self.assertEqual(different_quantity.status_code, 409)
        self.assertEqual(self.snapshot(), after_first)

        different_note = self.post_entry(
            self.entry_payload(idempotency_key=key, note="Changed note")
        )
        self.assertEqual(different_note.status_code, 409)
        self.assertEqual(self.snapshot(), after_first)

        self.authenticate("stock.admin@optico.local", "Admin@12345")
        different_actor = self.post_entry(
            self.entry_payload(idempotency_key=key, branch="A")
        )
        self.assertEqual(different_actor.status_code, 409)
        self.assertEqual(self.snapshot(), after_first)

    def test_invalid_retry_identifier_is_rejected_without_writes(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        for key in ("", "not-a-uuid", "x" * 65):
            with self.subTest(key=key):
                response = self.post_entry(self.entry_payload(idempotency_key=key))
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("idempotency_key", response.data)
                self.assertEqual(self.snapshot(), before)
        missing = self.entry_payload()
        missing.pop("idempotency_key")
        response = self.post_entry(missing)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("idempotency_key", response.data)
        self.assertEqual(self.snapshot(), before)

    def test_history_is_branch_scoped_and_contains_required_fields(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        from_a = self.post_entry(
            self.entry_payload(branch="A", quantity=3, reference="PO-A")
        )
        self.assertEqual(from_a.status_code, status.HTTP_201_CREATED, from_a.data)

        self.authenticate("stock.admin@optico.local", "Admin@12345")
        from_b = self.post_entry(
            self.entry_payload(branch="B", quantity=2, reference="PO-B")
        )
        self.assertEqual(from_b.status_code, status.HTTP_201_CREATED, from_b.data)

        self.authenticate("stock.staff.a@optico.local", "StaffA@12345")
        response = self.client.get("/api/stock/movements/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)
        row = response.data[0]
        self.assertEqual(row["branch"]["code"], "A")
        self.assertIn("OPT-STK-SIMPLE", row["item"])
        self.assertEqual(row["entry_type"], "stock_received")
        self.assertEqual(row["quantity_added"], 3)
        self.assertEqual(row["actor"], self.manager_a.email)
        self.assertIsNotNone(row["posted_at"])
        self.assertEqual(row["reference"], "PO-A")

        denied = self.client.get(
            "/api/stock/movements/", {"branch": self.branch_b.code}
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate("stock.admin@optico.local", "Admin@12345")
        all_branches = self.client.get(
            "/api/stock/movements/", {"branch": "all"}
        )
        self.assertEqual(all_branches.status_code, status.HTTP_200_OK)
        self.assertEqual(len(all_branches.data), 2)
        searched = self.client.get("/api/stock/movements/", {"q": "PO-B"})
        self.assertEqual(len(searched.data), 1)
        self.assertEqual(searched.data[0]["branch"]["code"], "B")
        self.assertEqual(searched.data[0]["reference"], "PO-B")

    def test_balance_endpoint_shows_current_and_proposed_balance(self):
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        existing = self.client.get(
            "/api/stock/balance/",
            {"branch": "A", "product": self.simple.pk, "quantity": 3},
        )
        self.assertEqual(existing.status_code, status.HTTP_200_OK, existing.data)
        self.assertEqual(existing.data["current_quantity"], 5)
        self.assertEqual(existing.data["quantity"], 3)
        self.assertEqual(existing.data["proposed_balance"], 8)
        self.assertFalse(existing.data["opening_stock_allowed"])

        fresh = self.client.get(
            "/api/stock/balance/",
            {"branch": "A", "product": self.new_product.pk, "quantity": 2},
        )
        self.assertEqual(fresh.status_code, status.HTTP_200_OK, fresh.data)
        self.assertEqual(fresh.data["current_quantity"], 0)
        self.assertEqual(fresh.data["proposed_balance"], 2)
        self.assertTrue(fresh.data["opening_stock_allowed"])

        missing_variant = self.client.get(
            "/api/stock/balance/", {"branch": "A", "product": self.varied.pk}
        )
        self.assertEqual(missing_variant.status_code, status.HTTP_400_BAD_REQUEST)

        variant = self.client.get(
            "/api/stock/balance/",
            {
                "branch": "A",
                "product": self.varied.pk,
                "variant": self.black.pk,
                "quantity": 4,
            },
        )
        self.assertEqual(variant.status_code, status.HTTP_200_OK, variant.data)
        self.assertEqual(variant.data["variant"]["id"], self.black.pk)
        self.assertEqual(variant.data["proposed_balance"], 4)

    def test_legacy_product_stock_remains_visible_and_is_not_assigned_to_a_variant(self):
        legacy = BranchStock.objects.create(
            branch=self.branch_a,
            product=self.varied,
            quantity_on_hand=9,
            reorder_level=3,
        )
        self.authenticate("stock.manager.a@optico.local", "ManagerA@12345")
        lookup = self.client.get(
            "/api/stock/items/", {"branch": "A", "q": self.varied.sku}
        )
        self.assertEqual(lookup.status_code, status.HTTP_200_OK, lookup.data)
        item = lookup.data["products"][0]
        self.assertEqual(item["legacy_stock"]["quantity_on_hand"], 9)
        self.assertFalse(item["legacy_stock"]["selectable"])
        self.assertEqual(
            [variant["current_quantity"] for variant in item["variants"]], [0, 0]
        )

        response = self.post_entry(
            self.entry_payload(
                product=self.varied.pk,
                variant=self.black.pk,
                branch="A",
                quantity=3,
            )
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        legacy.refresh_from_db()
        self.assertEqual(legacy.quantity_on_hand, 9)
        variant_stock = BranchStock.objects.get(
            branch=self.branch_a, product=self.varied, variant=self.black
        )
        self.assertEqual(variant_stock.quantity_on_hand, 3)

        stock_list = self.client.get("/api/stock/", {"branch": "A"})
        self.assertEqual(stock_list.status_code, status.HTTP_200_OK, stock_list.data)
        visible_legacy = [
            row
            for row in stock_list.data
            if row["product"]["id"] == self.varied.pk and row["variant"] is None
        ]
        self.assertEqual(len(visible_legacy), 1)
        self.assertEqual(visible_legacy[0]["quantity_on_hand"], 9)

    def test_stock_rows_are_unique_per_exact_branch_item(self):
        with self.assertRaises(Exception):
            with transaction.atomic():
                BranchStock.objects.create(
                    branch=self.branch_a,
                    product=self.simple,
                    variant=None,
                    quantity_on_hand=1,
                )
        BranchStock.objects.create(
            branch=self.branch_a,
            product=self.varied,
            variant=self.black,
            quantity_on_hand=1,
        )
        with self.assertRaises(Exception):
            with transaction.atomic():
                BranchStock.objects.create(
                    branch=self.branch_a,
                    product=self.varied,
                    variant=self.black,
                    quantity_on_hand=1,
                )
        BranchStock.objects.create(
            branch=self.branch_a,
            product=self.varied,
            variant=self.gold,
            quantity_on_hand=2,
        )
        self.assertEqual(
            BranchStock.objects.filter(
                branch=self.branch_a, product=self.varied, variant__isnull=False
            ).count(),
            2,
        )


class CustomerDirectoryApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="CUSA", name="Customer QA A")
        cls.branch_b = Branch.objects.create(code="CUSB", name="Customer QA B")
        cls.staff_a = User.objects.create_user(
            "customer.staff.a@optico.local",
            "StaffA@12345",
            full_name="Customer Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.staff_b = User.objects.create_user(
            "customer.staff.b@optico.local",
            "StaffB@12345",
            full_name="Customer Staff B",
            role=ROLE_STAFF,
            branch=cls.branch_b,
        )
        cls.manager_a = User.objects.create_user(
            "customer.manager.a@optico.local",
            "ManagerA@12345",
            full_name="Customer Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "customer.admin@optico.local",
            "Admin@12345",
            full_name="Customer Head Office",
            role=ROLE_SUPER_ADMIN,
        )
        cls.unassigned = User.objects.create_user(
            "customer.unassigned@optico.local",
            "Unassigned@12345",
            full_name="Unassigned Staff",
            role=ROLE_STAFF,
        )
        cls.existing = Customer.objects.create(
            name="Riya Sharma",
            phone="9876543210",
            email="riya@example.com",
            address="12 Test Street",
            originating_branch=cls.branch_b,
            created_by=cls.staff_b,
            updated_by=cls.staff_b,
        )

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def test_customer_read_requires_authentication(self):
        response = self.client.get("/api/customers/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_shared_customer_search_by_name_and_normalized_phone(self):
        self.authenticate(self.staff_a)
        by_name = self.client.get("/api/customers/", {"q": "riya"})
        self.assertEqual(by_name.status_code, status.HTTP_200_OK, by_name.data)
        self.assertEqual([row["id"] for row in by_name.data], [self.existing.pk])
        self.assertEqual(by_name.data[0]["originating_branch"]["code"], "CUSB")

        by_phone = self.client.get("/api/customers/", {"q": "98 765-43210"})
        self.assertEqual(by_phone.status_code, status.HTTP_200_OK, by_phone.data)
        self.assertEqual([row["id"] for row in by_phone.data], [self.existing.pk])

    def test_staff_registration_normalizes_phone_and_rejects_branch_override(self):
        self.authenticate(self.staff_a)
        override = self.client.post(
            "/api/customers/",
            {
                "name": "Amit Patel",
                "phone": "+91 98765 12345",
                "branch": "CUSB",
            },
            format="json",
        )
        self.assertEqual(override.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Customer.objects.filter(name="Amit Patel").exists())

        response = self.client.post(
            "/api/customers/",
            {
                "name": "Amit Patel",
                "phone": "+91 98765 12345",
                "email": "AMIT@Example.COM",
                "address": " 8 Sample Road ",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        customer = Customer.objects.get(pk=response.data["id"])
        self.assertEqual(customer.phone, "9876512345")
        self.assertEqual(customer.email, "amit@example.com")
        self.assertEqual(customer.address, "8 Sample Road")
        self.assertEqual(customer.originating_branch, self.branch_a)
        self.assertEqual(customer.created_by, self.staff_a)
        self.assertEqual(customer.updated_by, self.staff_a)

    def test_manager_and_super_admin_origin_permissions(self):
        self.authenticate(self.manager_a)
        manager_response = self.client.post(
            "/api/customers/",
            {
                "name": "Meera Nair",
                "phone": "9876512346",
                "email": "meera@example.com",
            },
            format="json",
        )
        self.assertEqual(
            manager_response.status_code, status.HTTP_201_CREATED, manager_response.data
        )
        self.assertEqual(
            Customer.objects.get(pk=manager_response.data["id"]).originating_branch,
            self.branch_a,
        )

        self.authenticate(self.admin)
        missing_branch = self.client.post(
            "/api/customers/",
            {"name": "Head Office Lead", "phone": "9876512347"},
            format="json",
        )
        self.assertEqual(missing_branch.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("branch", missing_branch.data)

        explicit_branch = self.client.post(
            "/api/customers/",
            {
                "name": "Head Office Lead",
                "phone": "9876512347",
                "branch": "CUSB",
            },
            format="json",
        )
        self.assertEqual(
            explicit_branch.status_code, status.HTTP_201_CREATED, explicit_branch.data
        )
        self.assertEqual(
            Customer.objects.get(pk=explicit_branch.data["id"]).originating_branch,
            self.branch_b,
        )

    def test_unassigned_staff_cannot_register_customer(self):
        self.authenticate(self.unassigned)
        response = self.client.post(
            "/api/customers/",
            {"name": "Blocked User", "phone": "9876512399", "branch": "CUSA"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Customer.objects.filter(phone="9876512399").exists())

    def test_duplicate_phone_is_rejected_across_branches(self):
        self.authenticate(self.staff_a)
        before = Customer.objects.count()
        response = self.client.post(
            "/api/customers/",
            {
                "name": "Different Name",
                "phone": "+91-98765-43210",
                "branch": "CUSA",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertEqual(str(response.data["match"]["id"]), str(self.existing.pk))
        self.assertEqual(Customer.objects.count(), before)

    def test_invalid_customer_fields_are_rejected_without_writes(self):
        self.authenticate(self.staff_a)
        before = Customer.objects.count()
        invalid_payloads = [
            {"name": "   ", "phone": "9876512400", "branch": "CUSA"},
            {"name": "A", "phone": "9876512401", "branch": "CUSA"},
            {"name": "Letters Phone", "phone": "abc-def", "branch": "CUSA"},
            {
                "name": "Bad Email",
                "phone": "9876512402",
                "email": "not-an-email",
                "branch": "CUSA",
            },
        ]
        for payload in invalid_payloads:
            response = self.client.post("/api/customers/", payload, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertEqual(Customer.objects.count(), before)

    def test_edit_keeps_originating_branch_and_updates_actor(self):
        self.authenticate(self.staff_a)
        response = self.client.patch(
            f"/api/customers/{self.existing.pk}/",
            {
                "name": "Riya Sharma-Kapoor",
                "email": "riya.kapoor@example.com",
                "address": "34 New Road",
                "phone": "+91 98765 43210",
                "branch": "CUSA",
                "originating_branch": self.branch_a.pk,
                "is_active": False,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.existing.refresh_from_db()
        self.assertEqual(self.existing.name, "Riya Sharma-Kapoor")
        self.assertEqual(self.existing.email, "riya.kapoor@example.com")
        self.assertEqual(self.existing.address, "34 New Road")
        self.assertEqual(self.existing.phone, "9876543210")
        self.assertEqual(self.existing.originating_branch, self.branch_b)
        self.assertEqual(self.existing.updated_by, self.staff_a)
        self.assertTrue(self.existing.is_active)

    def test_duplicate_check_reports_exact_and_possible_matches(self):
        self.authenticate(self.staff_b)
        exact = self.client.get(
            "/api/customers/duplicate-check/", {"phone": "+91 98765 43210"}
        )
        self.assertEqual(exact.status_code, status.HTTP_200_OK, exact.data)
        self.assertTrue(exact.data["requires_review"])
        self.assertEqual(exact.data["exact_matches"][0]["id"], self.existing.pk)

        possible = self.client.post(
            "/api/customers/duplicate-check/",
            {"name": "Riya"},
            format="json",
        )
        self.assertEqual(possible.status_code, status.HTTP_200_OK, possible.data)
        self.assertTrue(possible.data["requires_review"])
        self.assertEqual(possible.data["possible_matches"][0]["id"], self.existing.pk)

    def test_customer_detail_exposes_only_supported_profile_data(self):
        self.authenticate(self.staff_a)
        response = self.client.get(f"/api/customers/{self.existing.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(
            response.data["name"],
            "Riya Sharma",
        )
        self.assertEqual(response.data["phone"], "9876543210")
        self.assertEqual(response.data["email"], "riya@example.com")
        self.assertEqual(response.data["address"], "12 Test Street")
        self.assertEqual(response.data["originating_branch"]["code"], "CUSB")
        for unsupported in ("prescriptions", "invoices", "payments", "balances"):
            self.assertNotIn(unsupported, response.data)


class PrescriptionHistoryApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="RXA", name="Prescription QA A")
        cls.branch_b = Branch.objects.create(code="RXB", name="Prescription QA B")

        cls.prescriber_a = User.objects.create_user(
            "rx.prescriber.a@optico.local",
            "PrescriberA@12345",
            full_name="Authorized Optometrist A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.prescriber_b = User.objects.create_user(
            "rx.prescriber.b@optico.local",
            "PrescriberB@12345",
            full_name="Authorized Optometrist B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.unauthorized_staff = User.objects.create_user(
            "rx.customer.clerk@optico.local",
            "Clerk@12345",
            full_name="Customer Clerk Without Optical Access",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.unassigned_authorized = User.objects.create_user(
            "rx.unassigned@optico.local",
            "Unassigned@12345",
            full_name="Authorized But Unassigned",
            role=ROLE_STAFF,
        )
        cls.admin_without_permissions = User.objects.create_superuser(
            "rx.admin.no.perms@optico.local",
            "AdminNoPerms@12345",
            full_name="Head Office Without Optical Access",
            role=ROLE_SUPER_ADMIN,
        )
        cls.admin_with_permissions = User.objects.create_superuser(
            "rx.admin.perms@optico.local",
            "AdminPerms@12345",
            full_name="Head Office With Optical Access",
            role=ROLE_SUPER_ADMIN,
        )

        cls.grant(cls.prescriber_a, "view_prescription", "add_prescription")
        cls.grant(cls.prescriber_b, "view_prescription", "add_prescription")
        cls.grant(cls.unassigned_authorized, "view_prescription", "add_prescription")
        cls.grant(cls.admin_with_permissions, "view_prescription", "add_prescription")

        cls.customer = Customer.objects.create(
            name="Prescription QA Customer",
            phone="9876500001",
            email="rx.qa@example.com",
            address="1 Optical Street",
            originating_branch=cls.branch_b,
            created_by=cls.prescriber_b,
            updated_by=cls.prescriber_b,
        )

    @classmethod
    def grant(cls, user, *codenames):
        user.user_permissions.add(
            *Permission.objects.filter(codename__in=codenames)
        )
        for attribute in ("_perm_cache", "_group_perm_cache"):
            if hasattr(user, attribute):
                delattr(user, attribute)

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def payload(self, **overrides):
        data = {
            "customer": self.customer.pk,
            "prescription_date": "2026-11-20",
            "source": "external",
            "od_sph": "-1.25",
            "od_cyl": "-0.50",
            "od_axis": 180,
            "od_add": "",
            "os_sph": "0",
            "os_cyl": "0",
            "os_axis": "",
            "os_add": "1.25",
            "pd": "63.5",
            "notes": "Externally supplied prescription",
        }
        data.update(overrides)
        return data

    def test_read_and_write_require_explicit_permissions(self):
        response = self.client.get("/api/prescriptions/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        response = self.client.post("/api/prescriptions/", self.payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        self.authenticate(self.unauthorized_staff)
        response = self.client.get("/api/prescriptions/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self.client.post("/api/prescriptions/", self.payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.admin_without_permissions)
        response = self.client.get("/api/prescriptions/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self.client.post("/api/prescriptions/", self.payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_create_detail_history_and_customer_profile_separation(self):
        self.authenticate(self.prescriber_a)
        created = self.client.post("/api/prescriptions/", self.payload(), format="json")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        prescription_id = created.data["id"]
        self.assertEqual(created.data["reference"], f"RX-{prescription_id:06d}")
        self.assertEqual(created.data["branch_code"], "RXA")
        self.assertEqual(created.data["source"], "external")
        self.assertEqual(created.data["created_by"], self.prescriber_a.email)
        self.assertIsNone(created.data["od_add"])
        self.assertEqual(created.data["os_sph"], "0.00")

        detail = self.client.get(f"/api/prescriptions/{prescription_id}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        self.assertEqual(detail.data["od_sph"], "-1.25")
        self.assertEqual(detail.data["notes"], "Externally supplied prescription")

        history = self.client.get(
            "/api/prescriptions/", {"customer": self.customer.pk}
        )
        self.assertEqual(history.status_code, status.HTTP_200_OK, history.data)
        self.assertEqual([row["id"] for row in history.data], [prescription_id])

        profile = self.client.get(f"/api/customers/{self.customer.pk}/")
        self.assertEqual(profile.status_code, status.HTTP_200_OK, profile.data)
        self.assertNotIn("prescriptions", profile.data)

    def test_branch_scope_and_explicit_branch_selection(self):
        self.authenticate(self.prescriber_a)
        own = self.client.post(
            "/api/prescriptions/", self.payload(branch="RXA"), format="json"
        )
        self.assertEqual(own.status_code, status.HTTP_201_CREATED, own.data)

        self.authenticate(self.prescriber_b)
        other = self.client.post(
            "/api/prescriptions/", self.payload(branch="RXB"), format="json"
        )
        self.assertEqual(other.status_code, status.HTTP_201_CREATED, other.data)

        self.authenticate(self.prescriber_a)
        scoped_list = self.client.get(
            "/api/prescriptions/", {"customer": self.customer.pk}
        )
        self.assertEqual(scoped_list.status_code, status.HTTP_200_OK, scoped_list.data)
        self.assertEqual([row["id"] for row in scoped_list.data], [own.data["id"]])

        denied_detail = self.client.get(f"/api/prescriptions/{other.data['id']}/")
        self.assertEqual(denied_detail.status_code, status.HTTP_404_NOT_FOUND)

        denied_override = self.client.post(
            "/api/prescriptions/", self.payload(branch="RXB"), format="json"
        )
        self.assertEqual(denied_override.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.admin_with_permissions)
        missing_branch = self.client.post(
            "/api/prescriptions/", self.payload(), format="json"
        )
        self.assertEqual(missing_branch.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("branch", missing_branch.data)

        admin_created = self.client.post(
            "/api/prescriptions/", self.payload(branch="RXB"), format="json"
        )
        self.assertEqual(admin_created.status_code, status.HTTP_201_CREATED, admin_created.data)
        self.assertEqual(admin_created.data["branch_code"], "RXB")

        admin_list = self.client.get(
            "/api/prescriptions/", {"customer": self.customer.pk}
        )
        self.assertEqual(admin_list.status_code, status.HTTP_200_OK, admin_list.data)
        self.assertEqual(
            {row["id"] for row in admin_list.data},
            {own.data["id"], other.data["id"], admin_created.data["id"]},
        )

    def test_supersedes_lineage_preserves_original_values(self):
        self.authenticate(self.prescriber_a)
        original = self.client.post("/api/prescriptions/", self.payload(), format="json")
        self.assertEqual(original.status_code, status.HTTP_201_CREATED, original.data)
        original_id = original.data["id"]

        correction = self.client.post(
            "/api/prescriptions/",
            self.payload(
                od_sph="-2.00",
                notes="Corrected externally supplied values",
                supersedes=original_id,
            ),
            format="json",
        )
        self.assertEqual(correction.status_code, status.HTTP_201_CREATED, correction.data)
        self.assertEqual(correction.data["supersedes"], original_id)
        self.assertEqual(
            correction.data["supersedes_reference"], f"RX-{original_id:06d}"
        )

        original_detail = self.client.get(f"/api/prescriptions/{original_id}/")
        self.assertEqual(original_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(original_detail.data["od_sph"], "-1.25")
        self.assertEqual(
            original_detail.data["notes"], "Externally supplied prescription"
        )
        self.assertIsNone(original_detail.data["supersedes"])

        original_row = Prescription.objects.get(pk=original_id)
        self.assertEqual(str(original_row.od_sph), "-1.25")
        self.assertEqual(str(original_row.os_add), "1.25")
        self.assertIsNone(original_row.supersedes_id)

        history = self.client.get(
            "/api/prescriptions/", {"customer": self.customer.pk}
        )
        self.assertEqual(history.status_code, status.HTTP_200_OK, history.data)
        self.assertEqual(
            [row["id"] for row in history.data],
            [correction.data["id"], original_id],
        )

        other_customer = Customer.objects.create(
            name="Other QA Customer",
            phone="9876500002",
            originating_branch=self.branch_a,
            created_by=self.prescriber_a,
            updated_by=self.prescriber_a,
        )
        wrong_customer = self.client.post(
            "/api/prescriptions/",
            self.payload(customer=other_customer.pk, supersedes=original_id),
            format="json",
        )
        self.assertEqual(wrong_customer.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("supersedes", wrong_customer.data)

        self.authenticate(self.prescriber_b)
        prior_b = self.client.post(
            "/api/prescriptions/", self.payload(branch="RXB"), format="json"
        )
        self.assertEqual(prior_b.status_code, status.HTTP_201_CREATED, prior_b.data)

        self.authenticate(self.prescriber_a)
        out_of_scope = self.client.post(
            "/api/prescriptions/",
            self.payload(supersedes=prior_b.data["id"]),
            format="json",
        )
        self.assertEqual(out_of_scope.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("supersedes", out_of_scope.data)

    def test_optical_validation_and_blank_zero_distinction(self):
        self.authenticate(self.prescriber_a)
        bad_axis = self.client.post(
            "/api/prescriptions/", self.payload(od_axis=181), format="json"
        )
        self.assertEqual(bad_axis.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("od_axis", bad_axis.data)

        bad_increment = self.client.post(
            "/api/prescriptions/", self.payload(od_sph="-1.30"), format="json"
        )
        self.assertEqual(bad_increment.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("od_sph", bad_increment.data)

        unsupported_source = self.client.post(
            "/api/prescriptions/", self.payload(source="in_store"), format="json"
        )
        self.assertEqual(unsupported_source.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("source", unsupported_source.data)

        blank_and_zero = self.client.post(
            "/api/prescriptions/",
            self.payload(
                od_sph="",
                od_axis="",
                os_sph="0",
                os_axis=0,
                pd="",
            ),
            format="json",
        )
        self.assertEqual(
            blank_and_zero.status_code, status.HTTP_201_CREATED, blank_and_zero.data
        )
        self.assertIsNone(blank_and_zero.data["od_sph"])
        self.assertIsNone(blank_and_zero.data["od_axis"])
        self.assertIsNone(blank_and_zero.data["pd"])
        self.assertEqual(blank_and_zero.data["os_sph"], "0.00")
        self.assertEqual(blank_and_zero.data["os_axis"], 0)

        row = Prescription.objects.get(pk=blank_and_zero.data["id"])
        self.assertIsNone(row.od_sph)
        self.assertIsNone(row.od_axis)
        self.assertIsNone(row.pd)
        self.assertEqual(str(row.os_sph), "0.00")
        self.assertEqual(row.os_axis, 0)

    def test_permission_holder_without_branch_assignment_is_denied(self):
        self.authenticate(self.unassigned_authorized)
        response = self.client.get("/api/prescriptions/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self.client.post("/api/prescriptions/", self.payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_auth_payload_exposes_only_explicit_optical_capabilities(self):
        login = self.client.post(
            "/api/auth/login/",
            {
                "email": self.prescriber_a.email,
                "password": "PrescriberA@12345",
            },
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK, login.data)
        self.assertTrue(login.data["user"]["can_view_prescriptions"])
        self.assertTrue(login.data["user"]["can_record_prescriptions"])

        self.authenticate(self.admin_without_permissions)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertFalse(response.data["can_view_prescriptions"])
        self.assertFalse(response.data["can_record_prescriptions"])


class PosCheckoutQuoteApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="POQA", name="POS QA A")
        cls.branch_b = Branch.objects.create(code="POQB", name="POS QA B")
        cls.staff_a = User.objects.create_user(
            "pos.staff.a@optico.local",
            "PosStaffA@12345",
            full_name="POS Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.staff_b = User.objects.create_user(
            "pos.staff.b@optico.local",
            "PosStaffB@12345",
            full_name="POS Staff B",
            role=ROLE_STAFF,
            branch=cls.branch_b,
        )
        cls.unassigned = User.objects.create_user(
            "pos.unassigned@optico.local",
            "PosUnassigned@12345",
            full_name="POS Unassigned",
            role=ROLE_STAFF,
        )
        cls.admin = User.objects.create_superuser(
            "pos.admin@optico.local",
            "PosAdmin@12345",
            full_name="POS Head Office",
            role=ROLE_SUPER_ADMIN,
        )

        cls.simple = Product.objects.create(
            sku="POS-SIMPLE-001",
            barcode="POSBAR1001",
            name="POS Simple Frame",
            category="Frames",
            sell_price=Decimal("1250.00"),
            gst_rate=Decimal("12.00"),
        )
        cls.varied = Product.objects.create(
            sku="POS-VARIED-001",
            barcode="POSPARENT001",
            name="POS Varied Frame",
            category="Frames",
            sell_price=Decimal("900.00"),
            gst_rate=Decimal("12.00"),
        )
        cls.black = ProductVariant.objects.create(
            product=cls.varied,
            name="Black",
            sku="POS-VARIED-BLK",
            barcode="POSVARBLK001",
            attributes={"color": "black"},
            sell_price=Decimal("1500.00"),
            gst_rate=Decimal("12.00"),
        )
        BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.simple,
            quantity_on_hand=5,
        )
        BranchStock.objects.create(
            branch=cls.branch_b,
            product=cls.simple,
            quantity_on_hand=1,
        )
        BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.varied,
            variant=cls.black,
            quantity_on_hand=2,
        )
        BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.varied,
            variant=None,
            quantity_on_hand=9,
        )
        cls.customer_b = Customer.objects.create(
            name="Shared POS Customer",
            phone="9000000001",
            originating_branch=cls.branch_b,
            created_by=cls.staff_b,
            updated_by=cls.staff_b,
        )

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def quote_payload(self, **overrides):
        payload = {
            "lines": [{"product": self.simple.pk, "quantity": 1}],
        }
        payload.update(overrides)
        return payload

    def post_quote(self, payload):
        return self.client.post("/api/pos/quote/", payload, format="json")

    def test_quote_requires_authentication(self):
        response = self.post_quote(self.quote_payload())
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_customer_lookup_is_shared_and_branch_independent(self):
        self.authenticate(self.staff_a)
        response = self.client.get("/api/customers/", {"q": "Shared POS Customer"})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(
            [row["id"] for row in response.data], [self.customer_b.pk]
        )
        self.assertEqual(response.data[0]["originating_branch"]["code"], "POQB")

        quote = self.post_quote(
            self.quote_payload(customer=self.customer_b.pk)
        )
        self.assertEqual(quote.status_code, status.HTTP_200_OK, quote.data)
        self.assertEqual(quote.data["branch"]["code"], "POQA")
        self.assertEqual(quote.data["customer"]["id"], self.customer_b.pk)

    def test_barcode_lookup_is_scoped_to_selling_branch(self):
        self.authenticate(self.staff_a)
        response = self.client.get(
            "/api/stock/items/", {"q": "POSBAR1001", "branch": "POQA"}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data["products"]), 1)
        self.assertEqual(response.data["products"][0]["sku"], "POS-SIMPLE-001")
        self.assertEqual(response.data["products"][0]["stock_on_hand"], 5)

        self.authenticate(self.staff_b)
        other = self.client.get("/api/stock/items/", {"q": "POSBAR1001"})
        self.assertEqual(other.status_code, status.HTTP_200_OK, other.data)
        self.assertEqual(other.data["products"][0]["stock_on_hand"], 1)

    def test_quote_uses_server_price_and_leaves_payable_pending(self):
        self.authenticate(self.staff_a)
        before = BranchStock.objects.get(
            branch=self.branch_a, product=self.simple, variant=None
        ).quantity_on_hand
        response = self.post_quote(
            self.quote_payload(
                customer=self.customer_b.pk,
                lines=[{"product": self.simple.pk, "quantity": 2}],
            )
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        line = response.data["lines"][0]
        self.assertEqual(line["unit_price"], "1250.00")
        self.assertEqual(line["price_source"], "product")
        self.assertEqual(line["line_subtotal"], "2500.00")
        self.assertEqual(response.data["subtotal"], "2500.00")
        self.assertEqual(response.data["status"], "ready_for_review")
        self.assertIsNone(response.data["final_payable"])
        self.assertEqual(
            response.data["final_payable_status"], "pending_business_rules"
        )
        self.assertEqual(
            {"gst_price_basis", "rounding_rule"}.issubset(
                {rule["code"] for rule in response.data["unresolved_rules"]}
            ),
            True,
        )
        after = BranchStock.objects.get(
            branch=self.branch_a, product=self.simple, variant=None
        ).quantity_on_hand
        self.assertEqual(before, after)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_quote_rejects_quantity_over_selling_branch_stock(self):
        self.authenticate(self.staff_a)
        response = self.post_quote(
            self.quote_payload(
                lines=[{"product": self.simple.pk, "quantity": 6}]
            )
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["status"], "blocked")
        self.assertTrue(response.data["blocking_issues"])
        self.assertIn("Only 5 available at POQA", response.data["blocking_issues"][0]["message"])
        self.assertFalse(response.data["lines"][0]["sufficient"])

    def test_quote_requires_exact_variant_and_ignores_legacy_product_stock(self):
        self.authenticate(self.staff_a)
        missing_variant = self.post_quote(
            self.quote_payload(
                lines=[{"product": self.varied.pk, "quantity": 1}]
            )
        )
        self.assertEqual(missing_variant.status_code, status.HTTP_200_OK, missing_variant.data)
        self.assertEqual(missing_variant.data["status"], "blocked")
        self.assertEqual(missing_variant.data["lines"][0]["available_quantity"], 0)
        self.assertIn(
            "Select the exact variant",
            missing_variant.data["lines"][0]["issues"][0],
        )

        exact = self.post_quote(
            self.quote_payload(
                lines=[
                    {
                        "product": self.varied.pk,
                        "variant": self.black.pk,
                        "quantity": 1,
                    }
                ]
            )
        )
        self.assertEqual(exact.status_code, status.HTTP_200_OK, exact.data)
        line = exact.data["lines"][0]
        self.assertEqual(line["available_quantity"], 2)
        self.assertTrue(line["sufficient"])
        self.assertEqual(line["unit_price"], "1500.00")
        self.assertEqual(line["price_source"], "variant")

    def test_branch_override_and_super_admin_branch_requirement_are_enforced(self):
        self.authenticate(self.staff_a)
        override = self.post_quote(self.quote_payload(branch="POQB"))
        self.assertEqual(override.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.unassigned)
        unassigned = self.post_quote(self.quote_payload())
        self.assertEqual(unassigned.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.admin)
        missing_branch = self.post_quote(self.quote_payload())
        self.assertEqual(missing_branch.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("branch", missing_branch.data)

        explicit = self.post_quote(self.quote_payload(branch="POQB"))
        self.assertEqual(explicit.status_code, status.HTTP_200_OK, explicit.data)
        self.assertEqual(explicit.data["branch"]["code"], "POQB")


POS_PAYMENT_QA_RULES = {
    "finalization_enabled": True,
    "gst_price_basis": "exclusive",
    "rounding_rule": "line_half_up",
    "invoice_number_pattern": "{prefix}-{year}-{sequence:06d}",
    "invoice_sequence_reset": "yearly",
    "payment_methods": ["cash", "gpay", "card"],
    "payment_reference_required": [],
}


class PosPaymentApiTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="PAYA", name="Payments QA A")
        cls.branch_b = Branch.objects.create(code="PAYB", name="Payments QA B")
        cls.operator = User.objects.create_user(
            "payments.operator@optico.local",
            "Payments@12345",
            full_name="Payment Operator",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.executive = User.objects.create_user(
            "payments.executive@optico.local",
            "Payments@12345",
            full_name="Sales Executive",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.other_staff = User.objects.create_user(
            "payments.other@optico.local",
            "Payments@12345",
            full_name="Other Branch Staff",
            role=ROLE_STAFF,
            branch=cls.branch_b,
        )
        cls.customer = Customer.objects.create(
            name="POS Payment Customer",
            phone="9000000091",
            originating_branch=cls.branch_b,
            created_by=cls.other_staff,
            updated_by=cls.other_staff,
        )
        cls.product = Product.objects.create(
            sku="PAYMENT-SKU-01",
            barcode="PAYMENT-BAR-01",
            name="Payment QA Frame",
            category="Frames",
            sell_price=Decimal("1250.00"),
            gst_rate=Decimal("12.00"),
        )
        cls.stock = BranchStock.objects.create(
            branch=cls.branch_a, product=cls.product, quantity_on_hand=8
        )

    def setUp(self):
        self.client.force_authenticate(user=self.operator)

    def sale_payload(self, **overrides):
        payload = {
            "customer": self.customer.pk,
            "sales_executive": self.executive.pk,
            "lines": [{"product": self.product.pk, "quantity": 1}],
            "payments": [{"method": "cash", "amount": "1400.00"}],
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_quote_and_finalization_share_config_and_snapshot_totals(self):
        quote = self.client.post(
            "/api/pos/quote/",
            {"customer": self.customer.pk, "lines": [{"product": self.product.pk, "quantity": 1}]},
            format="json",
        )
        self.assertEqual(quote.status_code, status.HTTP_200_OK, quote.data)
        self.assertEqual(quote.data["final_payable"], "1400.00")
        self.assertEqual(quote.data["gst_amount"], "150.00")
        self.assertTrue(quote.data["finalization_enabled"])

        response = self.client.post(
            "/api/pos/finalize/",
            self.sale_payload(
                payments=[
                    {"method": "cash", "amount": "500.00"},
                    {"method": "gpay", "amount": "900.00"},
                ]
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["status"], "paid")
        self.assertEqual(response.data["total"], quote.data["final_payable"])
        self.assertEqual(response.data["taxable_subtotal"], "1250.00")
        self.assertEqual(response.data["gst_amount"], "150.00")
        self.assertEqual(response.data["paid"], "1400.00")
        self.assertEqual(response.data["balance"], "0.00")
        self.assertEqual(response.data["operator"]["id"], self.operator.pk)
        self.assertEqual(response.data["sales_executive"]["id"], self.executive.pk)
        self.assertEqual(response.data["rules_snapshot"]["gst_price_basis"], "exclusive")
        self.assertEqual(PosInvoice.objects.count(), 1)
        self.assertEqual(PosInvoiceLine.objects.count(), 1)
        self.assertEqual(PosPayment.objects.count(), 2)
        self.assertEqual(StockMovement.objects.filter(entry_type="sale_deduction").count(), 1)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 7)
        movement = StockMovement.objects.get(entry_type="sale_deduction")
        self.assertEqual(movement.quantity_removed, 1)
        self.assertEqual(movement.balance_after, 7)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_retry_uuid_replays_invoice_without_repeating_stock_payment_or_movement(self):
        payload = self.sale_payload()
        payload["payments"] = [
            {"method": "cash", "amount": "500.00"},
            {"method": "card", "amount": "900.00", "reference": "CARD-RETRY-1"},
        ]
        first = self.client.post("/api/pos/finalize/", payload, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        retry = self.client.post("/api/pos/finalize/", payload, format="json")
        self.assertEqual(retry.status_code, status.HTTP_200_OK, retry.data)
        self.assertTrue(retry.data["replayed"])
        self.assertEqual(retry.data["id"], first.data["id"])
        self.assertEqual(PosInvoice.objects.count(), 1)
        self.assertEqual(PosPayment.objects.count(), 2)
        self.assertEqual(StockMovement.objects.filter(entry_type="sale_deduction").count(), 1)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 7)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_split_advance_then_balance_collection_is_retry_safe_and_stock_neutral(self):
        advance_payload = self.sale_payload(
            payments=[
                {"method": "cash", "amount": "200.00"},
                {"method": "gpay", "amount": "300.00", "reference": "GPAY-ADV-1"},
            ]
        )
        sale = self.client.post(
            "/api/pos/finalize/", advance_payload, format="json"
        )
        self.assertEqual(sale.status_code, status.HTTP_201_CREATED, sale.data)
        self.assertEqual(sale.data["invoice_number"], "P-2026-000001")
        self.assertEqual(sale.data["total"], "1400.00")
        self.assertEqual(sale.data["paid"], "500.00")
        self.assertEqual(sale.data["balance"], "900.00")
        self.assertEqual(sale.data["status"], "partially_paid")
        self.assertEqual(len(sale.data["payments"]), 2)

        balance_payload = {
            "retry_uuid": str(uuid.uuid4()),
            "payments": [
                {"method": "gpay", "amount": "700.00", "reference": "GPAY-BAL-1"},
                {"method": "card", "amount": "200.00", "reference": "CARD-BAL-1"},
            ],
        }
        collected = self.client.post(
            f"/api/pos/invoices/{sale.data['id']}/payments/",
            balance_payload,
            format="json",
        )
        self.assertEqual(
            collected.status_code, status.HTTP_201_CREATED, collected.data
        )
        self.assertEqual(collected.data["paid"], "1400.00")
        self.assertEqual(collected.data["balance"], "0.00")
        self.assertEqual(collected.data["status"], "paid")
        self.assertEqual(len(collected.data["payments"]), 4)

        replay = self.client.post(
            f"/api/pos/invoices/{sale.data['id']}/payments/",
            balance_payload,
            format="json",
        )
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(PosPaymentBatch.objects.count(), 2)
        self.assertEqual(PosPayment.objects.count(), 4)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="sale_deduction").count(), 1
        )
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 7)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_overcollection_and_cross_branch_balance_collection_are_rejected(self):
        sale = self.client.post(
            "/api/pos/finalize/",
            self.sale_payload(
                payments=[{"method": "cash", "amount": "400.00"}]
            ),
            format="json",
        )
        self.assertEqual(sale.status_code, status.HTTP_201_CREATED, sale.data)
        too_much = self.client.post(
            f"/api/pos/invoices/{sale.data['id']}/payments/",
            {
                "retry_uuid": str(uuid.uuid4()),
                "payments": [{"method": "card", "amount": "1001.00"}],
            },
            format="json",
        )
        self.assertEqual(too_much.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(PosPayment.objects.count(), 1)
        self.client.force_authenticate(user=self.other_staff)
        hidden = self.client.post(
            f"/api/pos/invoices/{sale.data['id']}/payments/",
            {
                "retry_uuid": str(uuid.uuid4()),
                "payments": [{"method": "cash", "amount": "1.00"}],
            },
            format="json",
        )
        self.assertEqual(hidden.status_code, status.HTTP_404_NOT_FOUND)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_invoice_prefix_initial_collisions_are_given_distinct_suggestions(self):
        self.assertEqual(self.branch_a.invoice_prefix, "P")
        self.assertEqual(self.branch_b.invoice_prefix, "P2")
        self.branch_b.invoice_prefix = "Q"
        self.branch_b.save(update_fields=["invoice_prefix"])
        self.assertEqual(self.branch_b.invoice_prefix, "Q")

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_insufficient_stock_rolls_back_invoice_payment_and_stock_movement(self):
        payload = self.sale_payload(lines=[{"product": self.product.pk, "quantity": 9}])
        response = self.client.post("/api/pos/finalize/", payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertEqual(PosInvoice.objects.count(), 0)
        self.assertEqual(PosPayment.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 8)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_branch_access_sales_executive_and_invoice_refresh_are_enforced(self):
        employees = self.client.get("/api/pos/sales-executives/")
        self.assertEqual(employees.status_code, status.HTTP_200_OK)
        self.assertEqual({row["id"] for row in employees.data}, {self.operator.pk, self.executive.pk})
        forbidden = self.client.get(
            "/api/pos/sales-executives/", {"branch": "PAYB"}
        )
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        bad_branch = self.client.post(
            "/api/pos/finalize/", self.sale_payload(branch="PAYB"), format="json"
        )
        self.assertEqual(bad_branch.status_code, status.HTTP_403_FORBIDDEN)
        bad_executive = self.client.post(
            "/api/pos/finalize/",
            self.sale_payload(sales_executive=self.other_staff.pk),
            format="json",
        )
        self.assertEqual(bad_executive.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("sales_executive", bad_executive.data)

        finalized = self.client.post(
            "/api/pos/finalize/", self.sale_payload(), format="json"
        )
        self.assertEqual(finalized.status_code, status.HTTP_201_CREATED)
        # Product price changes must not rewrite the finalized line snapshot.
        self.product.sell_price = Decimal("3000.00")
        self.product.save(update_fields=["sell_price"])
        refresh = self.client.get(f"/api/pos/invoices/{finalized.data['id']}/")
        self.assertEqual(refresh.status_code, status.HTTP_200_OK, refresh.data)
        self.assertEqual(refresh.data["lines"][0]["unit_price"], "1250.00")
        self.assertEqual(refresh.data["total"], "1400.00")

        self.client.force_authenticate(user=self.other_staff)
        hidden = self.client.get(f"/api/pos/invoices/{finalized.data['id']}/")
        self.assertEqual(hidden.status_code, status.HTTP_404_NOT_FOUND)

    @override_settings(OPTICO_POS_RULES={})
    def test_unconfigured_client_rules_keep_finalization_disabled(self):
        quote = self.client.post(
            "/api/pos/quote/",
            {"lines": [{"product": self.product.pk, "quantity": 1}]},
            format="json",
        )
        self.assertEqual(quote.status_code, status.HTTP_200_OK)
        self.assertFalse(quote.data["finalization_enabled"])
        self.assertIsNone(quote.data["final_payable"])
        response = self.client.post(
            "/api/pos/finalize/", self.sale_payload(), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(PosInvoice.objects.count(), 0)


class OrderFulfillmentApiTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="LFA", name="Lab Fulfillment A")
        cls.branch_b = Branch.objects.create(code="LFB", name="Lab Fulfillment B")
        cls.operator = User.objects.create_user(
            "lab.operator@optico.local",
            "LabFulfill@12345",
            full_name="Lab Operator",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager = User.objects.create_user(
            "lab.manager@optico.local",
            "LabFulfill@12345",
            full_name="Lab Manager",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.no_rx_staff = User.objects.create_user(
            "lab.norx@optico.local",
            "LabFulfill@12345",
            full_name="No Prescription Access",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.other_staff = User.objects.create_user(
            "lab.other@optico.local",
            "LabFulfill@12345",
            full_name="Other Branch Staff",
            role=ROLE_STAFF,
            branch=cls.branch_b,
        )
        cls.admin = User.objects.create_superuser(
            "lab.admin@optico.local",
            "LabFulfill@12345",
            full_name="Head Office",
            role=ROLE_SUPER_ADMIN,
        )
        permissions = Permission.objects.filter(
            content_type__app_label="core",
            codename__in=["view_prescription", "add_prescription"],
        )
        for user in (cls.operator, cls.manager, cls.admin):
            user.user_permissions.add(*permissions)

        cls.customer = Customer.objects.create(
            name="Lab Fulfillment Customer",
            phone="9111000001",
            originating_branch=cls.branch_a,
            created_by=cls.operator,
            updated_by=cls.operator,
        )
        cls.other_customer = Customer.objects.create(
            name="Other Lab Customer",
            phone="9111000002",
            originating_branch=cls.branch_a,
            created_by=cls.operator,
            updated_by=cls.operator,
        )
        cls.frame = Product.objects.create(
            sku="LAB-FRAME-001",
            barcode="LABFRAME001",
            name="Mixed Order Frame",
            sell_price=Decimal("5000.00"),
            gst_rate=Decimal("0.00"),
        )
        cls.lens = Product.objects.create(
            sku="LAB-LENS-001",
            barcode="LABLENS001",
            name="Mixed Order Lens",
            sell_price=Decimal("3000.00"),
            gst_rate=Decimal("0.00"),
        )
        cls.variant = ProductVariant.objects.create(
            product=cls.lens,
            name="Sphere -1.25",
            sku="LAB-LENS-V001",
            barcode="LABLENV001",
            attributes={"power": "-1.25"},
        )
        cls.frame_stock = BranchStock.objects.create(
            branch=cls.branch_a, product=cls.frame, quantity_on_hand=5
        )
        cls.prescription = Prescription.objects.create(
            customer=cls.customer,
            branch=cls.branch_a,
            prescription_date=date.today(),
            source=Prescription.SOURCE_EXTERNAL,
            notes="Original lab prescription",
            od_sph=Decimal("-1.25"),
            os_sph=Decimal("-1.00"),
            pd=Decimal("63.0"),
            created_by=cls.operator,
        )
        cls.other_branch_prescription = Prescription.objects.create(
            customer=cls.customer,
            branch=cls.branch_b,
            prescription_date=date.today(),
            source=Prescription.SOURCE_EXTERNAL,
            notes="Other branch prescription",
            od_sph=Decimal("-2.00"),
            created_by=cls.other_staff,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.operator)

    def expected_date(self):
        return (date.today() + timedelta(days=7)).isoformat()

    def sale_payload(self, **overrides):
        payload = {
            "customer": self.customer.pk,
            "sales_executive": self.manager.pk,
            "lines": [
                {"product": self.frame.pk, "quantity": 1},
                {
                    "product": self.lens.pk,
                    "variant": self.variant.pk,
                    "quantity": 1,
                    "fulfillment": FULFILLMENT_EXTERNAL,
                    "prescription": self.prescription.pk,
                    "lab_or_supplier": "Essilor Optical Lab",
                    "expected_date": self.expected_date(),
                },
            ],
            "payments": [{"method": "cash", "amount": "8000.00"}],
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def finalize_mixed_sale(self, **overrides):
        return self.client.post(
            "/api/pos/finalize/", self.sale_payload(**overrides), format="json"
        )

    def advance_to_ready(self, order_id):
        for target in (
            ORDER_SENT_TO_LAB,
            ORDER_RECEIVED,
            ORDER_FITTING,
            ORDER_READY,
        ):
            url = (
                f"/api/orders/{order_id}/receive/"
                if target == ORDER_RECEIVED
                else f"/api/orders/{order_id}/status/"
            )
            data = {"status": target, "retry_uuid": str(uuid.uuid4())}
            if target == ORDER_SENT_TO_LAB:
                data["lab_or_supplier"] = "Essilor Optical Lab"
                data["expected_date"] = self.expected_date()
            if target == ORDER_RECEIVED:
                self.client.force_authenticate(user=self.manager)
            response = self.client.post(url, data, format="json")
            self.assertEqual(
                response.status_code, status.HTTP_201_CREATED, response.data
            )
            if target == ORDER_RECEIVED:
                self.client.force_authenticate(user=self.operator)
        return response

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_mixed_finalization_deducts_frame_once_and_creates_one_sourcing(self):
        response = self.finalize_mixed_sale()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(PosInvoice.objects.count(), 1)
        self.assertEqual(PosInvoiceLine.objects.count(), 2)
        self.assertEqual(PosPayment.objects.count(), 1)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderLine.objects.count(), 2)
        self.assertEqual(PendingSourcing.objects.count(), 1)

        self.frame_stock.refresh_from_db()
        self.assertEqual(self.frame_stock.quantity_on_hand, 4)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="sale_deduction").count(), 1
        )
        self.assertFalse(
            BranchStock.objects.filter(
                branch=self.branch_a, product=self.lens, variant=self.variant
            ).exists()
        )

        sourcing = PendingSourcing.objects.get()
        self.assertEqual(sourcing.lab_or_supplier, "Essilor Optical Lab")
        self.assertEqual(sourcing.status, ORDER_AWAITING_SOURCING)
        self.assertEqual(sourcing.expected_date.isoformat(), self.expected_date())
        lens_line = OrderLine.objects.get(fulfillment=FULFILLMENT_EXTERNAL)
        self.assertEqual(lens_line.prescription_id, self.prescription.pk)
        self.assertEqual(lens_line.prescription_snapshot["od_sph"], "-1.25")
        self.assertEqual(
            lens_line.prescription_snapshot["reference"], self.prescription.reference
        )
        self.assertTrue(
            OrderLine.objects.filter(
                fulfillment="in_stock", stock_deducted=True
            ).exists()
        )

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_retry_and_changed_payload_are_replay_safe_or_conflict(self):
        payload = self.sale_payload()
        first = self.client.post("/api/pos/finalize/", payload, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        retry = self.client.post("/api/pos/finalize/", payload, format="json")
        self.assertEqual(retry.status_code, status.HTTP_200_OK, retry.data)
        self.assertTrue(retry.data["replayed"])
        self.assertEqual(retry.data["id"], first.data["id"])

        changed = dict(payload)
        changed["lines"] = list(payload["lines"])
        changed["lines"][0] = {**payload["lines"][0], "quantity": 2}
        conflict = self.client.post("/api/pos/finalize/", changed, format="json")
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT)

        self.assertEqual(PosInvoice.objects.count(), 1)
        self.assertEqual(PosPayment.objects.count(), 1)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(PendingSourcing.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.frame_stock.refresh_from_db()
        self.assertEqual(self.frame_stock.quantity_on_hand, 4)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_quote_flags_external_lens_as_needing_sourcing_without_stock(self):
        response = self.client.post(
            "/api/pos/quote/",
            self.sale_payload(payments=None, retry_uuid=None),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["status"], "ready_for_review")
        self.assertEqual(response.data["blocking_issues"], [])
        self.assertTrue(response.data["lines"][0]["sufficient"])
        lens_line = response.data["lines"][1]
        self.assertTrue(lens_line["needs_sourcing"])
        self.assertTrue(lens_line["sufficient"])
        self.assertEqual(lens_line["available_quantity"], 0)
        self.assertEqual(lens_line["fulfillment"], FULFILLMENT_EXTERNAL)
        self.assertEqual(lens_line["prescription_reference"], self.prescription.reference)
        self.assertEqual(StockMovement.objects.count(), 0)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_prescription_access_customer_match_and_version_immutability(self):
        wrong_customer = self.finalize_mixed_sale(customer=self.other_customer.pk)
        self.assertEqual(wrong_customer.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(user=self.no_rx_staff)
        no_access = self.finalize_mixed_sale(sales_executive=self.manager.pk)
        self.assertEqual(no_access.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.operator)
        wrong_branch_payload = self.sale_payload()
        wrong_branch_payload["lines"][1]["prescription"] = (
            self.other_branch_prescription.pk
        )
        wrong_branch = self.client.post(
            "/api/pos/finalize/", wrong_branch_payload, format="json"
        )
        self.assertEqual(wrong_branch.status_code, status.HTTP_403_FORBIDDEN)

        finalized = self.finalize_mixed_sale()
        self.assertEqual(finalized.status_code, status.HTTP_201_CREATED, finalized.data)
        correction = self.client.post(
            "/api/prescriptions/",
            {
                "customer": self.customer.pk,
                "branch": "LFA",
                "prescription_date": date.today().isoformat(),
                "source": "external",
                "notes": "Corrected lab prescription",
                "od_sph": "-2.00",
                "os_sph": "-1.75",
                "supersedes": self.prescription.pk,
            },
            format="json",
        )
        self.assertEqual(correction.status_code, status.HTTP_201_CREATED, correction.data)
        self.prescription.refresh_from_db()
        self.assertEqual(self.prescription.od_sph, Decimal("-1.25"))
        self.assertEqual(self.prescription.notes, "Original lab prescription")
        lens_line = OrderLine.objects.get(fulfillment=FULFILLMENT_EXTERNAL)
        self.assertEqual(lens_line.prescription_id, self.prescription.pk)
        self.assertEqual(lens_line.prescription_snapshot["od_sph"], "-1.25")
        self.assertEqual(
            lens_line.prescription_snapshot["reference"], self.prescription.reference
        )

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_order_list_detail_and_cross_branch_access_are_scoped(self):
        finalized = self.finalize_mixed_sale()
        self.assertEqual(finalized.status_code, status.HTTP_201_CREATED, finalized.data)
        order_id = Order.objects.get().pk

        listed = self.client.get("/api/orders/")
        self.assertEqual(listed.status_code, status.HTTP_200_OK, listed.data)
        self.assertEqual([row["id"] for row in listed.data], [order_id])
        self.assertEqual(listed.data[0]["status"], ORDER_AWAITING_SOURCING)

        detail = self.client.get(f"/api/orders/{order_id}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        self.assertEqual(detail.data["invoice_number"], finalized.data["invoice_number"])
        self.assertEqual(
            detail.data["lines"][1]["prescription_reference"], self.prescription.reference
        )
        self.assertEqual(
            detail.data["lines"][1]["sourcing"]["lab_or_supplier"],
            "Essilor Optical Lab",
        )

        self.client.force_authenticate(user=self.other_staff)
        hidden_detail = self.client.get(f"/api/orders/{order_id}/")
        self.assertEqual(hidden_detail.status_code, status.HTTP_404_NOT_FOUND)
        hidden_list = self.client.get("/api/orders/", {"branch": "LFA"})
        self.assertEqual(hidden_list.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        admin_list = self.client.get("/api/orders/")
        self.assertEqual(admin_list.status_code, status.HTTP_200_OK, admin_list.data)
        self.assertEqual([row["id"] for row in admin_list.data], [order_id])
        admin_write = self.client.post(
            f"/api/orders/{order_id}/status/",
            {"status": ORDER_SENT_TO_LAB, "retry_uuid": str(uuid.uuid4())},
            format="json",
        )
        self.assertEqual(admin_write.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_status_workflow_posts_sourced_stock_once_and_replays_safely(self):
        finalized = self.finalize_mixed_sale()
        self.assertEqual(finalized.status_code, status.HTTP_201_CREATED, finalized.data)
        order = Order.objects.get()

        staff_receive = self.client.post(
            f"/api/orders/{order.pk}/receive/",
            {
                "status": ORDER_RECEIVED,
                "retry_uuid": str(uuid.uuid4()),
                "lab_or_supplier": "Essilor Optical Lab",
            },
            format="json",
        )
        self.assertEqual(staff_receive.status_code, status.HTTP_403_FORBIDDEN)

        sent = self.client.post(
            f"/api/orders/{order.pk}/status/",
            {
                "status": ORDER_SENT_TO_LAB,
                "lab_or_supplier": "Essilor Optical Lab",
                "expected_date": self.expected_date(),
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(sent.status_code, status.HTTP_201_CREATED, sent.data)
        self.assertEqual(sent.data["status"], ORDER_SENT_TO_LAB)
        self.assertIsNotNone(sent.data["sent_to_lab_at"])

        receive_key = str(uuid.uuid4())
        self.client.force_authenticate(user=self.manager)
        received = self.client.post(
            f"/api/orders/{order.pk}/receive/",
            {"retry_uuid": receive_key, "reference": "LAB-RECEIPT-1"},
            format="json",
        )
        self.assertEqual(received.status_code, status.HTTP_201_CREATED, received.data)
        self.assertEqual(received.data["status"], ORDER_RECEIVED)
        self.assertIsNotNone(received.data["received_at"])

        sourcing = PendingSourcing.objects.get()
        self.assertIsNotNone(sourcing.stock_movement)
        self.assertEqual(sourcing.received_quantity, 1)
        self.assertEqual(sourcing.stock_movement.entry_type, "sale_deduction")
        self.assertEqual(
            StockMovement.objects.filter(entry_type="sale_deduction").count(), 2
        )
        self.assertEqual(
            StockMovement.objects.filter(entry_type="stock_received").count(), 1
        )
        lens_stock = BranchStock.objects.get(
            branch=self.branch_a, product=self.lens, variant=self.variant
        )
        self.assertEqual(lens_stock.quantity_on_hand, 0)

        replay = self.client.post(
            f"/api/orders/{order.pk}/receive/",
            {"retry_uuid": receive_key, "reference": "LAB-RECEIPT-1"},
            format="json",
        )
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(StockMovement.objects.count(), 3)
        self.assertEqual(OrderStatusEvent.objects.filter(action="receive").count(), 1)

        skipped = self.client.post(
            f"/api/orders/{order.pk}/status/",
            {"status": ORDER_READY, "retry_uuid": str(uuid.uuid4())},
            format="json",
        )
        self.assertEqual(skipped.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(user=self.operator)
        for target in (ORDER_FITTING, ORDER_READY):
            update = self.client.post(
                f"/api/orders/{order.pk}/status/",
                {"status": target, "retry_uuid": str(uuid.uuid4())},
                format="json",
            )
            self.assertEqual(
                update.status_code, status.HTTP_201_CREATED, update.data
            )
        order.refresh_from_db()
        self.assertEqual(order.status, ORDER_READY)
        self.assertIsNotNone(order.fitting_at)
        self.assertIsNotNone(order.ready_at)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_delivery_collects_balance_and_is_replay_safe(self):
        payload = self.sale_payload(
            payments=[{"method": "cash", "amount": "3000.00"}]
        )
        finalized = self.client.post("/api/pos/finalize/", payload, format="json")
        self.assertEqual(finalized.status_code, status.HTTP_201_CREATED, finalized.data)
        self.assertEqual(finalized.data["balance"], "5000.00")
        order = Order.objects.get()
        self.advance_to_ready(order.pk)

        missing_payment = self.client.post(
            f"/api/orders/{order.pk}/deliver/",
            {"retry_uuid": str(uuid.uuid4())},
            format="json",
        )
        self.assertEqual(missing_payment.status_code, status.HTTP_400_BAD_REQUEST)

        delivery_key = str(uuid.uuid4())
        delivery = self.client.post(
            f"/api/orders/{order.pk}/deliver/",
            {
                "retry_uuid": delivery_key,
                "payments": [
                    {"method": "gpay", "amount": "5000.00", "reference": "LAB-BAL-1"}
                ],
            },
            format="json",
        )
        self.assertEqual(delivery.status_code, status.HTTP_201_CREATED, delivery.data)
        self.assertEqual(delivery.data["status"], ORDER_DELIVERED)
        self.assertEqual(delivery.data["invoice"]["paid"], "8000.00")
        self.assertEqual(delivery.data["invoice"]["balance"], "0.00")
        self.assertEqual(
            PosPaymentBatch.objects.filter(kind="balance").count(), 1
        )
        self.assertEqual(PosPayment.objects.count(), 2)

        replay = self.client.post(
            f"/api/orders/{order.pk}/deliver/",
            {
                "retry_uuid": delivery_key,
                "payments": [
                    {"method": "gpay", "amount": "5000.00", "reference": "LAB-BAL-1"}
                ],
            },
            format="json",
        )
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(PosPaymentBatch.objects.count(), 2)
        self.assertEqual(PosPayment.objects.count(), 2)
        self.assertEqual(
            OrderStatusEvent.objects.filter(action="deliver").count(), 1
        )

        self.client.force_authenticate(user=self.other_staff)
        hidden = self.client.get(f"/api/orders/{order.pk}/")
        self.assertEqual(hidden.status_code, status.HTTP_404_NOT_FOUND)


class StockTransferApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="TRFA", name="Transfer Branch A")
        cls.branch_b = Branch.objects.create(code="TRFB", name="Transfer Branch B")
        cls.branch_c = Branch.objects.create(code="TRFC", name="Transfer Branch C")

        cls.product = Product.objects.create(
            sku="XFER-API-01",
            barcode="XFER-API-BAR-01",
            name="Transfer QA Frame",
            sell_price=Decimal("100.00"),
            gst_rate=Decimal("0.00"),
        )
        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a, product=cls.product, quantity_on_hand=10
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b, product=cls.product, quantity_on_hand=2
        )

        cls.staff_a = User.objects.create_user(
            "transfer.staff.a@optico.local",
            "Transfer@12345",
            full_name="Transfer Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.staff_b = User.objects.create_user(
            "transfer.staff.b@optico.local",
            "Transfer@12345",
            full_name="Transfer Staff B",
            role=ROLE_STAFF,
            branch=cls.branch_b,
        )
        cls.manager_a = User.objects.create_user(
            "transfer.manager.a@optico.local",
            "Transfer@12345",
            full_name="Transfer Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.staff_c = User.objects.create_user(
            "transfer.staff.c@optico.local",
            "Transfer@12345",
            full_name="Transfer Staff C",
            role=ROLE_STAFF,
            branch=cls.branch_c,
        )
        cls.admin = User.objects.create_superuser(
            "transfer.admin@optico.local",
            "Transfer@12345",
            full_name="Transfer Head Office",
            role=ROLE_SUPER_ADMIN,
        )
        cls.customer = Customer.objects.create(
            name="Transfer POS Customer",
            phone="9000000201",
            originating_branch=cls.branch_b,
            created_by=cls.staff_b,
            updated_by=cls.staff_b,
        )

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def request_payload(self, **overrides):
        payload = {
            "source_branch": "TRFA",
            "destination_branch": "TRFB",
            "product": self.product.pk,
            "quantity": 3,
            "external_reference": "SUPPLIER-REQ-1",
            "note": "Synthetic transfer request",
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def create_transfer(self, **overrides):
        return self.client.post(
            "/api/transfers/", self.request_payload(**overrides), format="json"
        )

    def action(self, url_name, transfer, **overrides):
        payload = {"retry_uuid": str(uuid.uuid4())}
        payload.update(overrides)
        return self.client.post(
            f"/api/transfers/{transfer.pk}/{url_name}/", payload, format="json"
        )

    def line_for(self, transfer):
        return StockTransferLine.objects.get(transfer=transfer)

    def refresh_stocks(self):
        self.stock_a.refresh_from_db()
        self.stock_b.refresh_from_db()
        return self.stock_a.quantity_on_hand, self.stock_b.quantity_on_hand

    def prepare_dispatched(self):
        self.authenticate(self.manager_a)
        created = self.create_transfer()
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        transfer = StockTransfer.objects.get(pk=created.data["id"])
        approved = self.action(
            "approve", transfer, quantity_approved=3
        )
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)
        dispatched = self.action("dispatch", transfer)
        self.assertEqual(
            dispatched.status_code, status.HTTP_201_CREATED, dispatched.data
        )
        transfer.refresh_from_db()
        return transfer

    def test_requested_approved_dispatched_and_full_receipt_moves_three_units(self):
        self.authenticate(self.manager_a)
        created = self.create_transfer()
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(created.data["status"], "requested")
        transfer = StockTransfer.objects.get(pk=created.data["id"])

        self.authenticate(self.staff_a)
        forbidden_approval = self.action("approve", transfer)
        self.assertEqual(forbidden_approval.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.manager_a)
        approved = self.action("approve", transfer, quantity_approved=3)
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(self.stock_a.quantity_reserved, 3)
        self.assertEqual(self.stock_a.quantity_available, 7)

        dispatch_key = str(uuid.uuid4())
        self.authenticate(self.staff_a)
        dispatched = self.action(
            "dispatch", transfer, reference="TRF-DISPATCH-1", retry_uuid=dispatch_key
        )
        self.assertEqual(dispatched.status_code, status.HTTP_201_CREATED, dispatched.data)
        self.assertEqual(self.refresh_stocks(), (7, 2))
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "dispatched")
        self.assertEqual(transfer.quantity_in_transit, 3)
        self.assertEqual(self.stock_a.quantity_reserved, 0)
        self.assertTrue(
            StockMovement.objects.filter(
                branch=self.branch_a,
                entry_type="transfer_out",
                quantity_removed=3,
                balance_after=7,
            ).exists()
        )

        retry = self.action(
            "dispatch", transfer, reference="TRF-DISPATCH-1", retry_uuid=dispatch_key
        )
        self.assertEqual(retry.status_code, status.HTTP_200_OK, retry.data)
        self.assertTrue(retry.data["replayed"])
        self.assertEqual(self.refresh_stocks(), (7, 2))
        self.assertEqual(
            StockMovement.objects.filter(entry_type="transfer_out").count(), 1
        )

        self.authenticate(self.staff_b)
        line = self.line_for(transfer)
        first_receipt = self.action(
            "receive", transfer, line=line.pk, received_quantity=2
        )
        self.assertEqual(
            first_receipt.status_code, status.HTTP_201_CREATED, first_receipt.data
        )
        self.assertEqual(self.refresh_stocks(), (7, 4))
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "dispatched")
        self.assertEqual(transfer.quantity_in_transit, 1)

        final_receipt = self.action(
            "receive", transfer, line=line.pk, received_quantity=1
        )
        self.assertEqual(
            final_receipt.status_code, status.HTTP_201_CREATED, final_receipt.data
        )
        self.assertEqual(self.refresh_stocks(), (7, 5))
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "received")
        self.assertEqual(transfer.quantity_in_transit, 0)
        self.assertEqual(transfer.quantity_received, 3)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="transfer_in").count(), 2
        )
        self.assertFalse(StockMovement.objects.filter(entry_type="sale_deduction").exists())

    def test_partial_receipt_keeps_discrepancy_visible(self):
        transfer = self.prepare_dispatched()
        line = self.line_for(transfer)
        self.authenticate(self.staff_b)

        partial = self.action(
            "receive",
            transfer,
            lines=[
                {
                    "line": line.pk,
                    "received_quantity": 1,
                    "discrepancy_quantity": 1,
                    "note": "One unit damaged in transit",
                }
            ],
        )
        self.assertEqual(partial.status_code, status.HTTP_201_CREATED, partial.data)
        self.assertEqual(transfer.pk, partial.data["id"])
        self.assertEqual(self.refresh_stocks(), (7, 3))
        line.refresh_from_db()
        transfer.refresh_from_db()
        self.assertEqual(line.quantity_received, 1)
        self.assertEqual(line.quantity_discrepancy, 1)
        self.assertEqual(line.quantity_outstanding, 1)
        self.assertTrue(line.has_discrepancy)
        self.assertEqual(transfer.status, "dispatched")

        remainder = self.action(
            "receive", transfer, line=line.pk, received_quantity=1
        )
        self.assertEqual(remainder.status_code, status.HTTP_201_CREATED, remainder.data)
        self.assertEqual(self.refresh_stocks(), (7, 4))
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "received")
        self.assertEqual(transfer.quantity_discrepancy, 1)
        self.assertEqual(transfer.quantity_in_transit, 0)
        event = (
            StockTransferEvent.objects.filter(transfer=transfer, action="receive")
            .order_by("id")
            .first()
        )
        self.assertIsNotNone(event)
        self.assertEqual(
            event.details["lines"][0]["discrepancy_quantity"], 1
        )

    def test_receipt_retry_is_safe_and_changed_payload_conflicts(self):
        transfer = self.prepare_dispatched()
        self.authenticate(self.staff_b)
        line = self.line_for(transfer)
        payload = {
            "retry_uuid": str(uuid.uuid4()),
            "line": line.pk,
            "received_quantity": 3,
        }
        first = self.client.post(
            f"/api/transfers/{transfer.pk}/receive/", payload, format="json"
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        retry = self.client.post(
            f"/api/transfers/{transfer.pk}/receive/", payload, format="json"
        )
        self.assertEqual(retry.status_code, status.HTTP_200_OK, retry.data)
        self.assertTrue(retry.data["replayed"])
        self.assertEqual(self.refresh_stocks(), (7, 5))
        self.assertEqual(
            StockMovement.objects.filter(entry_type="transfer_in").count(), 1
        )

        changed = dict(payload)
        changed["received_quantity"] = 2
        conflict = self.client.post(
            f"/api/transfers/{transfer.pk}/receive/", changed, format="json"
        )
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.assertEqual(self.refresh_stocks(), (7, 5))

    def test_cancellation_before_dispatch_releases_reservation(self):
        self.authenticate(self.manager_a)
        created = self.create_transfer()
        transfer = StockTransfer.objects.get(pk=created.data["id"])
        approved = self.action("approve", transfer, quantity_approved=3)
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_reserved, 3)

        cancel_key = str(uuid.uuid4())
        self.authenticate(self.staff_a)
        cancelled = self.action("cancel", transfer, retry_uuid=cancel_key)
        self.assertEqual(cancelled.status_code, status.HTTP_201_CREATED, cancelled.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(self.stock_a.quantity_reserved, 3 - 3)
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "cancelled")

        replay = self.action("cancel", transfer, retry_uuid=cancel_key)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_reserved, 0)

        blocked = self.action("dispatch", transfer)
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST, blocked.data)

    def test_unauthorized_roles_branches_and_head_office_are_enforced(self):
        self.authenticate(self.manager_a)
        created = self.create_transfer()
        transfer = StockTransfer.objects.get(pk=created.data["id"])

        self.authenticate(self.staff_a)
        self.assertEqual(
            self.action("approve", transfer).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.authenticate(self.manager_a)
        approved = self.action("approve", transfer)
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)

        self.authenticate(self.staff_b)
        wrong_dispatch = self.action("dispatch", transfer)
        self.assertEqual(wrong_dispatch.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.staff_a)
        wrong_receipt = self.action(
            "receive", transfer, line=self.line_for(transfer).pk, received_quantity=1
        )
        self.assertEqual(wrong_receipt.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.staff_c)
        third_party = self.create_transfer()
        self.assertEqual(third_party.status_code, status.HTTP_403_FORBIDDEN)
        hidden = self.client.get(f"/api/transfers/{transfer.pk}/")
        self.assertEqual(hidden.status_code, status.HTTP_404_NOT_FOUND)

        self.authenticate(self.admin)
        missing_branches = self.create_transfer(
            source_branch="", destination_branch=""
        )
        self.assertEqual(
            missing_branches.status_code, status.HTTP_400_BAD_REQUEST
        )
        head_office = self.create_transfer()
        self.assertEqual(
            head_office.status_code, status.HTTP_201_CREATED, head_office.data
        )

    def test_create_retry_conflict_and_invalid_retry_uuid(self):
        self.authenticate(self.manager_a)
        payload = self.request_payload()
        first = self.client.post("/api/transfers/", payload, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        replay = self.client.post("/api/transfers/", payload, format="json")
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(StockTransfer.objects.count(), 1)

        changed = dict(payload)
        changed["quantity"] = 4
        conflict = self.client.post("/api/transfers/", changed, format="json")
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.assertEqual(StockTransfer.objects.count(), 1)

        invalid = self.create_transfer(retry_uuid="not-a-uuid")
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_approved_reservation_is_not_sellable_at_pos(self):
        self.authenticate(self.manager_a)
        created = self.create_transfer()
        transfer = StockTransfer.objects.get(pk=created.data["id"])
        approved = self.action("approve", transfer, quantity_approved=3)
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)

        self.authenticate(self.staff_a)
        quote = self.client.post(
            "/api/pos/quote/",
            {"customer": self.customer.pk, "lines": [{"product": self.product.pk, "quantity": 8}]},
            format="json",
        )
        self.assertEqual(quote.status_code, status.HTTP_200_OK, quote.data)
        self.assertEqual(quote.data["lines"][0]["available_quantity"], 7)
        self.assertFalse(quote.data["lines"][0]["sufficient"])

        sale = self.client.post(
            "/api/pos/finalize/",
            {
                "customer": self.customer.pk,
                "sales_executive": self.manager_a.pk,
                "lines": [{"product": self.product.pk, "quantity": 8}],
                "payments": [{"method": "cash", "amount": "800.00"}],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(sale.status_code, status.HTTP_409_CONFLICT, sale.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(self.stock_a.quantity_reserved, 3)
        self.assertEqual(PosInvoice.objects.count(), 0)

        self.authenticate(self.manager_a)
        balance = self.client.get(
            "/api/stock/balance/",
            {"branch": "TRFA", "product": self.product.pk},
            format="json",
        )
        self.assertEqual(balance.status_code, status.HTTP_200_OK, balance.data)
        self.assertEqual(balance.data["current_quantity"], 10)
        self.assertEqual(balance.data["quantity_reserved"], 3)
        self.assertEqual(balance.data["quantity_available"], 7)
        entry_types = {item["value"] for item in balance.data["entry_types"]}
        self.assertNotIn("transfer_out", entry_types)
        self.assertNotIn("transfer_in", entry_types)


class StockAdjustmentApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="ADJA", name="Adjustment Branch A")
        cls.branch_b = Branch.objects.create(code="ADJB", name="Adjustment Branch B")
        cls.inactive_branch = Branch.objects.create(
            code="ADJX", name="Inactive Adjustment Branch", is_active=False
        )

        cls.simple = Product.objects.create(
            sku="ADJ-SIMPLE",
            barcode="8905555555555",
            name="Adjustment Simple Frame",
        )
        cls.varied = Product.objects.create(
            sku="ADJ-VARIED", name="Adjustment Varied Frame"
        )
        cls.black = ProductVariant.objects.create(
            product=cls.varied,
            name="Black",
            sku="ADJ-VARIED-BLK",
            barcode="8906666666666",
            attributes={"color": "black"},
        )
        cls.gold = ProductVariant.objects.create(
            product=cls.varied,
            name="Gold",
            sku="ADJ-VARIED-GLD",
            attributes={"color": "gold"},
        )
        cls.other_product = Product.objects.create(sku="ADJ-OTHER", name="Other Frame")
        cls.other_variant = ProductVariant.objects.create(
            product=cls.other_product,
            name="Other Blue",
            sku="ADJ-OTHER-BLU",
            attributes={"color": "blue"},
        )
        cls.low_stock_product = Product.objects.create(
            sku="ADJ-LOW", name="Low Stock Frame"
        )

        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.simple,
            quantity_on_hand=10,
            quantity_reserved=3,
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b,
            product=cls.simple,
            quantity_on_hand=2,
        )
        cls.low_stock_a = BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.low_stock_product,
            quantity_on_hand=1,
        )

        cls.staff_a = User.objects.create_user(
            "adjust.staff.a@optico.local",
            "AdjustStaffA@12345",
            full_name="Adjustment Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_a = User.objects.create_user(
            "adjust.manager.a@optico.local",
            "AdjustManagerA@12345",
            full_name="Adjustment Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "adjust.admin@optico.local",
            "AdjustAdmin@12345",
            full_name="Adjustment Super Admin",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def authenticate_manager(self):
        self.authenticate(
            "adjust.manager.a@optico.local", "AdjustManagerA@12345"
        )

    def adjustment_payload(self, **overrides):
        payload = {
            "branch": "ADJA",
            "product": self.simple.pk,
            "quantity": -2,
            "reason": "damage",
            "reference": "ADJ-DAMAGE-1",
            "note": "Synthetic damage write-off",
            "idempotency_key": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def post_adjustment(self, payload):
        return self.client.post("/api/stock/adjustments/", payload, format="json")

    def snapshot(self):
        return {
            "stock": list(
                BranchStock.objects.order_by("id").values_list(
                    "id",
                    "branch_id",
                    "product_id",
                    "variant_id",
                    "quantity_on_hand",
                    "quantity_reserved",
                )
            ),
            "movements": list(
                StockMovement.objects.order_by("id").values_list(
                    "id",
                    "branch_id",
                    "product_id",
                    "variant_id",
                    "entry_type",
                    "quantity_added",
                    "quantity_removed",
                    "balance_before",
                    "balance_after",
                    "adjustment_reason",
                    "actor_id",
                    "reference",
                    "note",
                    "idempotency_key",
                )
            ),
        }

    def test_damage_reduction_is_atomic_retry_safe_and_history_complete(self):
        self.authenticate_manager()
        payload = self.adjustment_payload()
        response = self.post_adjustment(payload)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["entry_type"], "stock_adjustment")
        self.assertEqual(response.data["quantity_change"], -2)
        self.assertEqual(response.data["quantity_removed"], 2)
        self.assertEqual(response.data["balance_before"], 10)
        self.assertEqual(response.data["balance_after"], 8)
        self.assertEqual(response.data["adjustment_reason"], "damage")
        self.assertEqual(response.data["actor"], self.manager_a.email)
        self.assertEqual(response.data["branch"]["code"], "ADJA")
        self.assertIsNotNone(response.data["posted_at"])
        self.assertFalse(response.data["replayed"])

        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 8)
        self.assertEqual(self.stock_a.quantity_reserved, 3)
        self.assertEqual(self.stock_a.quantity_available, 5)
        self.assertEqual(StockMovement.objects.count(), 1)
        after_first = self.snapshot()

        replay = self.post_adjustment(payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 8)
        self.assertEqual(self.stock_a.quantity_reserved, 3)
        self.assertEqual(self.stock_a.quantity_available, 5)
        self.assertEqual(self.snapshot(), after_first)

    def test_positive_correction_increases_stock_and_records_before_balance(self):
        self.authenticate_manager()
        response = self.post_adjustment(
            self.adjustment_payload(
                quantity=3,
                reason="correction",
                reference="ADJ-CORR-3",
                note="Synthetic cycle-count correction",
            )
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["quantity_change"], 3)
        self.assertEqual(response.data["quantity_added"], 3)
        self.assertEqual(response.data["quantity_removed"], 0)
        self.assertEqual(response.data["balance_before"], 10)
        self.assertEqual(response.data["balance_after"], 13)
        self.assertEqual(response.data["adjustment_reason"], "correction")

        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 13)
        self.assertEqual(self.stock_a.quantity_reserved, 3)
        movement = StockMovement.objects.get()
        self.assertEqual(movement.quantity_added, 3)
        self.assertEqual(movement.quantity_removed, 0)
        self.assertEqual(movement.balance_before, 10)
        self.assertEqual(movement.balance_after, 13)

    def test_zero_fractional_and_out_of_scope_reasons_are_rejected(self):
        self.authenticate_manager()
        before = self.snapshot()
        cases = [
            {"quantity": 0},
            {"quantity": 0.0},
            {"quantity": 1.5},
            {"quantity": "1.5"},
            {"quantity": "0"},
            {"quantity": True},
            {"reason": "customer_return"},
            {"reason": "supplier_rtv"},
            {"reason": "refund"},
        ]
        for case in cases:
            with self.subTest(case=case):
                response = self.post_adjustment(self.adjustment_payload(**case))
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(self.snapshot(), before)

    def test_reductions_cannot_go_negative_or_below_reserved_stock(self):
        self.authenticate_manager()
        before = self.snapshot()

        below_reserved = self.post_adjustment(self.adjustment_payload(quantity=-8))
        self.assertEqual(below_reserved.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", below_reserved.data)
        self.assertIn("reserved", str(below_reserved.data["quantity"]))

        negative = self.post_adjustment(
            self.adjustment_payload(
                product=self.low_stock_product.pk,
                quantity=-2,
                reference="ADJ-NEG",
            )
        )
        self.assertEqual(negative.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", negative.data)
        self.assertIn("negative", str(negative.data["quantity"]))
        self.assertEqual(self.snapshot(), before)

    def test_exact_product_variant_lookup_is_enforced(self):
        self.authenticate_manager()
        before = self.snapshot()
        invalid_cases = [
            {"product": self.varied.pk},
            {"product": self.varied.pk, "variant": self.other_variant.pk},
            {"product": self.simple.pk, "variant": self.black.pk},
        ]
        for case in invalid_cases:
            with self.subTest(case=case):
                response = self.post_adjustment(self.adjustment_payload(**case))
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(self.snapshot(), before)

        valid = self.post_adjustment(
            self.adjustment_payload(
                product=self.varied.pk,
                variant=self.black.pk,
                quantity=2,
                reason="count_mismatch",
                reference="ADJ-VARIANT",
            )
        )
        self.assertEqual(valid.status_code, status.HTTP_201_CREATED, valid.data)
        self.assertEqual(valid.data["variant"]["id"], self.black.pk)
        variant_stock = BranchStock.objects.get(
            branch=self.branch_a, product=self.varied, variant=self.black
        )
        self.assertEqual(variant_stock.quantity_on_hand, 2)
        self.assertEqual(
            StockMovement.objects.get().adjustment_reason, "count_mismatch"
        )

    def test_role_and_branch_permissions_are_enforced(self):
        before = self.snapshot()

        self.authenticate("adjust.staff.a@optico.local", "AdjustStaffA@12345")
        staff_write = self.post_adjustment(self.adjustment_payload())
        self.assertEqual(staff_write.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate_manager()
        for override in ("ADJB", str(self.branch_b.pk), "all"):
            with self.subTest(override=override):
                response = self.post_adjustment(
                    self.adjustment_payload(branch=override)
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.snapshot(), before)

        self.authenticate("adjust.admin@optico.local", "AdjustAdmin@12345")
        no_branch = self.adjustment_payload()
        no_branch.pop("branch")
        self.assertEqual(
            self.post_adjustment(no_branch).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        inactive = self.post_adjustment(
            self.adjustment_payload(branch=self.inactive_branch.code)
        )
        self.assertEqual(inactive.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.snapshot(), before)

        approved = self.post_adjustment(
            self.adjustment_payload(
                branch="ADJB",
                quantity=2,
                reason="correction",
                reference="ADJ-HQ-B",
            )
        )
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)
        self.stock_b.refresh_from_db()
        self.assertEqual(self.stock_b.quantity_on_hand, 4)
        self.assertEqual(
            StockMovement.objects.get().branch_id, self.branch_b.pk
        )

    def test_conflicting_retry_identifier_is_rejected_without_another_post(self):
        self.authenticate_manager()
        key = str(uuid.uuid4())
        first = self.post_adjustment(
            self.adjustment_payload(idempotency_key=key, quantity=-2)
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        after_first = self.snapshot()

        changed_quantity = self.post_adjustment(
            self.adjustment_payload(idempotency_key=key, quantity=-3)
        )
        self.assertEqual(changed_quantity.status_code, status.HTTP_409_CONFLICT)

        changed_reason = self.post_adjustment(
            self.adjustment_payload(idempotency_key=key, reason="correction")
        )
        self.assertEqual(changed_reason.status_code, status.HTTP_409_CONFLICT)

        changed_note = self.post_adjustment(
            self.adjustment_payload(idempotency_key=key, note="Changed reason note")
        )
        self.assertEqual(changed_note.status_code, status.HTTP_409_CONFLICT)

        self.authenticate("adjust.admin@optico.local", "AdjustAdmin@12345")
        different_actor = self.post_adjustment(
            self.adjustment_payload(idempotency_key=key)
        )
        self.assertEqual(different_actor.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.snapshot(), after_first)


    def test_invalid_retry_identifier_is_rejected_without_writes(self):
        self.authenticate_manager()
        before = self.snapshot()
        for key in ("", "not-a-uuid", "x" * 65):
            with self.subTest(key=key):
                response = self.post_adjustment(
                    self.adjustment_payload(idempotency_key=key)
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("idempotency_key", response.data)
                self.assertEqual(self.snapshot(), before)

        missing = self.adjustment_payload()
        missing.pop("idempotency_key")
        response = self.post_adjustment(missing)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("idempotency_key", response.data)
        self.assertEqual(self.snapshot(), before)

    def test_history_exposes_before_after_reason_and_is_branch_scoped(self):
        self.authenticate_manager()
        created = self.post_adjustment(
            self.adjustment_payload(note="Ledger verification adjustment")
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)

        self.authenticate("adjust.admin@optico.local", "AdjustAdmin@12345")
        from_b = self.post_adjustment(
            self.adjustment_payload(
                branch="ADJB",
                quantity=1,
                reason="correction",
                reference="ADJ-HQ-HISTORY",
                note="Head office correction adjustment",
            )
        )
        self.assertEqual(from_b.status_code, status.HTTP_201_CREATED, from_b.data)

        self.authenticate("adjust.staff.a@optico.local", "AdjustStaffA@12345")
        response = self.client.get("/api/stock/movements/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(response.data), 1)
        row = response.data[0]
        self.assertEqual(row["branch"]["code"], "ADJA")
        self.assertEqual(row["entry_type"], "stock_adjustment")
        self.assertEqual(row["quantity_change"], -2)
        self.assertEqual(row["balance_before"], 10)
        self.assertEqual(row["balance_after"], 8)
        self.assertEqual(row["adjustment_reason"], "damage")
        self.assertEqual(row["actor"], self.manager_a.email)
        self.assertIsNotNone(row["posted_at"])

        denied = self.client.get(
            "/api/stock/movements/", {"branch": self.branch_b.code}
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate("adjust.admin@optico.local", "AdjustAdmin@12345")
        all_branches = self.client.get(
            "/api/stock/movements/", {"branch": "all"}
        )
        self.assertEqual(all_branches.status_code, status.HTTP_200_OK)
        self.assertEqual(len(all_branches.data), 2)
        searched = self.client.get("/api/stock/movements/", {"q": "damage"})
        self.assertEqual(len(searched.data), 1)
        self.assertEqual(searched.data[0]["branch"]["code"], "ADJA")


class CustomerReturnApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="CRA", name="Return Branch A")
        cls.branch_b = Branch.objects.create(code="CRB", name="Return Branch B")
        cls.product = Product.objects.create(
            sku="RET-SIMPLE",
            barcode="8907777777777",
            name="Return QA Frame",
            sell_price=Decimal("500.00"),
            gst_rate=Decimal("0.00"),
        )
        cls.external_product = Product.objects.create(
            sku="RET-EXTERNAL",
            barcode="8907777777778",
            name="Return QA External Lens",
            sell_price=Decimal("1000.00"),
            gst_rate=Decimal("0.00"),
        )
        cls.customer = Customer.objects.create(
            name="Return QA Customer",
            phone="9000000201",
            originating_branch=cls.branch_a,
            created_by=cls.manager_seed("return.seed@optico.local"),
            updated_by=User.objects.get(email="return.seed@optico.local"),
        )
        cls.manager_a = cls.manager_seed("return.manager.a@optico.local")
        cls.manager_b = User.objects.create_user(
            "return.manager.b@optico.local",
            "ReturnManagerB@12345",
            full_name="Return Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.staff_a = User.objects.create_user(
            "return.staff.a@optico.local",
            "ReturnStaffA@12345",
            full_name="Return Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "return.admin@optico.local",
            "ReturnAdmin@12345",
            full_name="Return Super Admin",
            role=ROLE_SUPER_ADMIN,
        )

    @classmethod
    def manager_seed(cls, email):
        return User.objects.create_user(
            email,
            "ReturnManagerA@12345",
            full_name="Return Seed Manager",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.manager_a)

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def create_invoice(self, *, quantity, on_hand, product=None, branch=None):
        product = product or self.product
        branch = branch or self.branch_a
        invoice_number = f"RET-{uuid.uuid4().hex[:12]}"
        invoice = PosInvoice.objects.create(
            invoice_number=invoice_number,
            retry_uuid=uuid.uuid4(),
            request_fingerprint="f" * 64,
            branch=branch,
            customer=self.customer,
            sales_executive=self.manager_a,
            operator=self.manager_a,
            status=PosInvoice.STATUS_PAID,
            taxable_subtotal=Decimal("500.00") * quantity,
            gst_amount=Decimal("0.00"),
            round_off=Decimal("0.00"),
            total=Decimal("500.00") * quantity,
            paid=Decimal("500.00") * quantity,
            rules_snapshot={},
        )
        line = PosInvoiceLine.objects.create(
            invoice=invoice,
            product=product,
            line_number=1,
            product_name=product.name,
            sku=product.sku,
            barcode=product.barcode,
            quantity=quantity,
            unit_price=Decimal("500.00"),
            gst_rate=Decimal("0.00"),
            taxable_value=Decimal("500.00") * quantity,
            gst_amount=Decimal("0.00"),
            line_total=Decimal("500.00") * quantity,
            price_source="product",
        )
        stock, _ = BranchStock.objects.get_or_create(
            branch=branch,
            product=product,
            variant=None,
            defaults={"quantity_on_hand": on_hand},
        )
        stock.quantity_on_hand = on_hand
        stock.save(update_fields=["quantity_on_hand", "updated_at"])
        StockMovement.objects.create(
            branch=branch,
            product=product,
            entry_type="sale_deduction",
            quantity_added=0,
            quantity_removed=quantity,
            balance_before=on_hand + quantity,
            balance_after=on_hand,
            reference=invoice_number,
            note=f"Finalized POS sale {invoice_number}, line 1.",
            actor=self.manager_a,
            idempotency_key=f"sale:{uuid.uuid4()}",
        )
        batch = PosPaymentBatch.objects.create(
            invoice=invoice,
            retry_uuid=uuid.uuid4(),
            request_fingerprint="p" * 64,
            kind=PosPaymentBatch.KIND_SALE,
        )
        PosPayment.objects.create(
            batch=batch,
            invoice=invoice,
            branch=branch,
            method=PosPayment.METHOD_CASH,
            amount=Decimal("500.00") * quantity,
            collected_by=self.manager_a,
        )
        return invoice, line, stock

    def make_external_order(self, invoice, line, delivered=False):
        order = Order.objects.create(
            branch=invoice.branch,
            invoice=invoice,
            customer=self.customer,
            sales_executive=self.manager_a,
            created_by=self.manager_a,
            status=ORDER_DELIVERED if delivered else ORDER_AWAITING_SOURCING,
            delivered_at=timezone.now() if delivered else None,
            retry_uuid=uuid.uuid4(),
            request_fingerprint="o" * 64,
        )
        order_line = OrderLine.objects.create(
            order=order,
            invoice_line=line,
            line_number=line.line_number,
            product=line.product,
            quantity=line.quantity,
            fulfillment=FULFILLMENT_EXTERNAL,
            sourced_stock_posted=delivered,
        )
        PendingSourcing.objects.create(
            branch=invoice.branch,
            order=order,
            order_line=order_line,
            status=ORDER_DELIVERED if delivered else ORDER_AWAITING_SOURCING,
            received_at=timezone.now() if delivered else None,
            received_quantity=line.quantity if delivered else 0,
            created_by=self.manager_a,
            retry_uuid=uuid.uuid4(),
            request_fingerprint="s" * 64,
        )
        return order, order_line

    def return_payload(self, line, **overrides):
        payload = {
            "line": line.pk,
            "quantity": 1,
            "reason": "changed_mind",
            "condition": "resellable",
            "reference": "RET-CUSTOMER-1",
            "note": "Synthetic customer return",
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def post_return(self, invoice, payload):
        return self.client.post(
            f"/api/pos/invoices/{invoice.pk}/returns/", payload, format="json"
        )

    def test_resellable_return_restores_one_unit_replay_safely(self):
        invoice, line, stock = self.create_invoice(quantity=2, on_hand=3)
        original_total = invoice.total
        original_paid = invoice.paid
        payload = self.return_payload(line)

        response = self.post_return(invoice, payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertFalse(response.data["replayed"])
        self.assertEqual(response.data["invoice"], invoice.pk)
        self.assertEqual(response.data["line"], line.pk)
        self.assertEqual(response.data["branch"]["code"], "CRA")
        self.assertEqual(response.data["quantity"], 1)
        self.assertEqual(response.data["reason"], "changed_mind")
        self.assertEqual(response.data["condition"], "resellable")
        self.assertEqual(response.data["actor"], self.manager_a.email)
        self.assertIsNotNone(response.data["stock_movement"])

        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 4)
        movement = StockMovement.objects.get(entry_type="customer_return")
        self.assertEqual(movement.quantity_added, 1)
        self.assertEqual(movement.quantity_removed, 0)
        self.assertEqual(movement.balance_before, 3)
        self.assertEqual(movement.balance_after, 4)
        self.assertEqual(movement.product_id, self.product.pk)
        self.assertIsNone(movement.variant_id)
        self.assertEqual(movement.adjustment_reason, "changed_mind")
        self.assertEqual(movement.reference, invoice.invoice_number)
        self.assertEqual(movement.actor_id, self.manager_a.pk)

        invoice.refresh_from_db()
        self.assertEqual(invoice.total, original_total)
        self.assertEqual(invoice.paid, original_paid)
        self.assertEqual(PosPayment.objects.count(), 1)

        detail = self.client.get(f"/api/pos/invoices/{invoice.pk}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        returned_line = detail.data["lines"][0]
        self.assertEqual(returned_line["returned_quantity"], 1)
        self.assertEqual(returned_line["returnable_quantity"], 1)
        self.assertTrue(returned_line["return_eligible"])

        replay = self.post_return(invoice, payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(replay.data["id"], response.data["id"])
        self.assertEqual(CustomerReturn.objects.count(), 1)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="customer_return").count(), 1
        )
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 4)

    def test_non_resellable_return_is_recorded_without_stock_increase(self):
        invoice, line, stock = self.create_invoice(quantity=1, on_hand=2)
        response = self.post_return(
            invoice,
            self.return_payload(
                line,
                condition="non_resellable",
                reason="defective",
                note="Synthetic damaged return",
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["condition"], "non_resellable")
        self.assertIsNone(response.data["stock_movement"])

        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 2)
        self.assertEqual(CustomerReturn.objects.count(), 1)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="customer_return").count(), 0
        )

    def test_cumulative_return_limit_is_enforced_from_sold_quantity(self):
        invoice, line, stock = self.create_invoice(quantity=2, on_hand=3)
        first = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)

        over_return = self.post_return(
            invoice, self.return_payload(line, quantity=2)
        )
        self.assertEqual(over_return.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", over_return.data)
        self.assertIn("1", str(over_return.data["quantity"]))

        second = self.post_return(
            invoice, self.return_payload(line, condition="non_resellable")
        )
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.data)

        exhausted = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(exhausted.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(CustomerReturn.objects.count(), 2)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="customer_return").count(), 1
        )
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 4)

        detail = self.client.get(f"/api/pos/invoices/{invoice.pk}/")
        self.assertEqual(detail.data["lines"][0]["returnable_quantity"], 0)

    def test_externally_sourced_line_is_ineligible_until_delivered(self):
        invoice, line, stock = self.create_invoice(
            quantity=1, on_hand=0, product=self.external_product
        )
        order, order_line = self.make_external_order(invoice, line, delivered=False)

        before = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(before.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("until delivered", str(before.data["line"]))

        order.status = ORDER_DELIVERED
        order.delivered_at = timezone.now()
        order.save(update_fields=["status", "delivered_at"])
        order_line.sourced_stock_posted = True
        order_line.save(update_fields=["sourced_stock_posted"])
        sourcing = PendingSourcing.objects.get(order_line=order_line)
        sourcing.status = ORDER_DELIVERED
        sourcing.received_at = timezone.now()
        sourcing.received_quantity = line.quantity
        sourcing.save(
            update_fields=["status", "received_at", "received_quantity"]
        )

        after = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(after.status_code, status.HTTP_201_CREATED, after.data)
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 1)

    def test_branch_and_role_permissions_use_the_original_selling_branch(self):
        invoice, line, stock = self.create_invoice(quantity=2, on_hand=3)

        self.authenticate(self.staff_a)
        staff_write = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(staff_write.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.manager_b)
        other_branch = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(other_branch.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.manager_a)
        override = self.post_return(
            invoice, self.return_payload(line, branch="CRB")
        )
        self.assertEqual(override.status_code, status.HTTP_403_FORBIDDEN)

        self.authenticate(self.admin)
        wrong_branch = self.post_return(
            invoice, self.return_payload(line, branch="CRB")
        )
        self.assertEqual(wrong_branch.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("branch", wrong_branch.data)

        approved = self.post_return(
            invoice,
            self.return_payload(line, branch="CRA", reference="RET-HQ-APPROVED"),
        )
        self.assertEqual(approved.status_code, status.HTTP_201_CREATED, approved.data)
        self.assertEqual(approved.data["branch"]["code"], "CRA")

        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 4)
        self.assertEqual(CustomerReturn.objects.count(), 1)

    def test_retry_conflict_and_foreign_line_are_rejected(self):
        invoice, line, stock = self.create_invoice(quantity=2, on_hand=3)
        other_invoice, other_line, _ = self.create_invoice(quantity=1, on_hand=1)
        key = str(uuid.uuid4())
        first = self.post_return(
            invoice, self.return_payload(line, retry_uuid=key)
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        after_first = CustomerReturn.objects.count()

        foreign_line = self.post_return(invoice, self.return_payload(other_line))
        self.assertEqual(foreign_line.status_code, status.HTTP_400_BAD_REQUEST)

        conflicting = self.post_return(
            invoice,
            self.return_payload(
                line, retry_uuid=key, note="Changed retry details", reference="RET-X"
            ),
        )
        self.assertEqual(conflicting.status_code, status.HTTP_409_CONFLICT)

        self.authenticate(self.admin)
        different_actor = self.post_return(invoice, self.return_payload(line, retry_uuid=key))
        self.assertEqual(different_actor.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(CustomerReturn.objects.count(), after_first)
        self.assertEqual(
            StockMovement.objects.filter(entry_type="customer_return").count(), 1
        )
        self.assertEqual(other_invoice.lines.count(), 1)

    def test_return_list_and_detail_are_branch_scoped(self):
        invoice, line, _ = self.create_invoice(quantity=1, on_hand=1)
        created = self.post_return(invoice, self.return_payload(line))
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)

        own_list = self.client.get("/api/customer-returns/")
        self.assertEqual(own_list.status_code, status.HTTP_200_OK, own_list.data)
        self.assertEqual([row["id"] for row in own_list.data], [created.data["id"]])

        self.authenticate(self.manager_b)
        other_list = self.client.get("/api/customer-returns/")
        self.assertEqual(other_list.data, [])
        hidden = self.client.get(f"/api/customer-returns/{created.data['id']}/")
        self.assertEqual(hidden.status_code, status.HTTP_404_NOT_FOUND)

        self.authenticate(self.admin)
        admin_list = self.client.get("/api/customer-returns/", {"branch": "CRA"})
        self.assertEqual(admin_list.status_code, status.HTTP_200_OK, admin_list.data)
        self.assertEqual([row["id"] for row in admin_list.data], [created.data["id"]])


class StockExcelImportApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="XLA", name="Excel A")
        cls.branch_b = Branch.objects.create(code="XLB", name="Excel B")
        cls.inactive_branch = Branch.objects.create(
            code="XLD", name="Excel Inactive", is_active=False
        )

        cls.simple = Product.objects.create(
            sku="XLS-SIMPLE", barcode="0001234567890", name="Simple Frame"
        )
        cls.varied = Product.objects.create(
            sku="XLS-VARIED", barcode="9002222222222", name="Varied Frame"
        )
        cls.variant_black = ProductVariant.objects.create(
            product=cls.varied,
            name="Black",
            sku="XLS-VARIED-BLK",
            barcode="0002222222222",
            attributes={"color": "black"},
        )
        cls.new_simple = Product.objects.create(
            sku="XLS-NEW", barcode="0003333333333", name="New Frame"
        )
        cls.established = Product.objects.create(
            sku="XLS-EXIST", barcode="0004444444444", name="Established Frame"
        )
        BranchStock.objects.create(
            branch=cls.branch_a, product=cls.established, quantity_on_hand=2
        )

        cls.ambiguous_product = Product.objects.create(
            sku="XLS-AMB-P", barcode="AMB-0001", name="Ambiguous Product"
        )
        cls.ambiguous_variant_product = Product.objects.create(
            sku="XLS-AMB-V", barcode="8005555555555", name="Ambiguous Variant Product"
        )
        ProductVariant.objects.create(
            product=cls.ambiguous_variant_product,
            name="Ambiguous Black",
            sku="AMB-0001",
            barcode="8005566666666",
            attributes={"color": "black"},
        )

        cls.staff_a = User.objects.create_user(
            "excel.staff.a@optico.local",
            "StaffA@12345",
            full_name="Excel Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_a = User.objects.create_user(
            "excel.manager.a@optico.local",
            "ManagerA@12345",
            full_name="Excel Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.manager_b = User.objects.create_user(
            "excel.manager.b@optico.local",
            "ManagerB@12345",
            full_name="Excel Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.admin = User.objects.create_superuser(
            "excel.admin@optico.local",
            "Admin@12345",
            full_name="Excel Head Office",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def workbook_file(self, rows, headers=None):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Opening Stock"
        sheet.append(list(headers or TEMPLATE_HEADERS))
        for row in rows:
            sheet.append(row)
        for row_number in range(2, sheet.max_row + 1):
            sheet.cell(row=row_number, column=1).number_format = "@"
            sheet.cell(row=row_number, column=2).number_format = "@"
        output = BytesIO()
        workbook.save(output)
        output.seek(0)
        return SimpleUploadedFile(
            "opening-stock.xlsx",
            output.getvalue(),
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
        )

    def post_preview(self, rows, branch="XLA", retry_uuid=None):
        data = {"branch": branch, "file": self.workbook_file(rows)}
        if retry_uuid:
            data["retry_uuid"] = retry_uuid
        return self.client.post(
            "/api/stock/imports/preview/", data, format="multipart"
        )

    def confirm_rows(self, preview):
        return [
            {
                "row_number": row["row_number"],
                "identifier": row["identifier"],
                "variant_identifier": row["variant_identifier"],
                "quantity": row["quantity"],
            }
            for row in preview.data["rows"]
        ]

    def confirm_payload(self, preview, **overrides):
        payload = {
            "branch": "XLA",
            "retry_uuid": preview.data["retry_uuid"],
            "reference": "XLS-OPEN-001",
            "note": "Excel opening stock",
            "rows": self.confirm_rows(preview),
        }
        payload.update(overrides)
        return payload

    def post_confirm(self, payload):
        return self.client.post(
            "/api/stock/imports/confirm/", payload, format="json"
        )

    def snapshot(self):
        return {
            "products": list(
                Product.objects.order_by("id").values_list(
                    "id", "sku", "barcode", "name", "is_active"
                )
            ),
            "variants": list(
                ProductVariant.objects.order_by("id").values_list(
                    "id", "product_id", "sku", "barcode", "name", "is_active"
                )
            ),
            "stock": list(
                BranchStock.objects.order_by("id").values_list(
                    "id",
                    "branch_id",
                    "product_id",
                    "variant_id",
                    "quantity_on_hand",
                )
            ),
            "movements": list(
                StockMovement.objects.order_by("id").values_list(
                    "id",
                    "branch_id",
                    "product_id",
                    "variant_id",
                    "entry_type",
                    "quantity_added",
                    "balance_after",
                    "actor_id",
                    "reference",
                    "note",
                    "idempotency_key",
                )
            ),
            "batches": list(
                StockImportBatch.objects.order_by("id").values_list(
                    "id",
                    "retry_uuid",
                    "branch_id",
                    "actor_id",
                    "fingerprint",
                    "row_count",
                )
            ),
            "batch_rows": list(
                StockImportBatchRow.objects.order_by("id").values_list(
                    "id",
                    "batch_id",
                    "row_number",
                    "identifier",
                    "variant_identifier",
                    "quantity",
                    "product_id",
                    "variant_id",
                    "stock_movement_id",
                )
            ),
        }

    def test_template_uses_text_columns_and_selected_branch(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        response = self.client.get(
            "/api/stock/imports/template/", {"branch": "XLA"}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("spreadsheetml", response["Content-Type"])
        self.assertIn("XLA", response["Content-Disposition"])

        workbook = load_workbook(BytesIO(response.content))
        self.assertEqual(workbook.active.title, "Opening Stock")
        self.assertEqual(
            tuple(cell.value for cell in workbook.active[1]), TEMPLATE_HEADERS
        )
        for cell in ("A1", "A2", "B1", "B2"):
            self.assertEqual(workbook.active[cell].number_format, "@")
        self.assertIn("XLA - Excel A", workbook["Instructions"]["B2"].value)

    def test_preview_reports_row_errors_and_writes_nothing(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        response = self.post_preview(
            [
                ["UNKNOWN-SKU", "", 1],
                ["AMB-0001", "", 1],
                [self.simple.sku, "", 2],
                [self.simple.barcode, "", 3],
                [self.new_simple.sku, "", 0],
                [self.established.sku, "", 1],
                [self.varied.sku, "", 1],
            ]
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertFalse(response.data["can_confirm"])
        self.assertEqual(response.data["branch"]["code"], "XLA")
        self.assertEqual(response.data["row_count"], 7)
        self.assertEqual(len(response.data["errors"]), response.data["error_count"])
        rows = {row["row_number"]: row for row in response.data["rows"]}
        self.assertEqual(
            rows[2]["errors"][0]["message"],
            "Item SKU / Barcode was not found in the catalog.",
        )
        self.assertIn("ambiguous", rows[3]["errors"][0]["message"])
        self.assertIn("Duplicate item", rows[4]["errors"][0]["message"])
        self.assertIn("Duplicate item", rows[5]["errors"][0]["message"])
        self.assertIn("quantity", rows[6]["errors"][0]["message"].lower())
        self.assertIn("already exists", rows[7]["errors"][0]["message"])
        self.assertIn("variant", rows[8]["errors"][0]["field"])
        self.assertEqual(self.snapshot(), before)

    def test_preview_accepts_leading_zero_barcodes_and_exact_variants(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        response = self.post_preview(
            [
                [self.new_simple.barcode, "", 5],
                [self.varied.sku, self.variant_black.barcode, 4],
            ]
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertTrue(response.data["can_confirm"])
        self.assertEqual(response.data["error_count"], 0)
        first, second = response.data["rows"]
        self.assertEqual(first["identifier"], "0003333333333")
        self.assertEqual(first["proposed_quantity"], 5)
        self.assertTrue(first["opening_stock_allowed"])
        self.assertEqual(second["product"]["sku"], "XLS-VARIED")
        self.assertEqual(second["variant"]["sku"], "XLS-VARIED-BLK")
        self.assertEqual(second["proposed_quantity"], 4)
        self.assertEqual(self.snapshot(), before)

    def test_valid_import_posts_once_and_retry_does_not_duplicate_stock(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        preview = self.post_preview(
            [
                [self.new_simple.barcode, "", 5],
                [self.varied.sku, self.variant_black.barcode, 4],
            ]
        )
        self.assertTrue(preview.data["can_confirm"], preview.data)
        payload = self.confirm_payload(preview)

        created = self.post_confirm(payload)
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertFalse(created.data["replayed"])
        self.assertEqual(created.data["branch"]["code"], "XLA")
        self.assertEqual(created.data["actor"], self.manager_a.email)
        self.assertEqual(created.data["row_count"], 2)
        self.assertEqual(len(created.data["rows"]), 2)

        batch = StockImportBatch.objects.get(retry_uuid=payload["retry_uuid"])
        self.assertEqual(batch.rows.count(), 2)
        movements = StockMovement.objects.filter(entry_type="opening_stock")
        self.assertEqual(movements.count(), 2)
        self.assertEqual(
            set(movements.values_list("idempotency_key", flat=True)),
            {
                movement_idempotency_key(payload["retry_uuid"], 2),
                movement_idempotency_key(payload["retry_uuid"], 3),
            },
        )
        self.assertEqual(
            BranchStock.objects.get(
                branch=self.branch_a,
                product=self.new_simple,
                variant__isnull=True,
            ).quantity_on_hand,
            5,
        )
        self.assertEqual(
            BranchStock.objects.get(
                branch=self.branch_a,
                product=self.varied,
                variant=self.variant_black,
            ).quantity_on_hand,
            4,
        )
        posted = self.snapshot()

        replay = self.post_confirm(payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(replay.data["id"], created.data["id"])
        self.assertEqual(self.snapshot(), posted)

    def test_changed_retry_payload_conflicts_without_another_post(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        preview = self.post_preview([[self.new_simple.sku, "", 2]])
        payload = self.confirm_payload(preview)
        created = self.post_confirm(payload)
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        after_first = self.snapshot()

        changed = dict(payload)
        changed["rows"] = [
            {**payload["rows"][0], "quantity": 3},
        ]
        conflict = self.post_confirm(changed)
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.snapshot(), after_first)

    def test_invalid_confirmation_batch_leaves_catalog_and_stock_unchanged(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        before = self.snapshot()
        response = self.post_confirm(
            {
                "branch": "XLA",
                "retry_uuid": str(uuid.uuid4()),
                "rows": [
                    {
                        "row_number": 2,
                        "identifier": self.new_simple.barcode,
                        "quantity": 2,
                    },
                    {
                        "row_number": 3,
                        "identifier": "NO-SUCH-ITEM",
                        "quantity": 1,
                    },
                ],
            }
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("rows", response.data)
        self.assertEqual(self.snapshot(), before)

    def test_confirmation_revalidates_opening_stock_after_preview(self):
        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        preview = self.post_preview([[self.new_simple.sku, "", 2]])
        self.assertTrue(preview.data["can_confirm"])
        BranchStock.objects.create(
            branch=self.branch_a,
            product=self.new_simple,
            quantity_on_hand=1,
        )
        before = self.snapshot()

        response = self.post_confirm(self.confirm_payload(preview))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already exists", str(response.data))
        self.assertEqual(self.snapshot(), before)

    def test_branch_permissions_are_enforced_for_all_import_endpoints(self):
        before = self.snapshot()
        payload = {
            "branch": "XLA",
            "retry_uuid": str(uuid.uuid4()),
            "rows": [
                {
                    "row_number": 2,
                    "identifier": self.new_simple.sku,
                    "quantity": 1,
                }
            ],
        }

        self.authenticate("excel.staff.a@optico.local", "StaffA@12345")
        self.assertEqual(
            self.client.get(
                "/api/stock/imports/template/", {"branch": "XLA"}
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.post_preview([[self.new_simple.sku, "", 1]]).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.post_confirm(payload).status_code, status.HTTP_403_FORBIDDEN
        )

        self.authenticate("excel.manager.b@optico.local", "ManagerB@12345")
        self.assertEqual(
            self.client.get(
                "/api/stock/imports/template/", {"branch": "XLA"}
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.post_confirm(payload).status_code, status.HTTP_403_FORBIDDEN
        )

        self.authenticate("excel.manager.a@optico.local", "ManagerA@12345")
        self.assertEqual(
            self.client.get(
                "/api/stock/imports/template/", {"branch": "XLB"}
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.post_preview(
                [[self.new_simple.sku, "", 1]], branch="XLB"
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.authenticate("excel.admin@optico.local", "Admin@12345")
        self.assertEqual(
            self.client.get("/api/stock/imports/template/").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.get(
                "/api/stock/imports/template/", {"branch": "XLD"}
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(
                "/api/stock/imports/template/", {"branch": "XLB"}
            ).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(self.snapshot(), before)


class VendorPurchaseApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="VPA", name="Vendor Branch A")
        cls.branch_b = Branch.objects.create(code="VPB", name="Vendor Branch B")
        cls.supplier = Supplier.objects.create(
            code="VS-1001", name="Synthetic Optical Supplier"
        )
        cls.product = Product.objects.create(
            sku="VP-FRAME", name="Vendor Test Frame"
        )
        cls.varied = Product.objects.create(
            sku="VP-VARIED", name="Vendor Varied Frame"
        )
        cls.variant = ProductVariant.objects.create(
            product=cls.varied,
            name="Black",
            sku="VP-VARIED-BLK",
            attributes={"color": "black"},
        )
        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a, product=cls.product, quantity_on_hand=0
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b, product=cls.product, quantity_on_hand=0
        )
        cls.staff_a = User.objects.create_user(
            "vendor.staff.a@optico.local",
            "StaffA@12345",
            full_name="Vendor Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_a = User.objects.create_user(
            "vendor.manager.a@optico.local",
            "ManagerA@12345",
            full_name="Vendor Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.manager_b = User.objects.create_user(
            "vendor.manager.b@optico.local",
            "ManagerB@12345",
            full_name="Vendor Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.admin = User.objects.create_superuser(
            "vendor.admin@optico.local",
            "Admin@12345",
            full_name="Vendor Head Office",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def bill_payload(self, **overrides):
        payload = {
            "branch": "VPA",
            "supplier": self.supplier.pk,
            "supplier_invoice_ref": "VINV-1001",
            "bill_date": "2026-11-28",
            "note": "Synthetic vendor bill",
            "lines": [
                {
                    "product": self.product.pk,
                    "quantity": 10,
                    "unit_cost": "500.00",
                }
            ],
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def create_bill(self, payload=None):
        return self.client.post(
            "/api/vendor-bills/", payload or self.bill_payload(), format="json"
        )

    def receive_bill(self, bill_id, payload=None):
        return self.client.post(
            f"/api/vendor-bills/{bill_id}/receive/",
            payload or {"retry_uuid": str(uuid.uuid4())},
            format="json",
        )

    def pay_bill(self, bill_id, payload=None):
        return self.client.post(
            f"/api/vendor-bills/{bill_id}/payments/",
            payload
            or {
                "amount": "3000.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-1",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )

    def test_saving_bill_leaves_stock_unchanged(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        response = self.create_bill()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["total_amount"], "5000.00")
        self.assertEqual(response.data["paid_amount"], "0.00")
        self.assertEqual(response.data["outstanding_amount"], "5000.00")
        self.assertFalse(response.data["received"])
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_full_receipt_adds_ten_and_retry_does_not_add_again(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill()
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        bill_id = bill.data["id"]
        retry = {"retry_uuid": str(uuid.uuid4())}

        receipt = self.receive_bill(bill_id, retry)
        self.assertEqual(receipt.status_code, status.HTTP_201_CREATED, receipt.data)
        self.assertEqual(receipt.data["replayed"], False)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(StockMovement.objects.count(), 1)
        movement = StockMovement.objects.get()
        self.assertEqual(movement.entry_type, "stock_received")
        self.assertEqual(movement.quantity_added, 10)
        self.assertEqual(movement.balance_before, 0)
        self.assertEqual(movement.balance_after, 10)
        self.assertIn("VB-", movement.reference)

        replay = self.receive_bill(bill_id, retry)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(VendorBillReceipt.objects.count(), 1)

        another_key = self.receive_bill(
            bill_id, {"retry_uuid": str(uuid.uuid4())}
        )
        self.assertEqual(another_key.status_code, status.HTTP_200_OK, another_key.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(VendorBillReceipt.objects.count(), 1)

    def test_partial_payment_outstanding_history_retry_and_overpayment(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill()
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        bill_id = bill.data["id"]
        retry = str(uuid.uuid4())

        payment = self.pay_bill(
            bill_id,
            {
                "amount": "3000.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-PARTIAL",
                "retry_uuid": retry,
            },
        )
        self.assertEqual(payment.status_code, status.HTTP_201_CREATED, payment.data)
        self.assertEqual(payment.data["paid_amount"], "3000.00")
        self.assertEqual(payment.data["outstanding_amount"], "2000.00")
        self.assertEqual(payment.data["settlement_status"], "partially_paid")

        refreshed = self.client.get(f"/api/vendor-bills/{bill_id}/")
        self.assertEqual(refreshed.status_code, status.HTTP_200_OK, refreshed.data)
        self.assertEqual(refreshed.data["paid_amount"], "3000.00")
        self.assertEqual(refreshed.data["outstanding_amount"], "2000.00")
        self.assertEqual(len(refreshed.data["payments"]), 1)

        replay = self.pay_bill(
            bill_id,
            {
                "amount": "3000.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-PARTIAL",
                "retry_uuid": retry,
            },
        )
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(VendorBillPayment.objects.count(), 1)

        overpayment = self.pay_bill(
            bill_id,
            {
                "amount": "2000.01",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-OVER",
                "retry_uuid": str(uuid.uuid4()),
            },
        )
        self.assertEqual(
            overpayment.status_code, status.HTTP_400_BAD_REQUEST, overpayment.data
        )
        self.assertEqual(VendorBillPayment.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_cross_branch_manager_is_denied(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill()
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        bill_id = bill.data["id"]

        self.authenticate("vendor.manager.b@optico.local", "ManagerB@12345")
        self.assertEqual(
            self.client.get(f"/api/vendor-bills/{bill_id}/").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.receive_bill(bill_id).status_code, status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(self.pay_bill(bill_id).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.get(
                "/api/vendor-bills/", {"branch": "VPA"}
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_staff_cannot_create_receive_or_pay(self):
        self.authenticate("vendor.staff.a@optico.local", "StaffA@12345")
        self.assertEqual(
            self.create_bill().status_code, status.HTTP_403_FORBIDDEN
        )
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill()
        bill_id = bill.data["id"]
        self.authenticate("vendor.staff.a@optico.local", "StaffA@12345")
        self.assertEqual(
            self.receive_bill(bill_id).status_code, status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(self.pay_bill(bill_id).status_code, status.HTTP_403_FORBIDDEN)

    def test_variant_product_requires_exact_variant(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        missing_variant = self.create_bill(
            self.bill_payload(
                lines=[
                    {
                        "product": self.varied.pk,
                        "quantity": 1,
                        "unit_cost": "100.00",
                    }
                ]
            )
        )
        self.assertEqual(
            missing_variant.status_code, status.HTTP_400_BAD_REQUEST, missing_variant.data
        )
        with_variant = self.create_bill(
            self.bill_payload(
                lines=[
                    {
                        "product": self.varied.pk,
                        "variant": self.variant.pk,
                        "quantity": 1,
                        "unit_cost": "100.00",
                    }
                ]
            )
        )
        self.assertEqual(
            with_variant.status_code, status.HTTP_201_CREATED, with_variant.data
        )
        self.assertEqual(VendorBillLine.objects.count(), 1)

    def test_bill_retry_replays_unchanged_and_conflicts_on_change(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        payload = self.bill_payload()
        first = self.create_bill(payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        replay = self.create_bill(payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(VendorBill.objects.count(), 1)
        changed = dict(payload)
        changed["note"] = "A different bill"
        conflict = self.create_bill(changed)
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.assertEqual(VendorBill.objects.count(), 1)

    def test_bad_supplier_filter_and_duplicate_invoice_reference_are_rejected(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        first = self.create_bill()
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)

        bad_filter = self.client.get("/api/vendor-bills/", {"supplier": "abc"})
        self.assertEqual(
            bad_filter.status_code, status.HTTP_400_BAD_REQUEST, bad_filter.data
        )

        duplicate = self.create_bill()
        self.assertEqual(
            duplicate.status_code, status.HTTP_400_BAD_REQUEST, duplicate.data
        )
        self.assertIn("supplier_invoice_ref", duplicate.data)
        self.assertEqual(VendorBill.objects.count(), 1)

    def test_multiple_partial_payments_reach_paid_status(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill()
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        bill_id = bill.data["id"]

        first = self.pay_bill(
            bill_id,
            {
                "amount": "3000.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-1",
                "retry_uuid": str(uuid.uuid4()),
            },
        )
        second = self.pay_bill(
            bill_id,
            {
                "amount": "2000.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-2",
                "retry_uuid": str(uuid.uuid4()),
            },
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.data)
        self.assertEqual(second.data["paid_amount"], "5000.00")
        self.assertEqual(second.data["outstanding_amount"], "0.00")
        self.assertEqual(second.data["settlement_status"], "paid")

        extra = self.pay_bill(bill_id)
        self.assertEqual(
            extra.status_code, status.HTTP_400_BAD_REQUEST, extra.data
        )
        self.assertEqual(VendorBillPayment.objects.count(), 2)

    def test_payment_retry_conflict_does_not_create_second_payment(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill()
        bill_id = bill.data["id"]
        retry = str(uuid.uuid4())
        payload = {
            "amount": "1000.00",
            "method": VENDOR_PAYMENT_CASH,
            "reference": "CASH-RETRY",
            "retry_uuid": retry,
        }
        first = self.pay_bill(bill_id, payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        replay = self.pay_bill(bill_id, payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])

        changed = dict(payload, amount="1500.00")
        conflict = self.pay_bill(bill_id, changed)
        self.assertEqual(
            conflict.status_code, status.HTTP_409_CONFLICT, conflict.data
        )
        self.assertEqual(VendorBillPayment.objects.count(), 1)
        self.assertEqual(
            VendorBillPayment.objects.get().amount, Decimal("1000.00")
        )

    def test_receipt_retry_uuid_cannot_be_reused_for_another_bill(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        first = self.create_bill()
        second = self.create_bill(
            self.bill_payload(supplier_invoice_ref="VINV-1002")
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.data)
        retry = {"retry_uuid": str(uuid.uuid4())}

        receipt = self.receive_bill(first.data["id"], retry)
        self.assertEqual(receipt.status_code, status.HTTP_201_CREATED, receipt.data)
        conflict = self.receive_bill(second.data["id"], retry)
        self.assertEqual(
            conflict.status_code, status.HTTP_409_CONFLICT, conflict.data
        )
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_multi_line_receipt_adds_each_exact_quantity_once(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill(
            self.bill_payload(
                lines=[
                    {
                        "product": self.product.pk,
                        "quantity": 10,
                        "unit_cost": "500.00",
                    },
                    {
                        "product": self.varied.pk,
                        "variant": self.variant.pk,
                        "quantity": 2,
                        "unit_cost": "100.00",
                    },
                ]
            )
        )
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        self.assertEqual(bill.data["total_amount"], "5200.00")

        receipt = self.receive_bill(bill.data["id"])
        self.assertEqual(receipt.status_code, status.HTTP_201_CREATED, receipt.data)
        self.assertTrue(receipt.data["received"])
        self.assertIsNotNone(receipt.data["received_at"])

        self.stock_a.refresh_from_db()
        self.stock_b.refresh_from_db()
        varied_stock = BranchStock.objects.get(
            branch=self.branch_a, product=self.varied, variant=self.variant
        )
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(self.stock_b.quantity_on_hand, 0)
        self.assertEqual(varied_stock.quantity_on_hand, 2)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertTrue(
            all(line["received"] for line in receipt.data["lines"])
        )

    def test_manager_branch_override_is_rejected(self):
        self.authenticate("vendor.manager.a@optico.local", "ManagerA@12345")
        bill = self.create_bill(self.bill_payload(branch="VPB"))
        self.assertEqual(
            bill.status_code, status.HTTP_403_FORBIDDEN, bill.data
        )
        self.assertEqual(VendorBill.objects.count(), 0)

    def test_super_admin_requires_explicit_branch_for_writes(self):
        self.authenticate("vendor.admin@optico.local", "Admin@12345")
        missing_branch = self.create_bill(self.bill_payload(branch=""))
        self.assertEqual(
            missing_branch.status_code,
            status.HTTP_400_BAD_REQUEST,
            missing_branch.data,
        )
        with_branch = self.create_bill(self.bill_payload(branch="VPA"))
        self.assertEqual(
            with_branch.status_code, status.HTTP_201_CREATED, with_branch.data
        )
        self.assertEqual(with_branch.data["branch_code"], "VPA")


class SupplierReturnApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="SRA", name="Supplier Return Branch A")
        cls.branch_b = Branch.objects.create(code="SRB", name="Supplier Return Branch B")
        cls.supplier = Supplier.objects.create(
            code="SRS-1001", name="Synthetic Supplier Return Vendor"
        )
        cls.product = Product.objects.create(
            sku="SR-FRAME", name="Supplier Return Frame"
        )
        cls.varied = Product.objects.create(
            sku="SR-VARIED", name="Supplier Return Varied Frame"
        )
        cls.variant = ProductVariant.objects.create(
            product=cls.varied,
            name="Black",
            sku="SR-VARIED-BLK",
            attributes={"color": "black"},
        )
        cls.stock_a = BranchStock.objects.create(
            branch=cls.branch_a, product=cls.product, quantity_on_hand=0
        )
        cls.stock_b = BranchStock.objects.create(
            branch=cls.branch_b, product=cls.product, quantity_on_hand=0
        )
        cls.staff_a = User.objects.create_user(
            "supplier-return.staff.a@optico.local",
            "StaffA@12345",
            full_name="Supplier Return Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_a = User.objects.create_user(
            "supplier-return.manager.a@optico.local",
            "ManagerA@12345",
            full_name="Supplier Return Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.manager_b = User.objects.create_user(
            "supplier-return.manager.b@optico.local",
            "ManagerB@12345",
            full_name="Supplier Return Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.admin = User.objects.create_superuser(
            "supplier-return.admin@optico.local",
            "Admin@12345",
            full_name="Supplier Return Head Office",
            role=ROLE_SUPER_ADMIN,
        )

    def authenticate(self, email, password):
        response = self.client.post(
            "/api/auth/login/",
            {"email": email, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def bill_payload(self, **overrides):
        payload = {
            "branch": "SRA",
            "supplier": self.supplier.pk,
            "supplier_invoice_ref": f"SINV-{uuid.uuid4().hex[:10]}",
            "bill_date": "2026-11-29",
            "note": "Synthetic supplier-return bill",
            "lines": [
                {
                    "product": self.product.pk,
                    "quantity": 10,
                    "unit_cost": "100.00",
                }
            ],
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def create_bill(self, payload=None):
        return self.client.post(
            "/api/vendor-bills/", payload or self.bill_payload(), format="json"
        )

    def receive_bill(self, bill_id, payload=None):
        return self.client.post(
            f"/api/vendor-bills/{bill_id}/receive/",
            payload or {"retry_uuid": str(uuid.uuid4())},
            format="json",
        )

    def create_received_bill(self, lines=None):
        payload = self.bill_payload()
        if lines is not None:
            payload["lines"] = lines
        bill = self.create_bill(payload)
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        receipt = self.receive_bill(bill.data["id"])
        self.assertEqual(receipt.status_code, status.HTTP_201_CREATED, receipt.data)
        return bill.data["id"]

    def bill_lines(self, bill_id):
        response = self.client.get(f"/api/vendor-bills/{bill_id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data["lines"]

    def bill_detail(self, bill_id):
        response = self.client.get(f"/api/vendor-bills/{bill_id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data

    def return_payload(self, bill_id, quantity=3, line_index=0, **overrides):
        line = self.bill_lines(bill_id)[line_index]
        payload = {
            "reason": SUPPLIER_RETURN_REASON_DEFECTIVE,
            "reference": f"RTV-{uuid.uuid4().hex[:8]}",
            "note": "Synthetic supplier return",
            "lines": [{"bill_line": line["id"], "quantity": quantity}],
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def post_return(self, bill_id, payload):
        return self.client.post(
            f"/api/vendor-bills/{bill_id}/supplier-returns/", payload, format="json"
        )

    def post_credit(self, bill_id, return_id, payload=None):
        payload = payload or {
            "reference": f"SR-CREDIT-{uuid.uuid4().hex[:8]}",
            "retry_uuid": str(uuid.uuid4()),
        }
        return self.client.post(
            f"/api/vendor-bills/{bill_id}/supplier-returns/{return_id}/credit/",
            payload,
            format="json",
        )

    def test_partial_and_repeated_returns_post_one_movement_per_line(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        line_id = self.bill_lines(bill_id)[0]["id"]

        first = self.post_return(
            bill_id, self.return_payload(bill_id, 3, reference="RTV-PARTIAL")
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertFalse(first.data["replayed"])
        batch = first.data["supplier_return"]
        self.assertEqual(batch["bill"], bill_id)
        self.assertEqual(batch["reason"], SUPPLIER_RETURN_REASON_DEFECTIVE)
        self.assertEqual(batch["reference"], "RTV-PARTIAL")
        self.assertEqual(batch["actor_email"], self.manager_a.email)
        self.assertIsNotNone(batch["created_at"])
        self.assertEqual(batch["credit_amount"], "300.00")
        self.assertEqual(batch["credit_status"], "pending")
        self.assertEqual(batch["pending_credit_amount"], "300.00")
        self.assertEqual(len(batch["lines"]), 1)
        self.assertEqual(batch["lines"][0]["bill_line"], line_id)
        self.assertEqual(batch["lines"][0]["product"], self.product.pk)
        self.assertIsNone(batch["lines"][0]["variant"])
        self.assertEqual(batch["lines"][0]["credit_amount"], "300.00")

        detail = self.bill_detail(bill_id)
        self.assertEqual(detail["lines"][0]["returned_quantity"], 3)
        self.assertEqual(detail["lines"][0]["returnable_quantity"], 7)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 7)

        movements = StockMovement.objects.filter(entry_type=ENTRY_SUPPLIER_RETURN)
        self.assertEqual(movements.count(), 1)
        movement = movements.get()
        self.assertEqual(movement.branch_id, self.branch_a.pk)
        self.assertEqual(movement.product_id, self.product.pk)
        self.assertIsNone(movement.variant_id)
        self.assertEqual(movement.quantity_added, 0)
        self.assertEqual(movement.quantity_removed, 3)
        self.assertEqual(movement.balance_before, 10)
        self.assertEqual(movement.balance_after, 7)
        self.assertEqual(movement.adjustment_reason, SUPPLIER_RETURN_REASON_DEFECTIVE)
        self.assertEqual(movement.actor_id, self.manager_a.pk)
        self.assertEqual(SupplierReturnLine.objects.get().stock_movement_id, movement.pk)

        second = self.post_return(
            bill_id,
            self.return_payload(
                bill_id,
                2,
                reason=SUPPLIER_RETURN_REASON_WRONG_ITEM,
                reference="RTV-SECOND",
            ),
        )
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 5)
        self.assertEqual(SupplierReturnBatch.objects.filter(bill_id=bill_id).count(), 2)
        self.assertEqual(
            StockMovement.objects.filter(entry_type=ENTRY_SUPPLIER_RETURN).count(), 2
        )

        final = self.bill_detail(bill_id)
        self.assertEqual(final["lines"][0]["returned_quantity"], 5)
        self.assertEqual(final["lines"][0]["returnable_quantity"], 5)
        self.assertEqual(final["total_amount"], "1000.00")
        self.assertEqual(final["outstanding_amount"], "1000.00")
        self.assertEqual(len(final["payments"]), 0)
        self.assertEqual(len(final["supplier_returns"]), 2)
        self.assertEqual(final["supplier_return_summary"]["return_count"], 2)
        self.assertEqual(
            final["supplier_return_summary"]["pending_credit_amount"], "500.00"
        )
        self.assertEqual(VendorBillReceipt.objects.filter(bill_id=bill_id).count(), 1)

    def test_return_retry_replays_unchanged_and_conflicts_on_change(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        payload = self.return_payload(bill_id, 3, reference="RTV-RETRY")

        first = self.post_return(bill_id, payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        replay = self.post_return(bill_id, payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(replay.data["supplier_return"]["id"], first.data["supplier_return"]["id"])

        conflict = self.post_return(
            bill_id, dict(payload, reference="RTV-DIFFERENT")
        )
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 7)
        self.assertEqual(SupplierReturnBatch.objects.count(), 1)
        self.assertEqual(SupplierReturnLine.objects.count(), 1)
        self.assertEqual(
            StockMovement.objects.filter(entry_type=ENTRY_SUPPLIER_RETURN).count(), 1
        )

    def test_return_cannot_exceed_received_minus_already_returned(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        first = self.post_return(bill_id, self.return_payload(bill_id, 6))
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)

        too_many = self.post_return(bill_id, self.return_payload(bill_id, 5))
        self.assertEqual(
            too_many.status_code, status.HTTP_400_BAD_REQUEST, too_many.data
        )
        self.assertIn("remaining to return", str(too_many.data))
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 4)
        self.assertEqual(SupplierReturnBatch.objects.count(), 1)

        exact = self.post_return(bill_id, self.return_payload(bill_id, 4))
        self.assertEqual(exact.status_code, status.HTTP_201_CREATED, exact.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 0)
        self.assertEqual(
            self.bill_detail(bill_id)["lines"][0]["returnable_quantity"], 0
        )

    def test_return_cannot_reduce_reserved_stock(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        self.stock_a.quantity_reserved = 8
        self.stock_a.save(update_fields=["quantity_reserved"])

        blocked = self.post_return(bill_id, self.return_payload(bill_id, 3))
        self.assertEqual(
            blocked.status_code, status.HTTP_400_BAD_REQUEST, blocked.data
        )
        self.assertIn("reserved stock cannot be reduced", str(blocked.data))
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 10)
        self.assertEqual(SupplierReturnBatch.objects.count(), 0)

        allowed = self.post_return(bill_id, self.return_payload(bill_id, 2))
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED, allowed.data)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 8)
        self.assertEqual(self.stock_a.quantity_reserved, 8)

    def test_return_links_exact_product_variant(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill(
            lines=[
                {
                    "product": self.varied.pk,
                    "variant": self.variant.pk,
                    "quantity": 2,
                    "unit_cost": "50.00",
                }
            ]
        )
        response = self.post_return(bill_id, self.return_payload(bill_id, 1))
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return_line = response.data["supplier_return"]["lines"][0]
        self.assertEqual(return_line["product"], self.varied.pk)
        self.assertEqual(return_line["variant"], self.variant.pk)
        self.assertEqual(return_line["credit_amount"], "50.00")
        variant_stock = BranchStock.objects.get(
            branch=self.branch_a, product=self.varied, variant=self.variant
        )
        self.assertEqual(variant_stock.quantity_on_hand, 1)
        movement = StockMovement.objects.get(entry_type=ENTRY_SUPPLIER_RETURN)
        self.assertEqual(movement.product_id, self.varied.pk)
        self.assertEqual(movement.variant_id, self.variant.pk)

    def test_staff_and_cross_branch_manager_are_denied(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        line_id = self.bill_lines(bill_id)[0]["id"]
        return_id = self.post_return(
            bill_id, self.return_payload(bill_id, 1)
        ).data["supplier_return"]["id"]
        denied_payload = {
            "reason": SUPPLIER_RETURN_REASON_DEFECTIVE,
            "reference": "RTV-DENIED",
            "lines": [{"bill_line": line_id, "quantity": 1}],
            "retry_uuid": str(uuid.uuid4()),
        }

        self.authenticate("supplier-return.staff.a@optico.local", "StaffA@12345")
        self.assertEqual(
            self.client.get(
                f"/api/vendor-bills/{bill_id}/supplier-returns/"
            ).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.post_return(bill_id, self.return_payload(bill_id, 1)).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.post_credit(bill_id, return_id).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.authenticate(
            "supplier-return.manager.b@optico.local", "ManagerB@12345"
        )
        self.assertEqual(
            self.client.get(
                f"/api/vendor-bills/{bill_id}/supplier-returns/"
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.post_return(bill_id, denied_payload).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.post_credit(bill_id, return_id).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_unreceived_bill_cannot_be_returned(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill = self.create_bill()
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        response = self.post_return(
            bill.data["id"], self.return_payload(bill.data["id"], 1)
        )
        self.assertEqual(
            response.status_code, status.HTTP_400_BAD_REQUEST, response.data
        )
        self.assertIn("received vendor bills", str(response.data))
        self.assertEqual(SupplierReturnBatch.objects.count(), 0)

    def test_unpaid_bill_credit_applies_up_to_outstanding_and_replays(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        returned = self.post_return(bill_id, self.return_payload(bill_id, 3))
        self.assertEqual(returned.status_code, status.HTTP_201_CREATED, returned.data)
        return_id = returned.data["supplier_return"]["id"]
        payload = {
            "reference": "SR-CREDIT-UNPAID",
            "retry_uuid": str(uuid.uuid4()),
        }

        first = self.post_credit(bill_id, return_id, payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertEqual(first.data["credit"]["credit_amount"], "300.00")
        self.assertEqual(first.data["credit"]["applied_amount"], "300.00")
        self.assertEqual(first.data["credit"]["unapplied_amount"], "0.00")
        self.assertEqual(first.data["paid_amount"], "300.00")
        self.assertEqual(first.data["outstanding_amount"], "700.00")
        self.assertEqual(VendorBillPayment.objects.count(), 1)
        payment = VendorBillPayment.objects.get()
        self.assertEqual(payment.method, VENDOR_PAYMENT_SUPPLIER_CREDIT)
        self.assertEqual(payment.amount, Decimal("300.00"))
        self.assertEqual(payment.reference, "SR-CREDIT-UNPAID")

        summary = self.bill_detail(bill_id)
        self.assertEqual(summary["supplier_return_summary"]["pending_credit_amount"], "0.00")
        self.assertEqual(
            summary["supplier_return_summary"]["confirmed_credit_amount"], "300.00"
        )
        self.assertEqual(
            summary["supplier_return_summary"]["applied_credit_amount"], "300.00"
        )
        self.assertEqual(summary["supplier_returns"][0]["credit_status"], "confirmed")
        self.assertEqual(summary["supplier_returns"][0]["pending_credit_amount"], "0.00")

        replay = self.post_credit(bill_id, return_id, payload)
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(VendorBillPayment.objects.count(), 1)

        conflict = self.post_credit(
            bill_id, return_id, dict(payload, reference="SR-CREDIT-CHANGED")
        )
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.assertEqual(VendorBillPayment.objects.count(), 1)
        self.assertEqual(SupplierReturnCredit.objects.count(), 1)

    def test_fully_paid_bill_credit_is_recorded_as_unapplied(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        payment = self.client.post(
            f"/api/vendor-bills/{bill_id}/payments/",
            {
                "amount": "1000.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-FULL",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(payment.status_code, status.HTTP_201_CREATED, payment.data)
        returned = self.post_return(bill_id, self.return_payload(bill_id, 4))
        self.assertEqual(returned.status_code, status.HTTP_201_CREATED, returned.data)

        credit = self.post_credit(
            bill_id,
            returned.data["supplier_return"]["id"],
            {"reference": "SR-CREDIT-PAID", "retry_uuid": str(uuid.uuid4())},
        )
        self.assertEqual(credit.status_code, status.HTTP_201_CREATED, credit.data)
        self.assertEqual(credit.data["credit"]["credit_amount"], "400.00")
        self.assertEqual(credit.data["credit"]["applied_amount"], "0.00")
        self.assertEqual(credit.data["credit"]["unapplied_amount"], "400.00")
        self.assertEqual(credit.data["paid_amount"], "1000.00")
        self.assertEqual(credit.data["outstanding_amount"], "0.00")
        self.assertEqual(
            VendorBillPayment.objects.filter(
                method=VENDOR_PAYMENT_SUPPLIER_CREDIT
            ).count(),
            0,
        )
        summary = self.bill_detail(bill_id)
        self.assertEqual(
            summary["supplier_return_summary"]["unapplied_credit_amount"], "400.00"
        )

    def test_excess_credit_applies_only_current_outstanding(self):
        self.authenticate(
            "supplier-return.manager.a@optico.local", "ManagerA@12345"
        )
        bill_id = self.create_received_bill()
        partial = self.client.post(
            f"/api/vendor-bills/{bill_id}/payments/",
            {
                "amount": "950.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-PARTIAL",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(partial.status_code, status.HTTP_201_CREATED, partial.data)
        returned = self.post_return(bill_id, self.return_payload(bill_id, 10))
        self.assertEqual(returned.status_code, status.HTTP_201_CREATED, returned.data)

        credit = self.post_credit(
            bill_id,
            returned.data["supplier_return"]["id"],
            {"reference": "SR-CREDIT-EXCESS", "retry_uuid": str(uuid.uuid4())},
        )
        self.assertEqual(credit.status_code, status.HTTP_201_CREATED, credit.data)
        self.assertEqual(credit.data["credit"]["credit_amount"], "1000.00")
        self.assertEqual(credit.data["credit"]["applied_amount"], "50.00")
        self.assertEqual(credit.data["credit"]["unapplied_amount"], "950.00")
        self.assertEqual(credit.data["paid_amount"], "1000.00")
        self.assertEqual(credit.data["outstanding_amount"], "0.00")
        supplier_payment = VendorBillPayment.objects.get(
            method=VENDOR_PAYMENT_SUPPLIER_CREDIT
        )
        self.assertEqual(supplier_payment.amount, Decimal("50.00"))
        self.assertEqual(VendorBillPayment.objects.count(), 2)
        self.stock_a.refresh_from_db()
        self.assertEqual(self.stock_a.quantity_on_hand, 0)


class BarcodeGenerationApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch = Branch.objects.create(code="BC", name="Barcode Branch")
        cls.admin = User.objects.create_superuser(
            "barcode.admin@optico.local",
            "Admin@12345",
            full_name="Barcode Admin",
            role=ROLE_SUPER_ADMIN,
        )
        cls.staff = User.objects.create_user(
            "barcode.staff@optico.local",
            "StaffA@12345",
            full_name="Barcode Staff",
            role=ROLE_STAFF,
            branch=cls.branch,
        )

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def payload(self, **overrides):
        data = {
            "name": "Barcode Frame",
            "sku": "BARCODE-FRAME",
            "barcode": "",
            "category": "Frames",
            "brand": "Synthetic QA",
            "sell_price": "1250.00",
            "gst_rate": "5.00",
            "is_active": True,
        }
        data.update(overrides)
        return data

    def create_product(self, **overrides):
        self.authenticate(self.admin)
        response = self.client.post("/api/products/", self.payload(**overrides), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return response.data

    def detail(self, product_id):
        response = self.client.get(f"/api/products/{product_id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data

    def test_blank_product_barcode_is_generated_server_side_and_stable(self):
        created = self.create_product()
        code = created["barcode"]
        self.assertTrue(code.startswith("1"))
        self.assertEqual(len(code), 13)
        self.assertEqual(
            CatalogBarcode.objects.get(product_id=created["id"]).code_key,
            code.casefold(),
        )
        self.assertEqual(self.detail(created["id"])["barcode"], code)

        self.authenticate(self.admin)
        patched = self.client.patch(
            f"/api/products/{created['id']}/", {"name": "Renamed Barcode Frame"}, format="json"
        )
        self.assertEqual(patched.status_code, status.HTTP_200_OK, patched.data)
        self.assertEqual(patched.data["barcode"], code)
        self.assertEqual(self.detail(created["id"])["barcode"], code)

    def test_supplier_barcodes_keep_leading_zeros_and_survive_edits(self):
        variants = [
            {
                "name": "Black",
                "sku": "BARCODE-BLK",
                "barcode": "0002220001",
                "attributes": {"color": "Black"},
                "sell_price": "1250.00",
                "gst_rate": "5.00",
                "is_active": True,
            },
            {
                "name": "Blue",
                "sku": "BARCODE-BLU",
                "barcode": "",
                "attributes": {"color": "Blue"},
                "sell_price": "1299.00",
                "gst_rate": "5.00",
                "is_active": True,
            },
        ]
        created = self.create_product(
            sku="SUPPLIER-PARENT", barcode="0001110009", variants=json.dumps(variants)
        )
        self.assertEqual(created["barcode"], "0001110009")
        rows = self.detail(created["id"])["saved_variants"]
        self.assertEqual(rows[0]["barcode"], "0002220001")
        self.assertTrue(rows[1]["barcode"].startswith("2"))
        self.assertNotEqual(rows[0]["barcode"], rows[1]["barcode"])

        self.authenticate(self.admin)
        patched = self.client.patch(
            f"/api/products/{created['id']}/",
            {"name": "Edited supplier frame", "variants": rows},
            format="json",
        )
        self.assertEqual(patched.status_code, status.HTTP_200_OK, patched.data)
        after = self.detail(created["id"])
        self.assertEqual(after["barcode"], "0001110009")
        self.assertEqual([row["barcode"] for row in after["saved_variants"]], [
            "0002220001",
            rows[1]["barcode"],
        ])

    def test_new_variant_gets_its_own_generated_code_without_changing_existing(self):
        created = self.create_product(
            sku="ADD-VARIANT-PARENT",
            barcode="0003330009",
            variants=json.dumps([
                {
                    "name": "Existing",
                    "sku": "ADD-VARIANT-EXISTING",
                    "barcode": "0003330001",
                    "attributes": {"color": "Grey"},
                    "sell_price": "1000.00",
                    "gst_rate": "5.00",
                    "is_active": True,
                }
            ]),
        )
        rows = self.detail(created["id"])["saved_variants"]
        new_row = {
            "name": "New",
            "sku": "ADD-VARIANT-NEW",
            "barcode": "",
            "attributes": {"color": "Gold"},
            "sell_price": "1100.00",
            "gst_rate": "5.00",
            "is_active": True,
        }
        self.authenticate(self.admin)
        patched = self.client.patch(
            f"/api/products/{created['id']}/",
            {"variants": rows + [new_row]},
            format="json",
        )
        self.assertEqual(patched.status_code, status.HTTP_200_OK, patched.data)
        after = self.detail(created["id"])["saved_variants"]
        self.assertEqual(len(after), 2)
        self.assertEqual(after[0]["barcode"], "0003330001")
        self.assertTrue(after[1]["barcode"].startswith("2"))
        self.assertEqual(
            CatalogBarcode.objects.get(variant_id=after[1]["id"]).code_key,
            after[1]["barcode"].casefold(),
        )

    def test_product_and_variant_codes_are_distinct_and_variant_blank_stays_blank_when_inactive(self):
        first = self.create_product(sku="DISTINCT-ONE")
        second = self.create_product(sku="DISTINCT-TWO")
        varied = self.create_product(
            sku="DISTINCT-VARIED",
            variants=json.dumps([
                {
                    "name": "Active",
                    "sku": "DISTINCT-VAR-A",
                    "barcode": "",
                    "attributes": {"color": "Red"},
                    "is_active": True,
                },
                {
                    "name": "Inactive",
                    "sku": "DISTINCT-VAR-I",
                    "barcode": "",
                    "attributes": {"color": "Blue"},
                    "is_active": False,
                },
            ]),
        )
        codes = [
            first["barcode"],
            second["barcode"],
            *[row["barcode"] for row in self.detail(varied["id"])["saved_variants"]],
        ]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertTrue(all(code for code in codes[:3]))
        self.assertIsNone(codes[3])

    def test_cross_table_case_insensitive_barcode_conflict_is_rejected(self):
        product = self.create_product(sku="RESERVE-PARENT", barcode="RESERVE-001")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProductVariant.objects.create(
                    product=Product.objects.get(pk=product["id"]),
                    name="Conflict",
                    sku="RESERVE-CONFLICT",
                    barcode="reserve-001",
                    attributes={"color": "Black"},
                )
        self.authenticate(self.admin)
        response = self.client.post(
            "/api/products/",
            self.payload(
                sku="RESERVE-VARIANT-PARENT",
                barcode="",
                variants=json.dumps([
                    {
                        "name": "Conflict",
                        "sku": "RESERVE-VARIANT-CONFLICT",
                        "barcode": "REserve-001",
                        "attributes": {"color": "Black"},
                    }
                ]),
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)

    def test_pos_and_exact_barcode_lookups_use_generated_codes(self):
        simple = self.create_product(sku="LOOKUP-SIMPLE")
        varied = self.create_product(
            sku="LOOKUP-VARIED",
            variants=json.dumps([
                {
                    "name": "Black",
                    "sku": "LOOKUP-VAR-BLK",
                    "barcode": "",
                    "attributes": {"color": "Black"},
                    "sell_price": "1000.00",
                    "is_active": True,
                }
            ]),
        )
        variant = self.detail(varied["id"])["saved_variants"][0]
        BranchStock.objects.create(
            branch=self.branch,
            product_id=simple["id"],
            quantity_on_hand=2,
            reorder_level=1,
        )
        BranchStock.objects.create(
            branch=self.branch,
            product_id=varied["id"],
            variant_id=variant["id"],
            quantity_on_hand=3,
            reorder_level=1,
        )
        self.authenticate(self.staff)
        product_lookup = self.client.get(
            "/api/stock/items/", {"branch": "BC", "q": simple["barcode"]}
        )
        self.assertEqual(product_lookup.status_code, status.HTTP_200_OK, product_lookup.data)
        self.assertEqual(
            [row["id"] for row in product_lookup.data["products"]], [simple["id"]]
        )

        variant_lookup = self.client.get(
            "/api/stock/items/", {"branch": "BC", "q": variant["barcode"]}
        )
        self.assertEqual(variant_lookup.status_code, status.HTTP_200_OK, variant_lookup.data)
        row = variant_lookup.data["products"][0]
        self.assertEqual(row["id"], varied["id"])
        self.assertEqual([item["id"] for item in row["variants"]], [variant["id"]])

        product, resolved_variant, field, message = resolve_item(simple["barcode"], "")
        self.assertEqual(product.pk, simple["id"])
        self.assertIsNone(resolved_variant)
        self.assertIsNone(field)
        self.assertIsNone(message)

        product, resolved_variant, field, message = resolve_item(
            varied["sku"], variant["barcode"]
        )
        self.assertEqual(product.pk, varied["id"])
        self.assertEqual(resolved_variant.pk, variant["id"])
        self.assertIsNone(field)
        self.assertIsNone(message)

    def test_rendered_code128_svg_decodes_to_the_saved_value(self):
        created = self.create_product(sku="SVG-PARENT", barcode="0009876543210")
        variants = self.detail(created["id"])["saved_variants"]
        self.assertEqual(variants, [])
        for value in ("0009876543210", "1000000000001", "V123-ABC"):
            with self.subTest(value=value):
                text, checksum_ok = decode_svg(code128_svg(value))
                self.assertTrue(checksum_ok)
                self.assertEqual(text, value)


class BarcodeConcurrencyTests(TransactionTestCase):
    def test_concurrent_creation_reserves_distinct_codes(self):
        barrier = threading.Barrier(4)
        results = [None] * 4
        errors = []

        def worker(index):
            connection.close()
            try:
                barrier.wait(timeout=20)
                for attempt in range(40):
                    try:
                        with transaction.atomic():
                            product = Product.objects.create(
                                sku=f"CONCURRENT-{index}", name="Concurrent frame"
                            )
                            assign_generated_barcode(product, "product")
                            results[index] = product.barcode
                        return
                    except OperationalError as exc:
                        # SQLite has one writer at a time; retry a locked write
                        # so this check remains valid on the local test database.
                        if "locked" not in str(exc).lower():
                            raise
                        connection.close()
                        time.sleep(0.05)
                raise AssertionError("SQLite write lock did not clear")
            except Exception as exc:  # pragma: no cover - surfaced by assertions
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [])
        self.assertTrue(all(results))
        self.assertEqual(len(set(results)), 4)
        self.assertEqual(
            CatalogBarcode.objects.filter(code_key__in=[code.casefold() for code in results]).count(),
            4,
        )


class DashboardSummaryApiTests(APITestCase):
    @classmethod
    def _local_datetime(cls, day, hour):
        return datetime.combine(
            day, datetime_time(hour=hour), tzinfo=ZoneInfo(settings.TIME_ZONE)
        )

    @classmethod
    def create_invoice(
        cls, *, branch, customer, actor, invoice_number, total, paid, created_at, payments
    ):
        invoice = PosInvoice.objects.create(
            invoice_number=invoice_number,
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"dashboard-{invoice_number}",
            branch=branch,
            customer=customer,
            sales_executive=actor,
            operator=actor,
            status=(
                PosInvoice.STATUS_PAID if paid == total
                else PosInvoice.STATUS_PARTIALLY_PAID
            ),
            taxable_subtotal=total,
            gst_amount=Decimal("0.00"),
            round_off=Decimal("0.00"),
            total=total,
            paid=paid,
            rules_snapshot={},
        )
        PosInvoice.objects.filter(pk=invoice.pk).update(created_at=created_at)
        PosInvoiceLine.objects.create(
            invoice=invoice,
            product=cls.product,
            line_number=1,
            product_name=cls.product.name,
            sku=cls.product.sku,
            quantity=1,
            unit_price=total,
            gst_rate=Decimal("0.00"),
            taxable_value=total,
            gst_amount=Decimal("0.00"),
            line_total=total,
            price_source="product",
        )
        for amount, method, collected_at in payments:
            batch = PosPaymentBatch.objects.create(
                invoice=invoice,
                retry_uuid=uuid.uuid4(),
                request_fingerprint=f"dashboard-batch-{invoice.pk}-{uuid.uuid4()}",
                kind=PosPaymentBatch.KIND_SALE,
            )
            payment = PosPayment.objects.create(
                batch=batch,
                invoice=invoice,
                branch=branch,
                method=method,
                amount=Decimal(amount),
                collected_by=actor,
            )
            PosPayment.objects.filter(pk=payment.pk).update(collected_at=collected_at)
        invoice.refresh_from_db()
        return invoice

    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.day1 = cls.today - timedelta(days=1)
        cls.old_day = cls.today - timedelta(days=60)
        cls.branch_a = Branch.objects.create(code="DASH-A", name="Dashboard A")
        cls.branch_b = Branch.objects.create(code="DASH-B", name="Dashboard B")
        cls.staff_a = User.objects.create_user(
            "dashboard.staff@optico.local",
            "Dashboard@12345",
            full_name="Dashboard Staff",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_a = User.objects.create_user(
            "dashboard.manager@optico.local",
            "Dashboard@12345",
            full_name="Dashboard Manager",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.unassigned = User.objects.create_user(
            "dashboard.unassigned@optico.local",
            "Dashboard@12345",
            full_name="Unassigned Staff",
            role=ROLE_STAFF,
        )
        cls.admin = User.objects.create_superuser(
            "dashboard.admin@optico.local",
            "Dashboard@12345",
            full_name="Dashboard Admin",
            role=ROLE_SUPER_ADMIN,
        )
        cls.customer_a = Customer.objects.create(
            name="Dashboard Customer A",
            phone="9000000201",
            originating_branch=cls.branch_a,
            created_by=cls.staff_a,
            updated_by=cls.staff_a,
        )
        cls.customer_b = Customer.objects.create(
            name="Dashboard Customer B",
            phone="9000000202",
            originating_branch=cls.branch_b,
            created_by=cls.staff_a,
            updated_by=cls.staff_a,
        )
        cls.product = Product.objects.create(
            sku="DASH-SKU-01",
            barcode="DASH-BAR-01",
            name="Dashboard Stock Item",
            sell_price=Decimal("100.00"),
            gst_rate=Decimal("0.00"),
        )
        product_b = Product.objects.create(
            sku="DASH-SKU-02",
            barcode="DASH-BAR-02",
            name="Other Branch Stock Item",
            sell_price=Decimal("100.00"),
            gst_rate=Decimal("0.00"),
        )

        cls.invoice_a = cls.create_invoice(
            branch=cls.branch_a,
            customer=cls.customer_a,
            actor=cls.staff_a,
            invoice_number="DASH-A-1",
            total=Decimal("5000.00"),
            paid=Decimal("5000.00"),
            created_at=cls._local_datetime(cls.day1, 9),
            payments=[
                ("1000.00", PosPayment.METHOD_CASH, cls._local_datetime(cls.day1, 10)),
                ("2000.00", PosPayment.METHOD_CARD, cls._local_datetime(cls.day1, 11)),
                ("2000.00", PosPayment.METHOD_GPAY, cls._local_datetime(cls.today, 10)),
            ],
        )
        cls.create_invoice(
            branch=cls.branch_b,
            customer=cls.customer_b,
            actor=cls.staff_a,
            invoice_number="DASH-B-1",
            total=Decimal("9000.00"),
            paid=Decimal("9000.00"),
            created_at=cls._local_datetime(cls.day1, 12),
            payments=[
                ("9000.00", PosPayment.METHOD_CASH, cls._local_datetime(cls.day1, 13)),
            ],
        )
        cls.create_invoice(
            branch=cls.branch_a,
            customer=cls.customer_a,
            actor=cls.staff_a,
            invoice_number="DASH-A-OLD",
            total=Decimal("700.00"),
            paid=Decimal("200.00"),
            created_at=cls._local_datetime(cls.old_day, 9),
            payments=[
                ("200.00", PosPayment.METHOD_CASH, cls._local_datetime(cls.old_day, 10)),
            ],
        )
        old_paid_invoice = cls.create_invoice(
            branch=cls.branch_a,
            customer=cls.customer_a,
            actor=cls.staff_a,
            invoice_number="DASH-A-DELIVERED",
            total=Decimal("1000.00"),
            paid=Decimal("1000.00"),
            created_at=cls._local_datetime(cls.old_day, 11),
            payments=[
                ("1000.00", PosPayment.METHOD_CASH, cls._local_datetime(cls.old_day, 12)),
            ],
        )

        BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.product,
            quantity_on_hand=3,
            quantity_reserved=2,
            reorder_level=5,
        )
        BranchStock.objects.create(
            branch=cls.branch_a,
            product=product_b,
            quantity_on_hand=10,
            quantity_reserved=5,
            reorder_level=5,
        )
        BranchStock.objects.create(
            branch=cls.branch_b,
            product=product_b,
            quantity_on_hand=1,
            quantity_reserved=0,
            reorder_level=2,
        )

        Order.objects.create(
            branch=cls.branch_a,
            invoice=cls.invoice_a,
            customer=cls.customer_a,
            sales_executive=cls.staff_a,
            created_by=cls.staff_a,
            status=ORDER_AWAITING_SOURCING,
            retry_uuid=uuid.uuid4(),
            request_fingerprint="dashboard-pending-order",
        )
        Order.objects.create(
            branch=cls.branch_a,
            invoice=old_paid_invoice,
            customer=cls.customer_a,
            sales_executive=cls.staff_a,
            created_by=cls.staff_a,
            status=ORDER_DELIVERED,
            delivered_at=cls._local_datetime(cls.old_day, 15),
            retry_uuid=uuid.uuid4(),
            request_fingerprint="dashboard-delivered-order",
        )

        CustomerReturn.objects.create(
            invoice=cls.invoice_a,
            invoice_line=cls.invoice_a.lines.first(),
            branch=cls.branch_a,
            product=cls.product,
            actor=cls.staff_a,
            quantity=1,
            reason="changed_mind",
            condition="non_resellable",
            retry_uuid=uuid.uuid4(),
            request_fingerprint="dashboard-return",
        )

    def setUp(self):
        self.client.force_authenticate(user=self.staff_a)

    def dashboard(self, **params):
        return self.client.get("/api/dashboard/", params)

    def test_custom_filter_separates_billing_and_collection_dates(self):
        day1 = self.dashboard(
            preset="custom", start=self.day1.isoformat(), end=self.day1.isoformat()
        )
        self.assertEqual(day1.status_code, status.HTTP_200_OK, day1.data)
        self.assertEqual(day1.data["totals"]["invoice_count"], 1)
        self.assertEqual(day1.data["totals"]["billed_amount"], "5000.00")
        self.assertEqual(day1.data["totals"]["net_collected_amount"], "3000.00")

        day2 = self.dashboard(
            preset="custom", start=self.today.isoformat(), end=self.today.isoformat()
        )
        self.assertEqual(day2.status_code, status.HTTP_200_OK, day2.data)
        self.assertEqual(day2.data["totals"]["invoice_count"], 0)
        self.assertEqual(day2.data["totals"]["billed_amount"], "0.00")
        self.assertEqual(day2.data["totals"]["net_collected_amount"], "2000.00")

    def test_today_and_month_use_shop_timezone(self):
        today = self.dashboard(preset="today")
        self.assertEqual(today.status_code, status.HTTP_200_OK, today.data)
        self.assertEqual(today.data["period"]["timezone"], settings.TIME_ZONE)
        self.assertEqual(today.data["period"]["start_date"], self.today.isoformat())
        self.assertEqual(today.data["totals"]["net_collected_amount"], "2000.00")

        month = self.dashboard(preset="month")
        self.assertEqual(month.status_code, status.HTTP_200_OK, month.data)
        self.assertEqual(
            month.data["period"]["start_date"], self.today.replace(day=1).isoformat()
        )
        day1_in_month = self.day1.month == self.today.month
        expected_billed = "5000.00" if day1_in_month else "0.00"
        self.assertEqual(month.data["totals"]["billed_amount"], expected_billed)

    def test_outstanding_is_current_snapshot_and_ignores_date_filter(self):
        for params in (
            {},
            {"preset": "custom", "start": self.day1.isoformat(), "end": self.day1.isoformat()},
            {"preset": "custom", "start": self.today.isoformat(), "end": self.today.isoformat()},
        ):
            response = self.dashboard(**params)
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
            snapshot = response.data["totals"]["outstanding_snapshot"]
            self.assertEqual(snapshot["outstanding_amount"], "500.00")
            self.assertEqual(snapshot["outstanding_invoice_count"], 1)
            self.assertIn("does not change with the date filter", snapshot["note"])

    def test_split_tenders_are_summed_and_refunds_are_explicitly_zero(self):
        response = self.dashboard(
            preset="custom", start=self.day1.isoformat(), end=self.day1.isoformat()
        )
        totals = response.data["totals"]
        self.assertEqual(totals["collection_count"], 2)
        self.assertEqual(totals["gross_collected_amount"], "3000.00")
        self.assertEqual(totals["refunded_amount"], "0.00")
        self.assertEqual(totals["net_collected_amount"], "3000.00")
        by_method = {row["method"]: row["amount"] for row in totals["by_method"]}
        self.assertEqual(by_method["cash"], "1000.00")
        self.assertEqual(by_method["card"], "2000.00")

    def test_low_stock_uses_available_stock_after_reservations(self):
        response = self.dashboard()
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["low_stock"]["count"], 2)
        by_sku = {row["product_sku"]: row for row in response.data["low_stock"]["items"]}
        self.assertEqual(by_sku["DASH-SKU-01"]["quantity_available"], 1)
        self.assertEqual(by_sku["DASH-SKU-02"]["quantity_available"], 5)
        self.assertTrue(
            all(row["branch_code"] == "DASH-A" for row in response.data["low_stock"]["items"])
        )

    def test_pending_orders_exclude_delivered_orders(self):
        response = self.dashboard()
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        pending = response.data["pending_orders"]
        self.assertEqual(pending["count"], 1)
        self.assertEqual(pending["items"][0]["invoice_number"], "DASH-A-1")
        self.assertEqual(pending["items"][0]["status"], ORDER_AWAITING_SOURCING)

    def test_branch_scope_and_head_office_selection(self):
        denied = self.dashboard(branch="DASH-B")
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        branch_b = self.dashboard(
            preset="custom", start=self.day1.isoformat(), end=self.day1.isoformat(),
            branch="DASH-B",
        )
        self.assertEqual(branch_b.status_code, status.HTTP_200_OK, branch_b.data)
        self.assertEqual(branch_b.data["scope"]["branch"]["code"], "DASH-B")
        self.assertEqual(branch_b.data["totals"]["billed_amount"], "9000.00")

        consolidated = self.dashboard(
            preset="custom", start=self.day1.isoformat(), end=self.day1.isoformat(),
            branch="all",
        )
        self.assertEqual(consolidated.status_code, status.HTTP_200_OK, consolidated.data)
        self.assertEqual(consolidated.data["scope"]["scope"], "all")
        self.assertEqual(consolidated.data["totals"]["billed_amount"], "14000.00")
        self.assertTrue(consolidated.data["capabilities"]["can_select_branch"])

        self.client.force_authenticate(user=self.manager_a)
        denied_all = self.dashboard(branch="all")
        self.assertEqual(denied_all.status_code, status.HTTP_403_FORBIDDEN)

    def test_posted_refunds_reduce_net_collections_by_refund_date(self):
        def add_refund(amount, when, method):
            batch = PosRefundBatch.objects.create(
                invoice=self.invoice_a,
                branch=self.branch_a,
                actor=self.manager_a,
                method=method,
                amount=Decimal(amount),
                reason=REFUND_REASON_CUSTOMER_REQUEST,
                reference="DASH-REFUND",
                retry_uuid=uuid.uuid4(),
                request_fingerprint=f"dashboard-refund-{uuid.uuid4().hex[:32]}",
            )
            refund = PosRefund.objects.create(
                batch=batch,
                invoice=self.invoice_a,
                branch=self.branch_a,
                method=method,
                amount=Decimal(amount),
                actor=self.manager_a,
            )
            PosRefundBatch.objects.filter(pk=batch.pk).update(refunded_at=when)
            PosRefund.objects.filter(pk=refund.pk).update(refunded_at=when)

        add_refund("500.00", self._local_datetime(self.day1, 12), PosPayment.METHOD_CASH)
        add_refund("300.00", self._local_datetime(self.today, 11), PosPayment.METHOD_CARD)

        day1 = self.dashboard(
            preset="custom", start=self.day1.isoformat(), end=self.day1.isoformat()
        )
        self.assertEqual(day1.status_code, status.HTTP_200_OK, day1.data)
        self.assertEqual(day1.data["totals"]["gross_collected_amount"], "3000.00")
        self.assertEqual(day1.data["totals"]["refunded_amount"], "500.00")
        self.assertEqual(day1.data["totals"]["net_collected_amount"], "2500.00")
        self.assertEqual(day1.data["totals"]["reversals"]["refund_count"], 1)

        today = self.dashboard(preset="today")
        self.assertEqual(today.data["totals"]["gross_collected_amount"], "2000.00")
        self.assertEqual(today.data["totals"]["refunded_amount"], "300.00")
        self.assertEqual(today.data["totals"]["net_collected_amount"], "1700.00")

        snapshot = today.data["totals"]["outstanding_snapshot"]
        self.assertEqual(snapshot["refunded_amount"], "800.00")
        self.assertEqual(snapshot["settled_amount"], "6200.00")
        self.assertEqual(snapshot["net_settled_amount"], "5400.00")
        self.assertEqual(snapshot["outstanding_amount"], "1300.00")

    def test_cancelled_invoice_is_separated_from_billed_and_outstanding(self):
        before = self.dashboard()
        before_snapshot = before.data["totals"]["outstanding_snapshot"]

        invoice = self.create_invoice(
            branch=self.branch_a,
            customer=self.customer_a,
            actor=self.staff_a,
            invoice_number=f"DASH-CANCEL-{uuid.uuid4().hex[:8]}",
            total=Decimal("2000.00"),
            paid=Decimal("500.00"),
            created_at=self._local_datetime(self.day1, 14),
            payments=[
                ("500.00", PosPayment.METHOD_CASH, self._local_datetime(self.day1, 15)),
            ],
        )
        with_invoice = self.dashboard()
        with_snapshot = with_invoice.data["totals"]["outstanding_snapshot"]
        self.assertEqual(
            Decimal(with_snapshot["billed_amount"]) - Decimal(before_snapshot["billed_amount"]),
            Decimal("2000.00"),
        )
        self.assertEqual(
            Decimal(with_snapshot["outstanding_amount"])
            - Decimal(before_snapshot["outstanding_amount"]),
            Decimal("1500.00"),
        )

        self.client.force_authenticate(user=self.manager_a)
        response = self.client.post(
            f"/api/pos/invoices/{invoice.pk}/cancel/",
            {
                "reason": CANCELLATION_REASON_CUSTOMER_REQUEST,
                "reference": "DASH-CANCEL",
                "note": "Dashboard reversal QA",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(
            response.data["cancellation_record"]["outstanding_at_cancellation"],
            "1500.00",
        )
        self.assertIsNone(response.data["cancellation_record"]["refund"])
        self.assertEqual(
            response.data["cancellation_record"]["refund_pending"][
                "refund_pending_amount"
            ],
            "500.00",
        )

        after_snapshot = self.dashboard().data["totals"]["outstanding_snapshot"]
        self.assertEqual(
            Decimal(after_snapshot["billed_amount"]),
            Decimal(with_snapshot["billed_amount"]) - Decimal("2000.00"),
        )
        self.assertEqual(
            Decimal(after_snapshot["outstanding_amount"]),
            Decimal(with_snapshot["outstanding_amount"]) - Decimal("1500.00"),
        )
        self.assertEqual(
            int(after_snapshot["cancelled_invoice_count"]),
            int(before_snapshot["cancelled_invoice_count"]) + 1,
        )
        self.assertGreaterEqual(
            Decimal(after_snapshot["cancelled_billed_amount"]), Decimal("2000.00")
        )

    def test_gross_billed_reversals_and_refunds_use_their_own_dates(self):
        def totals_for(day):
            response = self.dashboard(
                preset="custom", start=day.isoformat(), end=day.isoformat()
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
            return response.data["totals"]

        def delta(after, before, key):
            return Decimal(after[key]) - Decimal(before[key])

        before_day1 = totals_for(self.day1)
        before_today = totals_for(self.today)
        before_old = totals_for(self.old_day)
        before_snapshot = before_today["outstanding_snapshot"]

        invoice = self.create_invoice(
            branch=self.branch_a,
            customer=self.customer_a,
            actor=self.staff_a,
            invoice_number=f"DASH-DATES-{uuid.uuid4().hex[:8]}",
            total=Decimal("1000.00"),
            paid=Decimal("1000.00"),
            created_at=self._local_datetime(self.day1, 16),
            payments=[
                ("1000.00", PosPayment.METHOD_CASH, self._local_datetime(self.day1, 17)),
            ],
        )
        self.client.force_authenticate(user=self.manager_a)
        cancel = self.client.post(
            f"/api/pos/invoices/{invoice.pk}/cancel/",
            {
                "reason": CANCELLATION_REASON_CUSTOMER_REQUEST,
                "reference": "DASH-DATES-CANCEL",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(cancel.status_code, status.HTTP_201_CREATED, cancel.data)
        refund = self.client.post(
            f"/api/pos/invoices/{invoice.pk}/refunds/",
            {
                "tenders": [{"method": "cash", "amount": "500.00"}],
                "reason": REFUND_REASON_INVOICE_CANCELLATION,
                "reference": "DASH-DATES-REFUND",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(refund.status_code, status.HTTP_201_CREATED, refund.data)
        batch = PosRefundBatch.objects.get(invoice=invoice)
        PosRefundBatch.objects.filter(pk=batch.pk).update(
            refunded_at=self._local_datetime(self.old_day, 12)
        )
        PosRefund.objects.filter(batch=batch).update(
            refunded_at=self._local_datetime(self.old_day, 12)
        )

        after_day1 = totals_for(self.day1)
        after_today = totals_for(self.today)
        after_old = totals_for(self.old_day)
        self.assertEqual(delta(after_day1, before_day1, "gross_billed_amount"), Decimal("1000.00"))
        self.assertEqual(
            delta(after_day1, before_day1, "cancellation_reversal_amount"), Decimal("0.00")
        )
        self.assertEqual(delta(after_day1, before_day1, "net_billed_amount"), Decimal("1000.00"))
        self.assertEqual(delta(after_day1, before_day1, "refunded_amount"), Decimal("0.00"))
        self.assertEqual(
            delta(after_today, before_today, "cancellation_reversal_amount"),
            Decimal("1000.00"),
        )
        self.assertEqual(
            delta(after_today, before_today, "net_billed_amount"), Decimal("-1000.00")
        )
        self.assertEqual(delta(after_today, before_today, "refunded_amount"), Decimal("0.00"))
        self.assertEqual(delta(after_old, before_old, "refunded_amount"), Decimal("500.00"))
        self.assertEqual(
            delta(after_old, before_old, "net_collected_amount"), Decimal("-500.00")
        )
        self.assertEqual(
            int(after_old["reversals"]["refund_count"])
            - int(before_old["reversals"]["refund_count"]),
            1,
        )
        self.assertEqual(
            after_today["labels"]["gross_billed_amount"],
            "Gross billed (invoice date)",
        )
        self.assertEqual(
            after_today["labels"]["cancellation_reversal_amount"],
            "Cancellation reversals (cancellation date)",
        )
        self.assertEqual(
            after_today["labels"]["refunded_amount"],
            "Recorded refunds (refund date)",
        )

        after_snapshot = after_today["outstanding_snapshot"]
        self.assertEqual(
            Decimal(after_snapshot["outstanding_amount"])
            - Decimal(before_snapshot["outstanding_amount"]),
            Decimal("0.00"),
        )
        self.assertEqual(
            Decimal(after_snapshot["refund_pending_amount"])
            - Decimal(before_snapshot["refund_pending_amount"]),
            Decimal("500.00"),
        )
        self.assertIn("not a customer receivable", after_snapshot["note"])

    def test_permissions_and_filter_validation(self):
        self.client.force_authenticate(user=self.unassigned)
        self.assertEqual(self.dashboard().status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.staff_a)
        self.assertEqual(self.dashboard(preset="yesterday").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.dashboard(preset="custom").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            self.dashboard(
                preset="custom", start=self.today.isoformat(), end=self.day1.isoformat()
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.dashboard(preset="custom", start="29-11-2026", end="29-11-2026").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.client.logout()
        self.assertEqual(self.dashboard().status_code, status.HTTP_401_UNAUTHORIZED)


class PosRefundApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="REFA", name="Refund Branch A")
        cls.branch_b = Branch.objects.create(code="REFB", name="Refund Branch B")
        cls.manager_a = User.objects.create_user(
            "refund.manager.a@optico.local",
            "Refund@12345",
            full_name="Refund Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.staff_a = User.objects.create_user(
            "refund.staff.a@optico.local",
            "Refund@12345",
            full_name="Refund Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_b = User.objects.create_user(
            "refund.manager.b@optico.local",
            "Refund@12345",
            full_name="Refund Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.admin = User.objects.create_superuser(
            "refund.admin@optico.local",
            "Refund@12345",
            full_name="Refund Super Admin",
            role=ROLE_SUPER_ADMIN,
        )
        cls.customer = Customer.objects.create(
            name="Refund QA Customer",
            phone="9000000301",
            originating_branch=cls.branch_a,
            created_by=cls.manager_a,
            updated_by=cls.manager_a,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.manager_a)

    def create_invoice(self, *, total="1400.00", paid="1400.00", tenders=None):
        total = Decimal(str(total))
        paid = Decimal(str(paid))
        invoice = PosInvoice.objects.create(
            invoice_number=f"REF-{uuid.uuid4().hex[:12]}",
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"refund-invoice-{uuid.uuid4().hex[:48]}",
            branch=self.branch_a,
            customer=self.customer,
            sales_executive=self.manager_a,
            operator=self.manager_a,
            status=(
                PosInvoice.STATUS_PAID
                if paid == total
                else PosInvoice.STATUS_PARTIALLY_PAID
            ),
            taxable_subtotal=total,
            gst_amount=Decimal("0.00"),
            round_off=Decimal("0.00"),
            total=total,
            paid=paid,
            rules_snapshot={},
        )
        if tenders is None:
            tenders = [{"method": PosPayment.METHOD_CASH, "amount": paid}]
        batch = PosPaymentBatch.objects.create(
            invoice=invoice,
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"refund-batch-{uuid.uuid4().hex[:48]}",
            kind=PosPaymentBatch.KIND_SALE,
        )
        for tender in tenders:
            PosPayment.objects.create(
                batch=batch,
                invoice=invoice,
                branch=self.branch_a,
                method=tender["method"],
                amount=Decimal(str(tender["amount"])),
                reference=tender.get("reference", ""),
                collected_by=self.manager_a,
            )
        return invoice

    def refund_payload(self, *, amount="500.00", method="cash", **overrides):
        payload = {
            "tenders": [
                {
                    "method": method,
                    "amount": amount,
                    "reference": "REFUND-QA-01" if method != "cash" else "",
                }
            ],
            "reason": REFUND_REASON_CUSTOMER_REQUEST,
            "reference": "REFUND-QA-01",
            "note": "Synthetic refund QA",
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def post_refund(self, invoice, payload):
        return self.client.post(
            f"/api/pos/invoices/{invoice.pk}/refunds/", payload, format="json"
        )

    def test_partial_then_full_refund_preserves_original_payment(self):
        invoice = self.create_invoice()
        first = self.post_refund(invoice, self.refund_payload(amount="500.00"))
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertEqual(first.data["refunded_amount"], "500.00")
        self.assertEqual(first.data["remaining_refundable_amount"], "900.00")
        self.assertEqual(
            first.data["refund"]["original_payment_snapshot"][0]["amount"], "1400.00"
        )
        self.assertEqual(
            first.data["split_tender_refund_policy"]["status"],
            SPLIT_TENDER_POLICY_ORIGINAL_MODES,
        )

        second = self.post_refund(invoice, self.refund_payload(amount="900.00"))
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.data)
        self.assertEqual(second.data["refunded_amount"], "1400.00")
        self.assertEqual(second.data["remaining_refundable_amount"], "0.00")

        invoice.refresh_from_db()
        self.assertEqual(invoice.paid, Decimal("1400.00"))
        self.assertEqual(invoice.payments.count(), 1)
        self.assertEqual(PosRefund.objects.filter(invoice=invoice).count(), 2)

    def test_retry_replays_refund_and_changed_payload_conflicts(self):
        invoice = self.create_invoice()
        key = str(uuid.uuid4())
        payload = self.refund_payload(amount="400.00", retry_uuid=key)
        first = self.post_refund(invoice, payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)

        replay = self.post_refund(invoice, dict(payload))
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 1)

        conflict = self.post_refund(
            invoice, self.refund_payload(amount="401.00", retry_uuid=key)
        )
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 1)

    def test_over_refund_is_rejected_without_posting_anything(self):
        invoice = self.create_invoice(total="1000.00", paid="1000.00")
        response = self.post_refund(invoice, self.refund_payload(amount="1000.01"))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(PosRefund.objects.filter(invoice=invoice).exists())

    def test_explicit_split_refund_uses_only_original_tender_modes(self):
        invoice = self.create_invoice(
            tenders=[
                {"method": PosPayment.METHOD_CASH, "amount": Decimal("500.00")},
                {
                    "method": PosPayment.METHOD_GPAY,
                    "amount": Decimal("900.00"),
                    "reference": "ORIG-GPAY-1",
                },
            ]
        )
        payload = self.refund_payload(
            tenders=[
                {"method": "cash", "amount": "200.00"},
                {"method": "gpay", "amount": "300.00", "reference": "REF-SPLIT-GPAY"},
            ]
        )
        response = self.post_refund(invoice, payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        refund = response.data["refund"]
        self.assertEqual(refund["method"], REFUND_METHOD_SPLIT)
        self.assertEqual(refund["split_tender_policy"], SPLIT_TENDER_POLICY_ORIGINAL_MODES)
        self.assertEqual(len(refund["tenders"]), 2)
        self.assertEqual(len(refund["original_payment_snapshot"]), 2)
        self.assertTrue(all(row["payment"] is None for row in refund["tenders"]))

    def test_refund_is_capped_per_original_tender_mode(self):
        invoice = self.create_invoice(
            total="1000.00",
            paid="1000.00",
            tenders=[
                {"method": PosPayment.METHOD_CASH, "amount": Decimal("400.00")},
                {
                    "method": PosPayment.METHOD_GPAY,
                    "amount": Decimal("600.00"),
                    "reference": "ORIG-GPAY-2",
                },
            ],
        )
        response = self.post_refund(
            invoice,
            self.refund_payload(
                tenders=[{"method": "cash", "amount": "400.01"}]
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn("cash", str(response.data["tenders"][0]))
        self.assertEqual(PosRefund.objects.filter(invoice=invoice).count(), 0)

        allowed = self.post_refund(
            invoice,
            self.refund_payload(
                tenders=[
                    {"method": "cash", "amount": "400.00"},
                    {"method": "gpay", "amount": "600.00", "reference": "REF-GPAY-FULL"},
                ]
            ),
        )
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED, allowed.data)
        self.assertEqual(allowed.data["refunded_amount"], "1000.00")
        self.assertEqual(allowed.data["remaining_refundable_amount"], "0.00")

    def test_refund_cannot_use_a_tender_mode_absent_from_original_payment(self):
        invoice = self.create_invoice(
            tenders=[{"method": PosPayment.METHOD_CASH, "amount": Decimal("1400.00")}]
        )
        response = self.post_refund(
            invoice,
            self.refund_payload(
                tenders=[{"method": "card", "amount": "100.00", "reference": "REF-CARD"}]
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn("original payment tender modes", str(response.data["tenders"][0]))

    def test_roles_and_original_invoice_branch_are_enforced(self):
        invoice = self.create_invoice()

        self.client.force_authenticate(user=self.staff_a)
        denied_staff = self.post_refund(invoice, self.refund_payload())
        self.assertEqual(
            denied_staff.status_code, status.HTTP_403_FORBIDDEN, denied_staff.data
        )

        self.client.force_authenticate(user=self.manager_b)
        denied_branch = self.post_refund(invoice, self.refund_payload())
        self.assertEqual(
            denied_branch.status_code, status.HTTP_403_FORBIDDEN, denied_branch.data
        )

        self.client.force_authenticate(user=self.admin)
        wrong_branch = self.post_refund(
            invoice, self.refund_payload(branch="REFB")
        )
        self.assertEqual(
            wrong_branch.status_code, status.HTTP_400_BAD_REQUEST, wrong_branch.data
        )
        allowed = self.post_refund(invoice, self.refund_payload(branch="REFA"))
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED, allowed.data)


class PosInvoiceCancellationApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch_a = Branch.objects.create(code="CNLA", name="Cancellation Branch A")
        cls.branch_b = Branch.objects.create(code="CNLB", name="Cancellation Branch B")
        cls.product = Product.objects.create(
            sku="CNL-SKU-01",
            barcode="8907777777790",
            name="Cancellation QA Frame",
            sell_price=Decimal("500.00"),
            gst_rate=Decimal("0.00"),
        )
        cls.manager_a = User.objects.create_user(
            "cancel.manager.a@optico.local",
            "Cancel@12345",
            full_name="Cancellation Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.staff_a = User.objects.create_user(
            "cancel.staff.a@optico.local",
            "Cancel@12345",
            full_name="Cancellation Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.manager_b = User.objects.create_user(
            "cancel.manager.b@optico.local",
            "Cancel@12345",
            full_name="Cancellation Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.admin = User.objects.create_superuser(
            "cancel.admin@optico.local",
            "Cancel@12345",
            full_name="Cancellation Super Admin",
            role=ROLE_SUPER_ADMIN,
        )
        cls.customer = Customer.objects.create(
            name="Cancellation QA Customer",
            phone="9000000302",
            originating_branch=cls.branch_a,
            created_by=cls.manager_a,
            updated_by=cls.manager_a,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.manager_a)

    def create_invoice(
        self, *, quantity=1, on_hand=5, paid=None, total=None, tenders=None
    ):
        total = Decimal(str(total if total is not None else 500 * quantity))
        paid = Decimal(str(paid if paid is not None else total))
        invoice = PosInvoice.objects.create(
            invoice_number=f"CNL-{uuid.uuid4().hex[:12]}",
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"cancel-invoice-{uuid.uuid4().hex[:44]}",
            branch=self.branch_a,
            customer=self.customer,
            sales_executive=self.manager_a,
            operator=self.manager_a,
            status=(
                PosInvoice.STATUS_PAID
                if paid == total
                else PosInvoice.STATUS_PARTIALLY_PAID
            ),
            taxable_subtotal=total,
            gst_amount=Decimal("0.00"),
            round_off=Decimal("0.00"),
            total=total,
            paid=paid,
            rules_snapshot={},
        )
        line = PosInvoiceLine.objects.create(
            invoice=invoice,
            product=self.product,
            line_number=1,
            product_name=self.product.name,
            sku=self.product.sku,
            barcode=self.product.barcode,
            quantity=quantity,
            unit_price=Decimal("500.00"),
            gst_rate=Decimal("0.00"),
            taxable_value=Decimal("500.00") * quantity,
            gst_amount=Decimal("0.00"),
            line_total=Decimal("500.00") * quantity,
            price_source="product",
        )
        stock, _ = BranchStock.objects.get_or_create(
            branch=self.branch_a,
            product=self.product,
            variant=None,
            defaults={"quantity_on_hand": on_hand},
        )
        stock.quantity_on_hand = on_hand
        stock.save(update_fields=["quantity_on_hand", "updated_at"])
        StockMovement.objects.create(
            branch=self.branch_a,
            product=self.product,
            entry_type="sale_deduction",
            quantity_added=0,
            quantity_removed=quantity,
            balance_before=on_hand + quantity,
            balance_after=on_hand,
            reference=invoice.invoice_number,
            actor=self.manager_a,
            idempotency_key=f"cancel-sale-{uuid.uuid4()}",
        )
        if paid > 0:
            if tenders is None:
                tenders = [{"method": PosPayment.METHOD_CASH, "amount": paid}]
            batch = PosPaymentBatch.objects.create(
                invoice=invoice,
                retry_uuid=uuid.uuid4(),
                request_fingerprint=f"cancel-payment-{uuid.uuid4().hex[:40]}",
                kind=PosPaymentBatch.KIND_SALE,
            )
            for tender in tenders:
                PosPayment.objects.create(
                    batch=batch,
                    invoice=invoice,
                    branch=self.branch_a,
                    method=tender["method"],
                    amount=Decimal(str(tender["amount"])),
                    reference=tender.get("reference", ""),
                    collected_by=self.manager_a,
                )
        return invoice, line, stock

    def cancel_payload(self, **overrides):
        payload = {
            "reason": CANCELLATION_REASON_CUSTOMER_REQUEST,
            "reference": "CNL-QA-01",
            "note": "Synthetic cancellation QA",
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def post_cancel(self, invoice, payload):
        return self.client.post(
            f"/api/pos/invoices/{invoice.pk}/cancel/", payload, format="json"
        )

    def test_unpaid_partially_paid_and_fully_paid_cancellations_are_auditable(self):
        for paid in (Decimal("0.00"), Decimal("250.00"), Decimal("500.00")):
            with self.subTest(paid=paid):
                invoice, line, stock = self.create_invoice(paid=paid, total="500.00")
                response = self.post_cancel(invoice, self.cancel_payload())
                self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

                invoice.refresh_from_db()
                stock.refresh_from_db()
                record = InvoiceCancellation.objects.get(invoice=invoice)
                self.assertEqual(invoice.status, PosInvoice.STATUS_CANCELLED)
                self.assertEqual(invoice.paid, paid)
                self.assertEqual(
                    Decimal(response.data["cancellation_record"]["outstanding_at_cancellation"]),
                    Decimal("500.00") - paid,
                )
                self.assertEqual(record.payment_snapshot[0]["amount"] if paid else None,
                                 str(paid) if paid else None)
                self.assertIsNone(record.refund_batch_id)
                self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 0)
                pending = response.data["cancellation_record"]["refund_pending"]
                self.assertEqual(pending["refund_pending_amount"], str(paid))
                self.assertEqual(
                    pending["refund_pending_label"],
                    "Refund pending" if paid else "No refund due",
                )
                self.assertEqual(response.data["balance"], "0.00")
                self.assertEqual(stock.quantity_on_hand, 6)
                self.assertEqual(CustomerReturn.objects.filter(invoice=invoice).count(), 1)

    def test_cancellation_without_refund_then_later_partial_split_refund(self):
        invoice, line, stock = self.create_invoice(
            total="1000.00",
            paid="1000.00",
            tenders=[
                {"method": PosPayment.METHOD_CASH, "amount": Decimal("400.00")},
                {
                    "method": PosPayment.METHOD_GPAY,
                    "amount": Decimal("600.00"),
                    "reference": "ORIG-GPAY-CANCEL",
                },
            ],
        )
        cancellation_response = self.post_cancel(invoice, self.cancel_payload())
        self.assertEqual(
            cancellation_response.status_code, status.HTTP_201_CREATED,
            cancellation_response.data,
        )
        self.assertIsNone(cancellation_response.data["cancellation_record"]["refund"])
        self.assertEqual(
            cancellation_response.data["cancellation_record"]["refund_pending"][
                "refund_pending_amount"
            ],
            "1000.00",
        )
        self.assertEqual(stock.quantity_on_hand + 1, 6)
        self.assertEqual(CustomerReturn.objects.filter(invoice=invoice).count(), 1)

        retry_key = str(uuid.uuid4())
        payload = {
            "tenders": [
                {"method": "cash", "amount": "150.00"},
                {"method": "gpay", "amount": "250.00", "reference": "REF-GPAY-PARTIAL"},
            ],
            "reason": REFUND_REASON_INVOICE_CANCELLATION,
            "reference": "REF-CANCEL-01",
            "note": "Money returned after cancellation",
            "retry_uuid": retry_key,
        }
        path = f"/api/pos/invoices/{invoice.pk}/refunds/"
        first = self.client.post(path, payload, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)
        self.assertEqual(first.data["refunded_amount"], "400.00")
        self.assertEqual(first.data["refund_pending_amount"], "600.00")
        self.assertEqual(first.data["refund_pending_label"], "Refund pending")
        refund_batch = PosRefundBatch.objects.get(invoice=invoice)
        self.assertEqual(refund_batch.cancellation_id, cancellation_response.data[
            "cancellation_record"
        ]["id"])
        self.assertEqual(refund_batch.method, REFUND_METHOD_SPLIT)
        self.assertEqual(refund_batch.actor.email, "cancel.manager.a@optico.local")
        self.assertEqual(
            sorted(refund_batch.refunds.values_list("method", flat=True)),
            ["cash", "gpay"],
        )

        replay = self.client.post(path, dict(payload), format="json")
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 1)

        conflict = self.client.post(
            path,
            {
                **payload,
                "tenders": [
                    {"method": "cash", "amount": "151.00"},
                    {
                        "method": "gpay",
                        "amount": "250.00",
                        "reference": "REF-GPAY-PARTIAL",
                    },
                ],
                "retry_uuid": retry_key,
            },
            format="json",
        )
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)
        self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 1)

        over_refund = self.client.post(
            path,
            {
                **payload,
                "tenders": [
                    {"method": "gpay", "amount": "350.01", "reference": "REF-GPAY-OVER"}
                ],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(
            over_refund.status_code, status.HTTP_400_BAD_REQUEST, over_refund.data
        )
        self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 1)

        final = self.client.post(
            path,
            {
                **payload,
                "tenders": [
                    {"method": "cash", "amount": "250.00"},
                    {"method": "gpay", "amount": "350.00", "reference": "REF-GPAY-FINAL"},
                ],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(final.status_code, status.HTTP_201_CREATED, final.data)
        self.assertEqual(final.data["refunded_amount"], "1000.00")
        self.assertEqual(final.data["refund_pending_amount"], "0.00")
        self.assertEqual(final.data["refund_pending_label"], "Refund complete")

        invoice.refresh_from_db()
        stock.refresh_from_db()
        self.assertEqual(invoice.paid, Decimal("1000.00"))
        self.assertEqual(invoice.payments.count(), 2)
        self.assertEqual(stock.quantity_on_hand, 6)
        self.assertEqual(CustomerReturn.objects.filter(invoice=invoice).count(), 1)

    def test_cancellation_replay_conflict_and_post_cancellation_guards(self):
        invoice, line, stock = self.create_invoice(paid="500.00")
        key = str(uuid.uuid4())
        payload = self.cancel_payload(retry_uuid=key)
        first = self.post_cancel(invoice, payload)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.data)

        replay = self.post_cancel(invoice, dict(payload))
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(InvoiceCancellation.objects.filter(invoice=invoice).count(), 1)
        self.assertEqual(PosRefundBatch.objects.filter(invoice=invoice).count(), 0)
        self.assertEqual(
            replay.data["cancellation_record"]["refund_pending"][
                "refund_pending_amount"
            ],
            "500.00",
        )
        self.assertEqual(stock.quantity_on_hand + 1, 6)

        conflict = self.post_cancel(
            invoice, self.cancel_payload(retry_uuid=str(uuid.uuid4()))
        )
        self.assertEqual(conflict.status_code, status.HTTP_409_CONFLICT, conflict.data)

        blocked_return = self.client.post(
            f"/api/pos/invoices/{invoice.pk}/returns/",
            {
                "line": line.pk,
                "quantity": 1,
                "reason": "changed_mind",
                "condition": "resellable",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(
            blocked_return.status_code, status.HTTP_400_BAD_REQUEST, blocked_return.data
        )

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_cancelled_invoice_cannot_collect_a_balance(self):
        invoice, line, stock = self.create_invoice(paid="250.00", total="500.00")
        response = self.post_cancel(invoice, self.cancel_payload())
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

        payment = self.client.post(
            f"/api/pos/invoices/{invoice.pk}/payments/",
            {
                "payments": [{"method": "cash", "amount": "250.00"}],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(
            payment.status_code, status.HTTP_400_BAD_REQUEST, payment.data
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.paid, Decimal("250.00"))

    def test_cancellation_does_not_double_restock_an_existing_return(self):
        invoice, line, stock = self.create_invoice(quantity=2, on_hand=3, paid="1000.00")
        returned = self.client.post(
            f"/api/pos/invoices/{invoice.pk}/returns/",
            {
                "line": line.pk,
                "quantity": 1,
                "reason": "changed_mind",
                "condition": "resellable",
                "reference": "CNL-RETURN",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(returned.status_code, status.HTTP_201_CREATED, returned.data)
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 4)

        response = self.post_cancel(invoice, self.cancel_payload())
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 5)

        summary = response.data["cancellation_record"]["stock_reversal_summary"]
        self.assertEqual(summary[0]["quantity_restocked"], 1)
        self.assertEqual(summary[0]["already_returned_quantity"], 1)
        cancellation = InvoiceCancellation.objects.get(invoice=invoice)
        self.assertEqual(cancellation.stock_reversals.count(), 1)
        self.assertEqual(
            CustomerReturn.objects.filter(invoice=invoice, cancellation=cancellation).count(),
            1,
        )

    def test_undelivered_external_line_is_skipped_during_restock(self):
        invoice, line, stock = self.create_invoice(paid="500.00")
        order = Order.objects.create(
            branch=self.branch_a,
            invoice=invoice,
            customer=self.customer,
            sales_executive=self.manager_a,
            created_by=self.manager_a,
            status=ORDER_AWAITING_SOURCING,
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"cancel-order-{uuid.uuid4().hex[:41]}",
        )
        OrderLine.objects.create(
            order=order,
            invoice_line=line,
            line_number=1,
            product=line.product,
            quantity=line.quantity,
            fulfillment=FULFILLMENT_EXTERNAL,
            sourced_stock_posted=False,
        )

        response = self.post_cancel(invoice, self.cancel_payload())
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        summary = response.data["cancellation_record"]["stock_reversal_summary"]
        self.assertEqual(summary[0]["status"], "skipped")
        self.assertEqual(summary[0]["quantity_restocked"], 0)
        self.assertEqual(CustomerReturn.objects.filter(invoice=invoice).count(), 0)
        stock.refresh_from_db()
        self.assertEqual(stock.quantity_on_hand, 5)

    def test_roles_and_original_invoice_branch_are_enforced(self):
        invoice, line, stock = self.create_invoice(paid="500.00")

        self.client.force_authenticate(user=self.staff_a)
        denied_staff = self.post_cancel(invoice, self.cancel_payload())
        self.assertEqual(
            denied_staff.status_code, status.HTTP_403_FORBIDDEN, denied_staff.data
        )

        self.client.force_authenticate(user=self.manager_b)
        denied_branch = self.post_cancel(invoice, self.cancel_payload())
        self.assertEqual(
            denied_branch.status_code, status.HTTP_403_FORBIDDEN, denied_branch.data
        )

        self.client.force_authenticate(user=self.admin)
        wrong_branch = self.post_cancel(invoice, self.cancel_payload(branch="CNLB"))
        self.assertEqual(
            wrong_branch.status_code, status.HTTP_400_BAD_REQUEST, wrong_branch.data
        )
        allowed = self.post_cancel(invoice, self.cancel_payload(branch="CNLA"))
        self.assertEqual(allowed.status_code, status.HTTP_201_CREATED, allowed.data)


class ReversalConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.branch = Branch.objects.create(code="RVC", name="Reversal Concurrency")
        self.manager = User.objects.create_user(
            "reversal.concurrent@optico.local",
            "Concurrency@12345",
            full_name="Reversal Concurrency Manager",
            role=ROLE_MANAGER,
            branch=self.branch,
        )
        self.customer = Customer.objects.create(
            name="Reversal Concurrency Customer",
            phone="9000000303",
            originating_branch=self.branch,
            created_by=self.manager,
            updated_by=self.manager,
        )
        self.product = Product.objects.create(
            sku="RVC-SKU-01",
            name="Reversal Concurrency Item",
            sell_price=Decimal("1000.00"),
            gst_rate=Decimal("0.00"),
        )
        self.invoice = PosInvoice.objects.create(
            invoice_number=f"RVC-{uuid.uuid4().hex[:10]}",
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"rvc-invoice-{uuid.uuid4().hex[:44]}",
            branch=self.branch,
            customer=self.customer,
            sales_executive=self.manager,
            operator=self.manager,
            status=PosInvoice.STATUS_PAID,
            taxable_subtotal=Decimal("1000.00"),
            gst_amount=Decimal("0.00"),
            round_off=Decimal("0.00"),
            total=Decimal("1000.00"),
            paid=Decimal("1000.00"),
            rules_snapshot={},
        )
        PosInvoiceLine.objects.create(
            invoice=self.invoice,
            product=self.product,
            line_number=1,
            product_name=self.product.name,
            sku=self.product.sku,
            quantity=1,
            unit_price=Decimal("1000.00"),
            gst_rate=Decimal("0.00"),
            taxable_value=Decimal("1000.00"),
            gst_amount=Decimal("0.00"),
            line_total=Decimal("1000.00"),
            price_source="product",
        )
        BranchStock.objects.create(
            branch=self.branch, product=self.product, quantity_on_hand=5
        )
        batch = PosPaymentBatch.objects.create(
            invoice=self.invoice,
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"rvc-payment-{uuid.uuid4().hex[:42]}",
            kind=PosPaymentBatch.KIND_SALE,
        )
        PosPayment.objects.create(
            batch=batch,
            invoice=self.invoice,
            branch=self.branch,
            method=PosPayment.METHOD_CASH,
            amount=Decimal("1000.00"),
            collected_by=self.manager,
        )

    def _run_concurrent(self, path, payloads):
        barrier = threading.Barrier(len(payloads))
        results = [None] * len(payloads)
        errors = []

        def worker(index):
            connection.close()
            try:
                barrier.wait(timeout=20)
                for attempt in range(30):
                    try:
                        client = APIClient()
                        client.force_authenticate(user=self.manager)
                        response = client.post(
                            path, payloads[index], format="json"
                        )
                        results[index] = response.status_code
                        return
                    except OperationalError as exc:
                        if "locked" not in str(exc).lower():
                            raise
                        connection.close()
                        time.sleep(0.05)
                raise AssertionError("SQLite write lock did not clear")
            except Exception as exc:  # pragma: no cover - surfaced by assertions
                errors.append(exc)
            finally:
                connection.close()

        threads = [
            threading.Thread(target=worker, args=(index,))
            for index in range(len(payloads))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        return results

    def test_concurrent_refunds_cannot_exceed_remaining_refundable_amount(self):
        path = f"/api/pos/invoices/{self.invoice.pk}/refunds/"
        payloads = [
            {
                "tenders": [{"method": "cash", "amount": "600.00"}],
                "retry_uuid": str(uuid.uuid4()),
            },
            {
                "tenders": [{"method": "cash", "amount": "600.00"}],
                "retry_uuid": str(uuid.uuid4()),
            },
        ]
        results = self._run_concurrent(path, payloads)
        self.assertTrue(
            all(
                code
                in {
                    status.HTTP_200_OK,
                    status.HTTP_201_CREATED,
                    status.HTTP_400_BAD_REQUEST,
                }
                for code in results
            ),
            results,
        )
        # SQLite serializes writers and can turn the winning response into a
        # retry; the invariant is that only one 600.00 refund is ever posted.
        self.assertEqual(PosRefundBatch.objects.filter(invoice=self.invoice).count(), 1)
        self.assertEqual(PosRefund.objects.filter(invoice=self.invoice).count(), 1)
        self.assertEqual(
            PosRefund.objects.filter(invoice=self.invoice).aggregate(total=Sum("amount"))["total"],
            Decimal("600.00"),
        )

    def test_concurrent_cancellations_post_one_cancellation_and_one_restock(self):
        path = f"/api/pos/invoices/{self.invoice.pk}/cancel/"
        payloads = [
            {
                "reason": CANCELLATION_REASON_CUSTOMER_REQUEST,
                "retry_uuid": str(uuid.uuid4()),
            },
            {
                "reason": CANCELLATION_REASON_CUSTOMER_REQUEST,
                "retry_uuid": str(uuid.uuid4()),
            },
        ]
        results = self._run_concurrent(path, payloads)
        self.assertTrue(
            all(
                code
                in {
                    status.HTTP_200_OK,
                    status.HTTP_201_CREATED,
                    status.HTTP_409_CONFLICT,
                }
                for code in results
            ),
            results,
        )
        self.assertEqual(InvoiceCancellation.objects.filter(invoice=self.invoice).count(), 1)
        self.assertEqual(PosRefundBatch.objects.filter(invoice=self.invoice).count(), 0)
        self.assertEqual(CustomerReturn.objects.filter(invoice=self.invoice).count(), 1)
        stock = BranchStock.objects.get(branch=self.branch, product=self.product)
        self.assertEqual(stock.quantity_on_hand, 6)


class SupplierReturnConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.branch = Branch.objects.create(
            code="SRC", name="Supplier Return Concurrency"
        )
        self.manager = User.objects.create_user(
            "supplier-return.concurrent@optico.local",
            "Concurrency@12345",
            full_name="Supplier Return Concurrency Manager",
            role=ROLE_MANAGER,
            branch=self.branch,
        )
        self.supplier = Supplier.objects.create(
            code="SRC-SUP-1", name="Supplier Return Concurrency Vendor"
        )
        self.product = Product.objects.create(
            sku="SRC-SKU-1", name="Supplier Return Concurrency Item"
        )
        self.stock = BranchStock.objects.create(
            branch=self.branch, product=self.product, quantity_on_hand=0
        )
        client = APIClient()
        client.force_authenticate(user=self.manager)
        bill = client.post(
            "/api/vendor-bills/",
            {
                "branch": "SRC",
                "supplier": self.supplier.pk,
                "supplier_invoice_ref": "SRC-INV-1",
                "bill_date": "2026-11-29",
                "lines": [
                    {
                        "product": self.product.pk,
                        "quantity": 5,
                        "unit_cost": "100.00",
                    }
                ],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED, bill.data)
        self.bill_id = bill.data["id"]
        receipt = client.post(
            f"/api/vendor-bills/{self.bill_id}/receive/",
            {"retry_uuid": str(uuid.uuid4())},
            format="json",
        )
        self.assertEqual(receipt.status_code, status.HTTP_201_CREATED, receipt.data)
        detail = client.get(f"/api/vendor-bills/{self.bill_id}/")
        self.line_id = detail.data["lines"][0]["id"]

    def _run_concurrent(self, path, payloads):
        barrier = threading.Barrier(len(payloads))
        results = [None] * len(payloads)
        errors = []

        def worker(index):
            connection.close()
            try:
                barrier.wait(timeout=20)
                for attempt in range(30):
                    try:
                        client = APIClient()
                        client.force_authenticate(user=self.manager)
                        response = client.post(
                            path, payloads[index], format="json"
                        )
                        results[index] = response.status_code
                        return
                    except OperationalError as exc:
                        if "locked" not in str(exc).lower():
                            raise
                        connection.close()
                        time.sleep(0.05)
                raise AssertionError("SQLite write lock did not clear")
            except Exception as exc:  # pragma: no cover - surfaced by assertions
                errors.append(exc)
            finally:
                connection.close()

        threads = [
            threading.Thread(target=worker, args=(index,))
            for index in range(len(payloads))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        return results

    def test_concurrent_returns_cannot_overdraw_stock_or_received_quantity(self):
        path = f"/api/vendor-bills/{self.bill_id}/supplier-returns/"
        payloads = [
            {
                "reason": SUPPLIER_RETURN_REASON_DEFECTIVE,
                "reference": f"RTV-CONCURRENT-{index}",
                "lines": [{"bill_line": self.line_id, "quantity": 3}],
                "retry_uuid": str(uuid.uuid4()),
            }
            for index in range(2)
        ]
        results = self._run_concurrent(path, payloads)
        self.assertEqual(
            sum(code in {status.HTTP_200_OK, status.HTTP_201_CREATED} for code in results),
            1,
            results,
        )
        self.assertEqual(
            sum(code == status.HTTP_400_BAD_REQUEST for code in results), 1, results
        )
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 2)
        self.assertEqual(SupplierReturnBatch.objects.count(), 1)
        self.assertEqual(SupplierReturnLine.objects.count(), 1)
        self.assertEqual(
            SupplierReturnLine.objects.aggregate(total=Sum("quantity"))["total"], 3
        )
        self.assertEqual(
            StockMovement.objects.filter(entry_type=ENTRY_SUPPLIER_RETURN).count(), 1
        )

    def test_concurrent_credit_and_payment_cannot_create_negative_payable(self):
        client = APIClient()
        client.force_authenticate(user=self.manager)
        returned = client.post(
            f"/api/vendor-bills/{self.bill_id}/supplier-returns/",
            {
                "reason": SUPPLIER_RETURN_REASON_DEFECTIVE,
                "reference": "RTV-BEFORE-CREDIT",
                "lines": [{"bill_line": self.line_id, "quantity": 3}],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(returned.status_code, status.HTTP_201_CREATED, returned.data)
        return_id = returned.data["supplier_return"]["id"]
        initial_payment = client.post(
            f"/api/vendor-bills/{self.bill_id}/payments/",
            {
                "amount": "100.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-BEFORE-CREDIT",
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(
            initial_payment.status_code, status.HTTP_201_CREATED, initial_payment.data
        )

        results = []
        paths = [
            f"/api/vendor-bills/{self.bill_id}/payments/",
            f"/api/vendor-bills/{self.bill_id}/supplier-returns/{return_id}/credit/",
        ]
        payloads = [
            {
                "amount": "300.00",
                "method": VENDOR_PAYMENT_CASH,
                "reference": "CASH-CONCURRENT",
                "retry_uuid": str(uuid.uuid4()),
            },
            {
                "reference": "CREDIT-CONCURRENT",
                "retry_uuid": str(uuid.uuid4()),
            },
        ]
        barrier = threading.Barrier(2)
        errors = []

        def worker(index):
            connection.close()
            try:
                barrier.wait(timeout=20)
                for attempt in range(30):
                    try:
                        concurrent_client = APIClient()
                        concurrent_client.force_authenticate(user=self.manager)
                        response = concurrent_client.post(
                            paths[index], payloads[index], format="json"
                        )
                        results.append((index, response.status_code))
                        return
                    except OperationalError as exc:
                        if "locked" not in str(exc).lower():
                            raise
                        connection.close()
                        time.sleep(0.05)
                raise AssertionError("SQLite write lock did not clear")
            except Exception as exc:  # pragma: no cover - surfaced by assertions
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertTrue(
            all(
                code
                in {
                    status.HTTP_200_OK,
                    status.HTTP_201_CREATED,
                    status.HTTP_400_BAD_REQUEST,
                }
                for _, code in results
            ),
            results,
        )

        bill = VendorBill.objects.get(pk=self.bill_id)
        paid = VendorBillPayment.objects.filter(bill=bill).aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0.00")
        self.assertLessEqual(paid, bill.total_amount)
        self.assertGreaterEqual(bill.outstanding_amount, Decimal("0.00"))
        self.assertEqual(SupplierReturnCredit.objects.filter(return_batch_id=return_id).count(), 1)

    def test_concurrent_credit_conflicts_post_one_credit_and_payment(self):
        client = APIClient()
        client.force_authenticate(user=self.manager)
        returned = client.post(
            f"/api/vendor-bills/{self.bill_id}/supplier-returns/",
            {
                "reason": SUPPLIER_RETURN_REASON_DEFECTIVE,
                "reference": "RTV-CREDIT-CONFLICT",
                "lines": [{"bill_line": self.line_id, "quantity": 3}],
                "retry_uuid": str(uuid.uuid4()),
            },
            format="json",
        )
        self.assertEqual(returned.status_code, status.HTTP_201_CREATED, returned.data)
        return_id = returned.data["supplier_return"]["id"]
        path = f"/api/vendor-bills/{self.bill_id}/supplier-returns/{return_id}/credit/"
        payloads = [
            {
                "reference": f"CREDIT-CONCURRENT-{index}",
                "retry_uuid": str(uuid.uuid4()),
            }
            for index in range(2)
        ]
        results = self._run_concurrent(path, payloads)
        self.assertEqual(
            sum(code in {status.HTTP_200_OK, status.HTTP_201_CREATED} for code in results),
            1,
            results,
        )
        self.assertEqual(
            sum(code == status.HTTP_409_CONFLICT for code in results), 1, results
        )
        self.assertEqual(SupplierReturnCredit.objects.count(), 1)
        self.assertEqual(VendorBillPayment.objects.count(), 1)
        self.assertEqual(
            VendorBillPayment.objects.get().amount, Decimal("300.00")
        )


class PromotionCheckoutApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.branch_a = Branch.objects.create(code="PROM-A", name="Promotions A")
        cls.branch_b = Branch.objects.create(code="PROM-B", name="Promotions B")
        cls.manager_a = User.objects.create_user(
            "prom.manager.a@optico.local",
            "Promotions@12345",
            full_name="Promotions Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.staff_a = User.objects.create_user(
            "prom.staff.a@optico.local",
            "Promotions@12345",
            full_name="Promotions Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.executive = User.objects.create_user(
            "prom.executive@optico.local",
            "Promotions@12345",
            full_name="Promotions Executive",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "prom.admin@optico.local",
            "Promotions@12345",
            full_name="Promotions Head Office",
            role=ROLE_SUPER_ADMIN,
        )
        cls.customer = Customer.objects.create(
            name="Promotions Customer",
            phone="9000000301",
            originating_branch=cls.branch_a,
            created_by=cls.staff_a,
            updated_by=cls.staff_a,
        )
        cls.product = Product.objects.create(
            sku="PROM-SKU-01",
            barcode="PROM-BAR-01",
            name="Promotions Frame",
            category="Frames",
            sell_price=Decimal("1250.00"),
            gst_rate=Decimal("12.00"),
        )
        BranchStock.objects.create(
            branch=cls.branch_a,
            product=cls.product,
            variant=None,
            quantity_on_hand=20,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.staff_a)

    def make_promotion(
        self,
        name,
        *,
        branch=None,
        percent=Decimal("10.00"),
        start=None,
        end=None,
        active=True,
    ):
        promotion = Promotion.objects.create(
            name=name,
            branch=branch,
            start_date=start or (self.today - timedelta(days=1)),
            end_date=end or (self.today + timedelta(days=1)),
            discount_percent=percent,
            is_active=active,
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"qa-promo-{uuid.uuid4()}",
            created_by=self.manager_a,
            updated_by=self.manager_a,
        )
        PromotionItem.objects.create(promotion=promotion, product=self.product)
        return promotion

    def sale_payload(self, promotion=None, **overrides):
        payload = {
            "customer": self.customer.pk,
            "sales_executive": self.executive.pk,
            "lines": [
                {
                    "product": self.product.pk,
                    "quantity": 2,
                    **({"promotion": promotion.pk} if promotion else {}),
                }
            ],
            "payments": [{"method": "cash", "amount": "2520.00"}],
            "retry_uuid": str(uuid.uuid4()),
        }
        payload.update(overrides)
        return payload

    def test_eligible_offers_are_branch_and_date_scoped(self):
        chain = self.make_promotion("Chain wide")
        branch_b = self.make_promotion("Branch B only", branch=self.branch_b)
        expired = self.make_promotion(
            "Expired A",
            branch=self.branch_a,
            start=self.today - timedelta(days=10),
            end=self.today - timedelta(days=1),
        )
        inactive = self.make_promotion(
            "Inactive A", branch=self.branch_a, active=False
        )

        response = self.client.get("/api/pos/promotions/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        ids = {row["id"] for row in response.data}
        self.assertEqual(ids, {chain.pk})
        self.assertNotIn(branch_b.pk, ids)
        self.assertNotIn(expired.pk, ids)
        self.assertNotIn(inactive.pk, ids)

        own = self.make_promotion("Branch A offer", branch=self.branch_a)
        response = self.client.get("/api/pos/promotions/")
        self.assertEqual(
            {row["id"] for row in response.data}, {chain.pk, own.pk}
        )
        future = self.client.get(
            "/api/pos/promotions/",
            {"as_of": (self.today + timedelta(days=5)).isoformat()},
        )
        self.assertEqual(future.status_code, status.HTTP_200_OK, future.data)
        self.assertEqual(future.data, [])

    def test_promotion_write_permissions_and_scope(self):
        payload = {
            "name": "Manager scope test",
            "start_date": self.today.isoformat(),
            "end_date": (self.today + timedelta(days=2)).isoformat(),
            "discount_percent": "5.00",
            "items": [{"product": self.product.pk}],
            "retry_uuid": str(uuid.uuid4()),
        }

        self.client.force_authenticate(user=self.staff_a)
        denied = self.client.post("/api/promotions/", payload, format="json")
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.manager_a)
        chain_denied = self.client.post(
            "/api/promotions/", dict(payload, branch="all"), format="json"
        )
        self.assertEqual(chain_denied.status_code, status.HTTP_403_FORBIDDEN)

        own = dict(payload, branch="PROM-A", retry_uuid=str(uuid.uuid4()))
        created = self.client.post("/api/promotions/", own, format="json")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(created.data["branch_code"], "PROM-A")

        replay = self.client.post("/api/promotions/", own, format="json")
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertEqual(replay.data["id"], created.data["id"])

        self.client.force_authenticate(user=self.admin)
        admin_payload = dict(payload, retry_uuid=str(uuid.uuid4()))
        chain = self.client.post("/api/promotions/", admin_payload, format="json")
        self.assertEqual(chain.status_code, status.HTTP_201_CREATED, chain.data)
        self.assertEqual(chain.data["branch_code"], "ALL")

    def test_partial_promotion_update_preserves_scope_items_and_dates(self):
        promotion = self.make_promotion(
            "Partial update offer", branch=self.branch_a, percent=Decimal("8.00")
        )
        original_fingerprint = promotion.request_fingerprint
        self.client.force_authenticate(user=self.admin)

        response = self.client.patch(
            f"/api/promotions/{promotion.pk}/", {"is_active": False}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        promotion.refresh_from_db()
        self.assertFalse(promotion.is_active)
        self.assertEqual(promotion.branch_id, self.branch_a.pk)
        self.assertEqual(promotion.discount_percent, Decimal("8.00"))
        self.assertEqual(promotion.items.count(), 1)
        self.assertNotEqual(promotion.request_fingerprint, original_fingerprint)

        response = self.client.patch(
            f"/api/promotions/{promotion.pk}/",
            {"discount_percent": "12.00"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        promotion.refresh_from_db()
        self.assertEqual(promotion.discount_percent, Decimal("12.00"))
        self.assertEqual(promotion.start_date, self.today - timedelta(days=1))
        self.assertEqual(promotion.end_date, self.today + timedelta(days=1))
        self.assertEqual(promotion.items.count(), 1)

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_discount_is_applied_before_gst_and_frozen_on_invoice(self):
        promotion = self.make_promotion("Festive 10 percent", branch=self.branch_a)

        quote = self.client.post(
            "/api/pos/quote/",
            {
                "customer": self.customer.pk,
                "lines": [
                    {
                        "product": self.product.pk,
                        "quantity": 2,
                        "promotion": promotion.pk,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(quote.status_code, status.HTTP_200_OK, quote.data)
        self.assertEqual(quote.data["subtotal"], "2500.00")
        self.assertEqual(quote.data["discount"], "250.00")
        self.assertEqual(quote.data["taxable_subtotal"], "2250.00")
        self.assertEqual(quote.data["gst_amount"], "270.00")
        self.assertEqual(quote.data["final_payable"], "2520.00")
        self.assertEqual(quote.data["lines"][0]["discount_amount"], "250.00")

        response = self.client.post(
            "/api/pos/finalize/", self.sale_payload(promotion), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["discount"], "250.00")
        self.assertEqual(response.data["taxable_subtotal"], "2250.00")
        self.assertEqual(response.data["gst_amount"], "270.00")
        self.assertEqual(response.data["total"], "2520.00")
        line = response.data["lines"][0]
        self.assertEqual(line["promotion"], promotion.pk)
        self.assertEqual(line["promotion_name"], "Festive 10 percent")
        self.assertEqual(line["discount_percent"], "10.00")
        self.assertEqual(line["discount_amount"], "250.00")

        promotion.name = "Edited after sale"
        promotion.discount_percent = Decimal("50.00")
        promotion.start_date = self.today - timedelta(days=10)
        promotion.end_date = self.today - timedelta(days=1)
        promotion.save()

        invoice = self.client.get(f"/api/pos/invoices/{response.data['id']}/")
        self.assertEqual(invoice.status_code, status.HTTP_200_OK, invoice.data)
        self.assertEqual(invoice.data["discount"], "250.00")
        self.assertEqual(invoice.data["total"], "2520.00")
        self.assertEqual(
            invoice.data["lines"][0]["promotion_name"], "Festive 10 percent"
        )
        self.assertEqual(invoice.data["lines"][0]["discount_amount"], "250.00")

    @override_settings(OPTICO_POS_RULES=POS_PAYMENT_QA_RULES)
    def test_expired_and_wrong_branch_promotions_are_rejected_at_checkout(self):
        expired = self.make_promotion(
            "Expired offer",
            branch=self.branch_a,
            start=self.today - timedelta(days=10),
            end=self.today - timedelta(days=1),
        )
        wrong_branch = self.make_promotion("Other branch offer", branch=self.branch_b)

        for promotion in (expired, wrong_branch):
            quote = self.client.post(
                "/api/pos/quote/",
                {
                    "customer": self.customer.pk,
                    "lines": [
                        {
                            "product": self.product.pk,
                            "quantity": 1,
                            "promotion": promotion.pk,
                        }
                    ],
                },
                format="json",
            )
            self.assertEqual(quote.status_code, status.HTTP_200_OK, quote.data)
            self.assertEqual(quote.data["status"], "blocked")
            self.assertTrue(quote.data["lines"][0]["promotion_issue"])

            finalize = self.client.post(
                "/api/pos/finalize/",
                self.sale_payload(
                    promotion,
                    lines=[
                        {
                            "product": self.product.pk,
                            "quantity": 1,
                            "promotion": promotion.pk,
                        }
                    ],
                    payments=[{"method": "cash", "amount": "1400.00"}],
                ),
                format="json",
            )
            self.assertEqual(finalize.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(PosInvoice.objects.count(), 0)


class DailyExpenseApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.day1 = cls.today - timedelta(days=1)
        cls.old_day = cls.today - timedelta(days=10)
        cls.branch_a = Branch.objects.create(code="EXP-A", name="Expenses A")
        cls.branch_b = Branch.objects.create(code="EXP-B", name="Expenses B")
        cls.manager_a = User.objects.create_user(
            "expense.manager.a@optico.local",
            "Expenses@12345",
            full_name="Expense Manager A",
            role=ROLE_MANAGER,
            branch=cls.branch_a,
        )
        cls.manager_b = User.objects.create_user(
            "expense.manager.b@optico.local",
            "Expenses@12345",
            full_name="Expense Manager B",
            role=ROLE_MANAGER,
            branch=cls.branch_b,
        )
        cls.staff_a = User.objects.create_user(
            "expense.staff.a@optico.local",
            "Expenses@12345",
            full_name="Expense Staff A",
            role=ROLE_STAFF,
            branch=cls.branch_a,
        )
        cls.admin = User.objects.create_superuser(
            "expense.admin@optico.local",
            "Expenses@12345",
            full_name="Expense Head Office",
            role=ROLE_SUPER_ADMIN,
        )

    def setUp(self):
        self.client.force_authenticate(user=self.manager_a)

    def payload(self, **overrides):
        data = {
            "expense_date": self.today.isoformat(),
            "category": EXPENSE_CATEGORY_MARKETING,
            "amount": "1250.00",
            "payment_method": EXPENSE_PAYMENT_UPI,
            "reference": "UPI-EXPENSE-1",
            "note": "Local SMS campaign",
            "retry_uuid": str(uuid.uuid4()),
        }
        data.update(overrides)
        return data

    def create_expense(self, branch, day, amount, category, **overrides):
        return DailyExpense.objects.create(
            branch=branch,
            expense_date=day,
            category=category,
            amount=Decimal(amount),
            payment_method=EXPENSE_PAYMENT_BANK_TRANSFER,
            reference=f"QA-{uuid.uuid4()}",
            note="Synthetic expense",
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"qa-expense-{uuid.uuid4()}",
            recorded_by=self.manager_a,
            **overrides,
        )

    def test_manager_records_expense_with_audit_and_idempotent_replay(self):
        payload = self.payload()
        response = self.client.post("/api/expenses/", payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["branch_code"], "EXP-A")
        self.assertEqual(response.data["recorded_by"], self.manager_a.pk)
        self.assertEqual(response.data["amount"], "1250.00")
        self.assertEqual(response.data["category_label"], "Marketing & SMS")

        replay = self.client.post("/api/expenses/", payload, format="json")
        self.assertEqual(replay.status_code, status.HTTP_200_OK, replay.data)
        self.assertEqual(replay.data["id"], response.data["id"])
        self.assertEqual(DailyExpense.objects.count(), 1)

    def test_expense_writes_enforce_branch_permissions(self):
        self.client.force_authenticate(user=self.staff_a)
        staff = self.client.post("/api/expenses/", self.payload(), format="json")
        self.assertEqual(staff.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.manager_a)
        override = self.client.post(
            "/api/expenses/", self.payload(branch="EXP-B"), format="json"
        )
        self.assertEqual(override.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        missing_branch = self.client.post(
            "/api/expenses/", self.payload(), format="json"
        )
        self.assertEqual(missing_branch.status_code, status.HTTP_400_BAD_REQUEST)
        explicit = self.client.post(
            "/api/expenses/",
            self.payload(branch="EXP-B", retry_uuid=str(uuid.uuid4())),
            format="json",
        )
        self.assertEqual(explicit.status_code, status.HTTP_201_CREATED, explicit.data)
        self.assertEqual(explicit.data["branch_code"], "EXP-B")

    def test_expense_list_is_branch_and_date_filtered_with_totals(self):
        self.create_expense(
            self.branch_a, self.day1, Decimal("100.00"), EXPENSE_CATEGORY_MARKETING
        )
        self.create_expense(
            self.branch_a, self.today, Decimal("250.00"), EXPENSE_CATEGORY_RENT
        )
        self.create_expense(
            self.branch_a, self.old_day, Decimal("999.00"), EXPENSE_CATEGORY_RENT
        )
        self.create_expense(
            self.branch_b, self.day1, Decimal("500.00"), EXPENSE_CATEGORY_MARKETING
        )

        params = {"preset": "custom", "start": self.day1.isoformat(), "end": self.today.isoformat()}
        response = self.client.get("/api/expenses/", params)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["totals"]["count"], 2)
        self.assertEqual(response.data["totals"]["amount"], "350.00")
        self.assertEqual(response.data["totals"]["basis"], "expense_date")
        self.assertEqual(
            {row["branch_code"] for row in response.data["results"]}, {"EXP-A"}
        )

        filtered = self.client.get("/api/expenses/", dict(params, category=EXPENSE_CATEGORY_MARKETING))
        self.assertEqual(filtered.data["totals"]["amount"], "100.00")
        self.assertEqual(filtered.data["totals"]["count"], 1)

        self.client.force_authenticate(user=self.manager_b)
        other = self.client.get("/api/expenses/", params)
        self.assertEqual(other.data["totals"]["amount"], "500.00")

        self.client.force_authenticate(user=self.manager_a)
        denied = self.client.get("/api/expenses/", dict(params, branch="EXP-B"))
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

    def test_dashboard_expenses_are_separate_from_sales_collections(self):
        self.create_expense(
            self.branch_a, self.today, Decimal("175.00"), EXPENSE_CATEGORY_MARKETING
        )
        response = self.client.get(
            "/api/dashboard/",
            {
                "preset": "custom",
                "start": self.today.isoformat(),
                "end": self.today.isoformat(),
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        expenses = response.data["totals"]["operating_expenses"]
        self.assertEqual(expenses["amount"], "175.00")
        self.assertEqual(expenses["basis"], "expense_date")
        self.assertIn("separately", expenses["note"])
        self.assertEqual(response.data["totals"]["billed_amount"], "0.00")
        self.assertEqual(response.data["totals"]["gross_collected_amount"], "0.00")

