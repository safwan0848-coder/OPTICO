import uuid

import django.db.models.deletion
from django.db import migrations, models


def backfill_prefixes_and_payment_batches(apps, schema_editor):
    Branch = apps.get_model("core", "Branch")
    PosInvoice = apps.get_model("core", "PosInvoice")
    PosPayment = apps.get_model("core", "PosPayment")
    PosPaymentBatch = apps.get_model("core", "PosPaymentBatch")
    alias = schema_editor.connection.alias

    used_prefixes = set()
    for branch in Branch.objects.using(alias).order_by("id").iterator():
        suggested = next(
            (
                character.upper()
                for character in (branch.name or branch.code or "B").strip()
                if character.isalnum()
            ),
            "B",
        )
        prefix = suggested
        suffix = 2
        while prefix in used_prefixes:
            prefix = f"{suggested}{suffix}"
            suffix += 1
        used_prefixes.add(prefix)
        Branch.objects.using(alias).filter(pk=branch.pk).update(
            invoice_prefix=prefix
        )

    for invoice in PosInvoice.objects.using(alias).order_by("id").iterator():
        payments = list(
            PosPayment.objects.using(alias)
            .filter(invoice_id=invoice.pk, batch__isnull=True)
            .order_by("id")
        )
        if not payments:
            continue
        batch = PosPaymentBatch.objects.using(alias).create(
            invoice_id=invoice.pk,
            retry_uuid=uuid.uuid4(),
            request_fingerprint=f"legacy-payment-{invoice.pk}",
            kind="sale",
        )
        PosPayment.objects.using(alias).filter(
            pk__in=[payment.pk for payment in payments]
        ).update(batch_id=batch.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_pos_payments"),
    ]

    operations = [
        migrations.AddField(
            model_name="branch",
            name="invoice_prefix",
            field=models.CharField(blank=True, default="", max_length=8, null=True),
        ),
        migrations.CreateModel(
            name="PosPaymentBatch",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("retry_uuid", models.UUIDField(unique=True)),
                ("request_fingerprint", models.CharField(max_length=64)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("sale", "Sale settlement"),
                            ("balance", "Balance collection"),
                        ],
                        max_length=16,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "invoice",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="payment_batches",
                        to="core.posinvoice",
                    ),
                ),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
        migrations.AddField(
            model_name="pospayment",
            name="batch",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="payments",
                to="core.pospaymentbatch",
            ),
        ),
        migrations.RunPython(
            backfill_prefixes_and_payment_batches,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="branch",
            name="invoice_prefix",
            field=models.CharField(
                blank=True, default="", max_length=8, unique=True
            ),
        ),
        migrations.AlterField(
            model_name="posinvoice",
            name="status",
            field=models.CharField(
                choices=[
                    ("partially_paid", "Partially Paid"),
                    ("paid", "Paid"),
                ],
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="pospayment",
            name="method",
            field=models.CharField(
                choices=[
                    ("cash", "Cash"),
                    ("card", "Card"),
                    ("upi", "UPI"),
                    ("gpay", "GPay"),
                ],
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="pospayment",
            name="batch",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="payments",
                to="core.pospaymentbatch",
            ),
        ),
    ]
