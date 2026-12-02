import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest.mock import MagicMock, patch
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
import stripe
from .models import Workspace, Brand, Metric


class OwnerFlow(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            "owner@example.com", "owner@example.com", "example-secret"
        )
        self.w = Workspace.objects.create(owner=self.owner)
        self.client.force_login(self.owner)
        self.client.post("/studio/", {"name": "Studio Sol", "handle": "studio-sol"})
        self.b = Brand.objects.get()
        self.page = reverse("edit", args=[self.b.key])

    def edit(self, action="save", **changes):
        self.b.refresh_from_db()
        body = dict(
            name="Studio Sol",
            bio="Independent design",
            handle=self.b.handle,
            background="#eeeeee",
            accent="#543c71",
            theme="violet",
            action=action,
            revision=self.b.revision,
            links=json.dumps(
                [{"label": "Shop", "url": "https://example.com/shop", "kind": "link"}]
            ),
        )
        return self.client.post(self.page, body | changes)

    def activate(self):
        Workspace.objects.filter(pk=self.w.pk).update(
            verified=True,
            state="active",
            paid_until=timezone.now() + timedelta(days=30),
        )

    def test_unpaid_can_edit_but_cannot_publish(self):
        self.assertEqual(self.edit().status_code, 302)
        self.edit("publish")
        self.assertEqual(self.client.get("/studio-sol/").status_code, 404)
        self.client.post("/studio/", {"name": "Other", "handle": "other"})
        self.assertEqual(Brand.objects.count(), 1)

    def test_publish_snapshot_rename_and_qr(self):
        self.activate()
        self.edit("publish")
        self.assertContains(self.client.get("/studio-sol/"), "Independent design")
        self.edit(bio="Unreleased", handle="new-name")
        self.assertNotContains(self.client.get("/studio-sol/"), "Unreleased")
        self.assertEqual(self.client.get("/new-name/").status_code, 404)
        self.edit("publish", handle="new-name")
        self.assertRedirects(self.client.get("/studio-sol/"), "/new-name/")
        self.assertRedirects(
            self.client.get(reverse("qr_jump", args=[self.b.key])), "/new-name/"
        )
        self.assertTrue(
            self.client.get(reverse("qr", args=[self.b.key])).content.startswith(
                b"\x89PNG"
            )
        )

    def test_clicks_are_logged_and_suspension_stops_redirect(self):
        self.activate()
        self.edit("publish")
        self.b.refresh_from_db()
        path = reverse("go", args=[self.b.key, self.b.live["links"][0]["id"]])
        self.assertRedirects(
            self.client.get(path),
            "https://example.com/shop",
            fetch_redirect_response=False,
        )
        self.assertEqual(Metric.objects.get().count, 1)
        Brand.objects.filter(pk=self.b.pk).update(suspended=True)
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_other_owner_has_no_access(self):
        user = User.objects.create_user("other@example.com")
        Workspace.objects.create(owner=user)
        self.client.force_login(user)
        for name in ("edit", "analytics", "qr"):
            self.assertEqual(
                self.client.get(reverse(name, args=[self.b.key])).status_code, 404
            )
        self.assertEqual(
            self.client.post(reverse("primary", args=[self.b.key])).status_code, 404
        )
        self.assertEqual(self.edit().status_code, 404)
        self.client.post("/studio/", {"name": "Other", "handle": self.b.handle})
        self.assertEqual(Brand.objects.count(), 1)

    def test_downgrade_keeps_selected_brand_and_grace_expires(self):
        self.activate()
        Workspace.objects.filter(pk=self.w.pk).update(plan="multi")
        self.edit("publish")
        self.client.post("/studio/", {"name": "Second", "handle": "brand-two"})
        second = Brand.objects.get(handle="brand-two")
        self.client.post(reverse("primary", args=[second.key]))
        Workspace.objects.filter(pk=self.w.pk).update(plan="solo")
        self.assertEqual(self.client.get("/studio-sol/").status_code, 404)
        self.client.post(reverse("primary", args=[self.b.key]))
        Workspace.objects.filter(pk=self.w.pk).update(
            state="past_due", failed_since=timezone.now()
        )
        self.assertEqual(self.client.get("/studio-sol/").status_code, 200)
        Workspace.objects.filter(pk=self.w.pk).update(
            failed_since=timezone.now() - timedelta(days=8)
        )
        self.assertEqual(self.client.get("/studio-sol/").status_code, 404)

    def test_signup_email_and_reset(self):
        self.client.logout()
        self.client.post(
            "/signup/", {"email": "person@example.com", "password": "mango-spring-4082"}
        )
        url = mail.outbox[-1].body.strip().splitlines()[-1]
        self.client.get(url)
        self.assertTrue(
            Workspace.objects.get(owner__email="person@example.com").verified
        )
        self.client.logout()
        self.client.post("/reset/", {"email": "person@example.com"})
        self.assertIn("/reset/confirm/", mail.outbox[-1].body)

    def test_owner_screens(self):
        for url in (
            "/",
            "/demo/",
            "/billing/",
            "/health/",
            "/studio/",
            self.page,
            reverse("analytics", args=[self.b.key]),
        ):
            self.assertEqual(self.client.get(url).status_code, 200)

    @patch.dict(
        "os.environ",
        {
            "STRIPE_WEBHOOK_SECRET": "test-webhook",
            "STRIPE_MULTI_PRICE_ID": "price_multi",
            "STRIPE_SOLO_PRICE_ID": "price_solo",
        },
    )
    @patch("studio.billing.client")
    def test_signed_webhook_idempotently_syncs_subscription(self, client):
        Workspace.objects.filter(pk=self.w.pk).update(customer="cus_1")
        sub = stripe.Subscription.construct_from(
            {
                "id": "sub_1",
                "status": "active",
                "created": 1,
                "items": {
                    "object": "list",
                    "data": [
                        {
                            "object": "subscription_item",
                            "price": {"id": "price_multi", "object": "price"},
                            "current_period_end": int(time.time()) + 86000,
                        }
                    ],
                },
            },
            None,
        )
        subscriptions = client.return_value.v1.subscriptions
        subscriptions.list.return_value.auto_paging_iter.side_effect = lambda: iter(
            [sub]
        )
        event = {
            "id": "evt_1",
            "object": "event",
            "type": "customer.subscription.updated",
            "data": {
                "object": {"id": "sub_1", "object": "subscription", "customer": "cus_1"}
            },
        }
        body = json.dumps(event).encode()
        t = str(int(time.time()))
        sig = hmac.new(
            b"test-webhook", t.encode() + b"." + body, hashlib.sha256
        ).hexdigest()
        for i in range(2):
            r = self.client.post(
                "/api/stripe/",
                body,
                content_type="application/json",
                HTTP_STRIPE_SIGNATURE=f"t={t},v1={sig}",
            )
            self.assertEqual(r.status_code, 200)
        self.w.refresh_from_db()
        self.assertTrue(self.w.paid)
        self.assertEqual(self.w.plan, "multi")
        self.assertEqual(
            self.client.post(
                "/api/stripe/", body, content_type="application/json"
            ).status_code,
            400,
        )

    @patch.dict(
        "os.environ",
        {
            "STRIPE_API_KEY": "test",
            "STRIPE_WEBHOOK_SECRET": "test",
            "STRIPE_MULTI_PRICE_ID": "price_multi",
            "STRIPE_SOLO_PRICE_ID": "price_solo",
        },
    )
    @patch("studio.billing.client")
    def test_checkout_uses_configured_price_and_reuses_open_session(self, client):
        Workspace.objects.filter(pk=self.w.pk).update(verified=True)
        api = client.return_value.v1
        api.customers.create.return_value.id = "cus_1"
        api.subscriptions.list.return_value.auto_paging_iter.return_value = []
        session = MagicMock(
            id="cs_1", status="open", url="https://checkout.stripe.com/example"
        )
        session.metadata.plan = "solo"
        api.checkout.sessions.create.return_value = session
        api.checkout.sessions.retrieve.return_value = session
        for i in range(2):
            self.assertEqual(
                self.client.post("/billing/", {"plan": "solo"}).url, session.url
            )
        self.assertEqual(api.checkout.sessions.create.call_count, 1)
        params = api.checkout.sessions.create.call_args.args[0]
        self.assertEqual(params["line_items"][0]["price"], "price_solo")
