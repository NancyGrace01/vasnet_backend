"""
Tests for subscription-capture fixes (1-9).
Covers:
  - Renewal while subscription unexpired is recorded (Fix 1)
  - Resubscription after is_cancelled is recorded (Fix 2)
  - Paystack charge.success webhook creates Subscription idempotently (Fix 4)
  - SMS STOP then resubscribe records new charge (Fix 2 + SMS)
  - WebhookEvent row created for every webhook call, including unknown plan
    and non-success results (Fix 5)
"""
import json
import hmac
import hashlib
from datetime import timedelta

from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Game, User, Subscription, Transaction, WebhookEvent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_game(name="NaijaIQ", domain="https://naijaiq.ng"):
    return Game.objects.get_or_create(name=name, defaults={"domain": domain})[0]


def make_user(game, phone="08011111111"):
    username = f"{phone}_{game.name.lower().replace(' ', '')}"
    return User.objects.get_or_create(
        phone=phone, current_game=game,
        defaults={"username": username, "email": f"{phone}@test.ng", "wallet_points": 300},
    )[0]


def bbc_payload(plan_id="23410220000051589", phone="2348011111111",
                seq="SEQ001", op="YR", result_code="0", result="Success",
                validity_days=1, charge_amount="100"):
    return {
        "resultCode": result_code,
        "result": result,
        "callingParty": phone,
        "appliedPlan": plan_id,
        "sequenceNo": seq,
        "operationId": op,
        "chargeAmount": charge_amount,
        "validityDays": validity_days,
        "validityType": "DD",
        "bearerId": "BEARER",
        "renFlag": "R",
    }


def paystack_payload(reference="REF001", amount_kobo=10000,
                     user_id=None, plan="daily", game="naijaiq",
                     email="test@test.ng"):
    return {
        "event": "charge.success",
        "data": {
            "reference": reference,
            "amount": amount_kobo,
            "customer": {"email": email},
            "metadata": {
                "user_id": user_id,
                "plan": plan,
                "game": game,
            },
        },
    }


def paystack_signature(secret_key: str, body: bytes) -> str:
    return hmac.new(secret_key.encode(), body, hashlib.sha512).hexdigest()


# URL prefix
BBC_DATASYNC_URL = "/api/bbc/datasync/"
BBC_MOSMS_URL = "/api/bbc/mosms/"
PAYSTACK_WEBHOOK_URL = "/api/paystack/webhook/"


# ---------------------------------------------------------------------------
# BBC datasync tests
# ---------------------------------------------------------------------------

class BBCDataSyncTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.game = make_game("NaijaIQ", "https://naijaiq.ng")
        self.url = BBC_DATASYNC_URL

    def _post(self, payload):
        return self.client.post(
            self.url,
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_webhook_event_created_for_every_call(self):
        """Fix 5 — WebhookEvent written before any validation."""
        payload = bbc_payload(seq="SEQ_EVT001")
        self._post(payload)
        self.assertTrue(WebhookEvent.objects.filter(channel="BBC").exists())

    def test_non_success_creates_webhook_event(self):
        """Fix 5 — non-success payloads still produce a WebhookEvent."""
        payload = bbc_payload(seq="SEQ_NS001", result_code="99", result="Failed")
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        evt = WebhookEvent.objects.filter(channel="BBC", outcome="non_success").first()
        self.assertIsNotNone(evt)

    def test_unknown_plan_returns_200_and_creates_event(self):
        """Fix 6 — unknown appliedPlan returns HTTP 200 (not 400), audit row stored."""
        payload = bbc_payload(plan_id="UNKNOWN_PLAN", seq="SEQ_UNK001")
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("status"), "ignored")
        evt = WebhookEvent.objects.filter(channel="BBC", outcome="unknown_plan").first()
        self.assertIsNotNone(evt)

    def test_renewal_while_active_subscription_is_recorded(self):
        """Fix 1 — renewal arriving before the current sub expires is always recorded."""
        user = make_user(self.game)
        # Give the user an active, unexpired subscription
        Subscription.objects.create(
            user=user, plan_type="daily", amount=100, is_active=True,
            expires_at=timezone.now() + timedelta(hours=20),
        )
        sub_count_before = Subscription.objects.filter(user=user).count()

        payload = bbc_payload(seq="SEQ_RNW001", op="YR")
        resp = self._post(payload)

        self.assertEqual(resp.status_code, 200)
        # A new Subscription row must have been created
        self.assertGreater(Subscription.objects.filter(user=user).count(), sub_count_before)

    def test_resubscription_after_cancelled_is_recorded(self):
        """Fix 2 — a charge for a user with is_cancelled=True creates new subscription."""
        user = make_user(self.game)
        # Mark the user as cancelled
        Subscription.objects.create(
            user=user, plan_type="daily", amount=100, is_active=False,
            is_cancelled=True, expires_at=timezone.now() - timedelta(hours=1),
        )

        payload = bbc_payload(seq="SEQ_RESUB001", op="SP")
        resp = self._post(payload)

        self.assertEqual(resp.status_code, 200)
        # New subscription must exist and not be cancelled
        new_subs = Subscription.objects.filter(user=user, is_cancelled=False)
        self.assertTrue(new_subs.exists())
        # Old cancelled row must have is_cancelled cleared
        self.assertFalse(
            Subscription.objects.filter(user=user, is_cancelled=True).exists()
        )

    def test_sequence_no_idempotency(self):
        """Duplicate sequenceNo must return duplicate_ignored without creating extra rows."""
        payload = bbc_payload(seq="SEQ_IDEM001", op="YR")
        resp1 = self._post(payload)
        self.assertEqual(resp1.status_code, 200)

        sub_count = Subscription.objects.count()
        txn_count = Transaction.objects.count()

        resp2 = self._post(payload)
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json().get("status"), "duplicate_ignored")
        self.assertEqual(Subscription.objects.count(), sub_count)
        self.assertEqual(Transaction.objects.count(), txn_count)

    def test_transaction_amount_set(self):
        """Fix 9 — Transaction.amount is set on BBC top-up rows."""
        payload = bbc_payload(seq="SEQ_AMT001", charge_amount="100")
        self._post(payload)
        txn = Transaction.objects.filter(
            difficulty__icontains="BBC Airtime Top-up"
        ).first()
        self.assertIsNotNone(txn)
        self.assertEqual(int(txn.amount), 100)


