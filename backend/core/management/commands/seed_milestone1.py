"""Idempotent synthetic data for Milestone 1 demos and manual verification."""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Branch, BranchStock, Product, User, ROLE_STAFF, ROLE_SUPER_ADMIN


DEMO_USERS = [
    {
        "email": "staff.a@optico.local",
        "full_name": "Branch A Staff",
        "password": "StaffA@12345",
        "role": ROLE_STAFF,
        "branch_code": "A",
    },
    {
        "email": "staff.b@optico.local",
        "full_name": "Branch B Staff",
        "password": "StaffB@12345",
        "role": ROLE_STAFF,
        "branch_code": "B",
    },
    {
        "email": "admin@optico.local",
        "full_name": "Super Admin",
        "password": "Admin@12345",
        "role": ROLE_SUPER_ADMIN,
        "branch_code": None,
    },
]


class Command(BaseCommand):
    help = "Seed two demo branches, one shared product and demo staff/admin accounts."

    @transaction.atomic
    def handle(self, *args, **options):
        branch_a, _ = Branch.objects.update_or_create(
            code="A",
            defaults={
                "name": "Branch A",
                "address": "1 Demo Street, Branch A",
                "phone": "9000000001",
                "is_active": True,
            },
        )
        branch_b, _ = Branch.objects.update_or_create(
            code="B",
            defaults={
                "name": "Branch B",
                "address": "2 Demo Street, Branch B",
                "phone": "9000000002",
                "is_active": True,
            },
        )

        product, _ = Product.objects.update_or_create(
            sku="OPT-SAMPLE-001",
            defaults={
                "barcode": "8901234567890",
                "name": "Sample Frame",
                "category": "Frames",
                "brand": "Optico Demo",
                "sell_price": Decimal("4990.00"),
                "gst_rate": Decimal("0.00"),
                "is_active": True,
            },
        )

        for branch, quantity in ((branch_a, 5), (branch_b, 3)):
            BranchStock.objects.update_or_create(
                branch=branch,
                product=product,
                defaults={"quantity_on_hand": quantity, "reorder_level": 2},
            )

        for spec in DEMO_USERS:
            branch = None
            if spec["branch_code"]:
                branch = Branch.objects.get(code=spec["branch_code"])
            user, _ = User.objects.update_or_create(
                email=spec["email"],
                defaults={
                    "full_name": spec["full_name"],
                    "role": spec["role"],
                    "branch": branch,
                    "is_active": True,
                    "is_staff": spec["role"] == ROLE_SUPER_ADMIN,
                    "is_superuser": spec["role"] == ROLE_SUPER_ADMIN,
                },
            )
            user.set_password(spec["password"])
            user.save(update_fields=["password"])

        self.stdout.write(self.style.SUCCESS("Milestone 1 demo data ready."))
        self.stdout.write("  Branch A: staff.a@optico.local / StaffA@12345 (stock 5)")
        self.stdout.write("  Branch B: staff.b@optico.local / StaffB@12345 (stock 3)")
        self.stdout.write("  Head office: admin@optico.local / Admin@12345 (all branches)")
