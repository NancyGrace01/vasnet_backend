"""
Migration for Fix 5 (WebhookEvent model) + Fix 7 (Subscription.channel) +
Fix 4 (Subscription.payment_reference for idempotency).
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0029_subscription_is_cancelled"),
    ]

    operations = [
        # Fix 7 / Fix 9 — channel marker on Subscription
        migrations.AddField(
            model_name="subscription",
            name="channel",
            field=models.CharField(blank=True, default="", max_length=20),
        ),
        # Fix 4 — Paystack idempotency reference
        migrations.AddField(
            model_name="subscription",
            name="payment_reference",
            field=models.CharField(
                blank=True, max_length=100, null=True, unique=True
            ),
        ),
        # Fix 5 — Raw webhook audit table
        migrations.CreateModel(
            name="WebhookEvent",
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
                (
                    "channel",
                    models.CharField(
                        choices=[
                            ("BBC", "BBC (MTN datasync)"),
                            ("SMS", "BBC MO SMS"),
                            ("Evina", "Evina"),
                            ("mFilterIt", "mFilterIt"),
                            ("Scienlab", "Scienlab"),
                            ("Paystack", "Paystack"),
                        ],
                        max_length=20,
                    ),
                ),
                ("payload", models.JSONField()),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "outcome",
                    models.CharField(blank=True, default="received", max_length=50),
                ),
            ],
            options={
                "ordering": ["-received_at"],
                "indexes": [
                    models.Index(
                        fields=["channel", "outcome"],
                        name="core_webhoo_channel_outcome_idx",
                    )
                ],
            },
        ),
    ]