# ---------------------------------------------------------------------------
# BBC MO SMS tests
# ---------------------------------------------------------------------------

class BBCSMSTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.game = make_game("NaijaIQ", "https://naijaiq.ng")
        self.url = BBC_MOSMS_URL

    def _post(self, payload):
        return self.client.post(
            self.url,
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_webhook_event_created_for_sms(self):
        """Fix 5 — WebhookEvent row for every MO SMS."""
        payload = {"senderAddress": "2348011111111", "message": "NJD"}
        self._post(payload)
        self.assertTrue(WebhookEvent.objects.filter(channel="SMS").exists())

    def test_stop_cancels_subscriptions(self):
        """STOP message sets is_cancelled on active subscriptions."""
        user = make_user(self.game)
        sub = Subscription.objects.create(
            user=user, plan_type="daily", amount=100, is_active=True,
            expires_at=timezone.now() + timedelta(hours=20),
        )
        payload = {"senderAddress": "2348011111111", "message": "STOP"}
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        sub.refresh_from_db()
        self.assertTrue(sub.is_cancelled)
        self.assertFalse(sub.is_active)

    def test_sms_stop_then_bbc_charge_records_new_subscription(self):
        """Fix 2 — after SMS STOP, a new BBC charge creates a new sub."""
        user = make_user(self.game)
        sub = Subscription.objects.create(
            user=user, plan_type="daily", amount=100, is_active=True,
            expires_at=timezone.now() + timedelta(hours=20),
        )

        # STOP
        stop_payload = {"senderAddress": "2348011111111", "message": "STOP"}
        self._post(stop_payload)
        sub.refresh_from_db()
        self.assertTrue(sub.is_cancelled)

        # New BBC charge
        client = Client()
        charge_payload = bbc_payload(seq="SEQ_AFTER_STOP01", op="SP")
        resp = client.post(
            BBC_DATASYNC_URL,
            data=json.dumps(charge_payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        # New subscription created and not cancelled
        new_subs = Subscription.objects.filter(user=user, is_cancelled=False, is_active=True)
        self.assertTrue(new_subs.exists())


# ---------------------------------------------------------------------------
# Paystack webhook tests
# ---------------------------------------------------------------------------

@override_settings(PAYSTACK_SECRET_KEY="sk_test_testsecret123")
class PaystackWebhookTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.game = make_game("NaijaIQ", "https://naijaiq.ng")
        self.user = make_user(self.game)
        self.url = PAYSTACK_WEBHOOK_URL
        self.secret = "sk_test_testsecret123"

    def _post(self, payload, sign=True):
        body = json.dumps(payload).encode()
        headers = {}
        if sign:
            sig = hmac.new(self.secret.encode(), body, hashlib.sha512).hexdigest()
            headers["HTTP_X_PAYSTACK_SIGNATURE"] = sig
        return self.client.post(
            self.url, data=body, content_type="application/json", **headers
        )

    def test_webhook_event_created(self):
        """Fix 5 — WebhookEvent row for every Paystack call."""
        payload = paystack_payload(reference="REF_EVT001", user_id=self.user.id)
        self._post(payload)
        self.assertTrue(WebhookEvent.objects.filter(channel="Paystack").exists())

    def test_charge_success_creates_subscription(self):
        """Fix 4 — charge.success creates a Subscription row."""
        payload = paystack_payload(reference="REF_PS001", user_id=self.user.id)
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get("status"), "success")
        self.assertTrue(
            Subscription.objects.filter(user=self.user, channel="Paystack").exists()
        )

    def test_charge_success_idempotent(self):
        """Fix 4 — duplicate reference creates only one Subscription."""
        payload = paystack_payload(reference="REF_PS_IDEM001", user_id=self.user.id)
        resp1 = self._post(payload)
        self.assertEqual(resp1.status_code, 200)

        sub_count = Subscription.objects.filter(user=self.user).count()

        resp2 = self._post(payload)
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json().get("status"), "duplicate_ignored")
        self.assertEqual(Subscription.objects.filter(user=self.user).count(), sub_count)

    def test_charge_success_resubscription_after_cancelled(self):
        """Fix 2 — Paystack charge after cancellation clears is_cancelled."""
        Subscription.objects.create(
            user=self.user, plan_type="daily", amount=100,
            is_active=False, is_cancelled=True,
            expires_at=timezone.now() - timedelta(days=1),
        )
        payload = paystack_payload(reference="REF_PS_RESUB01", user_id=self.user.id)
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(
            Subscription.objects.filter(user=self.user, is_cancelled=True).exists()
        )
        self.assertTrue(
            Subscription.objects.filter(user=self.user, is_active=True).exists()
        )

    def test_non_charge_event_ignored(self):
        """Non charge.success events return ignored without creating a Subscription."""
        payload = {"event": "transfer.success", "data": {}}
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get("status"), "ignored")

    def test_invalid_signature_rejected(self):
        """Fix 4 — invalid HMAC signature returns non-200 or ignored, no Subscription."""
        payload = paystack_payload(reference="REF_BAD_SIG", user_id=self.user.id)
        resp = self._post(payload, sign=False)
        # Should NOT create a subscription
        self.assertFalse(
            Subscription.objects.filter(user=self.user, payment_reference="REF_BAD_SIG").exists()
        )

    def test_webhook_event_created_for_non_success(self):
        """Fix 5 — non-charge.success events also produce a WebhookEvent row."""
        payload = {"event": "subscription.create", "data": {}}
        resp = self._post(payload)
        self.assertEqual(resp.status_code, 200)
        evt = WebhookEvent.objects.filter(channel="Paystack").last()
        self.assertIsNotNone(evt)
        self.assertIn("ignored", evt.outcome)

    def test_transaction_amount_set_on_paystack(self):
        """Fix 9 — Transaction.amount is set for Paystack top-up."""
        payload = paystack_payload(reference="REF_AMT_PS01", amount_kobo=10000,
                                   user_id=self.user.id)
        self._post(payload)
        txn = Transaction.objects.filter(
            user=self.user, difficulty__icontains="Paystack"
        ).first()
        self.assertIsNotNone(txn)
        self.assertEqual(int(txn.amount), 100)  # 10000 kobo = 100 naira


