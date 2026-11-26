"""Milestone 1 acceptance checks for JWT login and branch-wise stock visibility."""
from decimal import Decimal

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase

from .models import (
    Branch,
    BranchStock,
    Product,
    User,
    ROLE_MANAGER,
    ROLE_STAFF,
    ROLE_SUPER_ADMIN,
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


class ModelConstraintTests(TestCase):
    def test_one_stock_row_per_branch_and_product(self):
        branch = Branch.objects.create(code="A", name="Branch A")
        product = Product.objects.create(sku="SKU-1", name="Product")
        BranchStock.objects.create(branch=branch, product=product, quantity_on_hand=1)
        with self.assertRaises(Exception):
            BranchStock.objects.create(
                branch=branch, product=product, quantity_on_hand=2
            )
