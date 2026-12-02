import logging
import os
from datetime import datetime, timezone as tz
import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import Workspace

log = logging.getLogger(__name__)


def prices():
    return {
        "solo": os.getenv("STRIPE_SOLO_PRICE_ID"),
        "multi": os.getenv("STRIPE_MULTI_PRICE_ID"),
    }


def client():
    return stripe.StripeClient(os.environ["STRIPE_API_KEY"], max_network_retries=2)


def configured():
    return all(
        [
            os.getenv("STRIPE_API_KEY"),
            os.getenv("STRIPE_WEBHOOK_SECRET"),
            *prices().values(),
        ]
    )


def reconcile(w, api):
    # The caller locks the workspace. Read current Stripe state on every delivery,
    # so reordered or repeated notifications cannot roll the account backwards.
    subscriptions = api.v1.subscriptions.list(
        {"customer": w.customer, "status": "all", "limit": 100}
    ).auto_paging_iter()
    valid = []
    for sub in subscriptions:
        items = sub["items"]["data"]
        if len(items) == 1 and items[0].price.id in prices().values():
            valid.append(sub)
    if not valid:
        return
    current = max(
        valid, key=lambda s: (s.status in ("active", "trialing", "past_due"), s.created)
    )
    item = current["items"]["data"][0]
    w.subscription = current.id
    w.plan = next(k for k, v in prices().items() if v == item.price.id)
    if current.status == "past_due" and not w.failed_since:
        invoice = api.v1.invoices.retrieve(current.latest_invoice)
        when = invoice.status_transitions.finalized_at or invoice.created
        w.failed_since = datetime.fromtimestamp(when, tz.utc)
    elif current.status != "past_due":
        w.failed_since = None
    w.state = current.status
    w.paid_until = datetime.fromtimestamp(item.current_period_end, tz.utc)
    if current.status in ("canceled", "incomplete_expired", "unpaid"):
        if not w.ended_at:
            w.ended_at = timezone.now()
    else:
        w.ended_at = None
    w.save()


@login_required
def billing(request):
    w = request.user.workspace
    if request.method != "POST":
        return render(request, "billing.html", {"w": w, "configured": configured()})
    if not configured() or not w.verified:
        messages.error(
            request,
            "Verify your email and check that billing is configured before subscribing.",
        )
        return redirect("billing")
    try:
        api = client()
        with transaction.atomic():
            w = Workspace.objects.select_for_update().get(pk=w.pk)
            if not w.customer:
                customer = api.v1.customers.create(
                    {"email": w.owner.email, "metadata": {"workspace": str(w.pk)}},
                    options={"idempotency_key": f"wizard-owner-{w.pk}"},
                )
                w.customer = customer.id
                w.save(update_fields=["customer"])
            back = settings.ORIGIN + "/billing/"
            if request.POST.get("plan") == "portal":
                portal = api.v1.billing_portal.sessions.create(
                    {"customer": w.customer, "return_url": back}
                )
                return redirect(portal.url)
            plan = request.POST.get("plan")
            if plan not in prices():
                return HttpResponse(status=400)
            if w.checkout:
                old = api.v1.checkout.sessions.retrieve(w.checkout)
                if old.status == "open":
                    if old.metadata.plan == plan:
                        return redirect(old.url)
                    api.v1.checkout.sessions.expire(old.id)
            reconcile(w, api)
            if w.state in (
                "active",
                "trialing",
                "past_due",
                "unpaid",
                "incomplete",
                "paused",
            ):
                messages.info(
                    request, "Manage your existing subscription in the billing portal."
                )
                return redirect("billing")
            session = api.v1.checkout.sessions.create(
                {
                    "mode": "subscription",
                    "customer": w.customer,
                    "line_items": [{"price": prices()[plan], "quantity": 1}],
                    "metadata": {"plan": plan},
                    "integration_identifier": "wizardlink_checkout_vqsmkzpa",
                    "success_url": back + "?checkout=complete",
                    "cancel_url": back,
                },
                options={
                    "idempotency_key": f"wl-checkout-{w.pk}-{plan}-{w.checkout or 'first'}"
                },
            )
            w.checkout = session.id
            w.save(update_fields=["checkout"])
            return redirect(session.url)
    except stripe.StripeError:
        log.exception("Billing service error")
        messages.error(request, "Billing is temporarily unavailable. Please try again.")
        return redirect("billing")


@csrf_exempt
@require_POST
def webhook(request):
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        return HttpResponse(status=503)
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.headers.get("Stripe-Signature", ""), secret
        )
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponse(status=400)
    if event.type.startswith(
        ("customer.subscription.", "checkout.session.", "invoice.")
    ):
        customer = getattr(event.data.object, "customer", None)
        if customer:
            with transaction.atomic():
                w = (
                    Workspace.objects.select_for_update()
                    .filter(customer=customer)
                    .first()
                )
                if w:
                    reconcile(w, client())
    return HttpResponse(status=200)