# ---------------------------------------------------------------------------
# WebhookEvent audit tests
# ---------------------------------------------------------------------------

class WebhookEventAuditTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.game = make_game("NaijaIQ", "https://naijaiq.ng")

    def test_bbc_webhook_event_outcome_success(self):
        """Successful BBC charge sets outcome='success' on WebhookEvent."""
        payload = bbc_payload(seq="SEQ_OUTCOME01")
        self.client.post(
            BBC_DATASYNC_URL,
            data=json.dumps(payload),
            content_type="application/json",
        )
        evt = WebhookEvent.objects.filter(channel="BBC", outcome="success").first()
        self.assertIsNotNone(evt)
        self.assertIsNotNone(evt.processed_at)

    def test_bbc_webhook_event_outcome_unknown_plan(self):
        """Unknown appliedPlan BBC payload produces outcome='unknown_plan'."""
        payload = bbc_payload(plan_id="UNKNOWN_PLAN_XYZ", seq="SEQ_UNK002")
        self.client.post(
            BBC_DATASYNC_URL,
            data=json.dumps(payload),
            content_type="application/json",
        )
        evt = WebhookEvent.objects.filter(channel="BBC", outcome="unknown_plan").first()
        self.assertIsNotNone(evt)

    def test_bbc_webhook_event_unsubscription(self):
        """Unsubscription operationId produces a WebhookEvent row."""
        user = make_user(self.game)
        Subscription.objects.create(
            user=user, plan_type="daily", amount=100, is_active=True,
            expires_at=timezone.now() + timedelta(hours=20),
        )
        payload = bbc_payload(seq="SEQ_UNSUB01", op="ACI")
        self.client.post(
            BBC_DATASYNC_URL,
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertTrue(WebhookEvent.objects.filter(channel="BBC").exists())
