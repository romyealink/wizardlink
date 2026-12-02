import io
import logging
from datetime import timedelta
import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import connection, IntegrityError, transaction
from django.db.models import F, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .content import clean_handle, foreground, new_draft, parse_editor, THEMES
from .models import Brand, Handle, Metric, Report, Workspace

log = logging.getLogger(__name__)


def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok")


def verify_mail(request, w):
    token = signing.dumps([w.pk, w.owner.email], salt="verify-owner")
    url = settings.ORIGIN + reverse("verify", args=[token])
    try:
        send_mail(
            "Verify your Wizard Link email",
            f"Open this link to verify your email and publish your page.\n\n{url}",
            None,
            [w.owner.email],
        )
    except (OSError, ValueError):
        log.warning("Verification email delivery failed for workspace %s", w.pk)
        messages.error(
            request,
            "Email delivery is unavailable. You can edit your draft and resend verification later.",
        )
    else:
        messages.success(request, "Check your inbox for your verification link.")


def signup(request):
    if request.user.is_authenticated:
        return redirect("studio")
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        try:
            validate_email(email)
            if len(email) > 150:
                raise ValueError("Use a shorter email address.")
            validate_password(password)
            with transaction.atomic():
                user = User.objects.create_user(email, email, password)
                w = Workspace.objects.create(owner=user)
        except (ValueError, ValidationError, IntegrityError) as e:
            messages.error(
                request,
                "This account could not be created. Try signing in or resetting your password."
                if isinstance(e, IntegrityError)
                else " ".join(e.messages)
                if isinstance(e, ValidationError)
                else str(e),
            )
        else:
            login(request, user)
            verify_mail(request, w)
            return redirect("studio")
    return render(request, "signup.html")


def verify(request, token):
    try:
        pk, email = signing.loads(token, salt="verify-owner", max_age=86400)
        w = get_object_or_404(Workspace, pk=pk, owner__email=email)
        Workspace.objects.filter(pk=w.pk).update(verified=True)
        messages.success(request, "Email verified.")
    except signing.BadSignature:
        messages.error(
            request, "Verification link expired. Request a new one in your studio."
        )
    return redirect("studio")


@login_required
@require_POST
def resend(request):
    w = request.user.workspace
    if (
        not w.verified
        and request.session.get("verify_sent", 0) < timezone.now().timestamp() - 60
    ):
        verify_mail(request, w)
        request.session["verify_sent"] = timezone.now().timestamp()
    return redirect("studio")


@login_required
def studio(request):
    w, _ = Workspace.objects.get_or_create(owner=request.user)
    if request.method == "POST":
        try:
            with transaction.atomic():
                w = Workspace.objects.select_for_update().get(pk=w.pk)
                if w.brands.count() >= w.capacity:
                    raise ValueError("Your current plan has reached its brand limit.")
                h = clean_handle(request.POST.get("handle", ""))
                name = request.POST.get("name", "").strip()
                if not name or len(name) > 80:
                    raise ValueError("Enter a brand name of up to 80 characters.")
                b = Brand.objects.create(workspace=w, handle=h, draft=new_draft(name))
                Handle.objects.create(name=h, brand=b)
                if w.primary_id is None:
                    w.primary = b
                    w.save(update_fields=["primary"])
            return redirect("edit", key=b.key)
        except (ValueError, IntegrityError) as e:
            messages.error(
                request,
                "That handle is already claimed. Try a different spelling."
                if isinstance(e, IntegrityError)
                else str(e),
            )
    return render(request, "studio.html", {"w": w, "brands": w.brands.order_by("id")})


@login_required
def edit(request, key):
    w = request.user.workspace
    b = get_object_or_404(Brand, workspace=w, key=key)
    if request.method == "POST":
        try:
            with transaction.atomic():
                w = Workspace.objects.select_for_update().get(pk=w.pk)
                b = Brand.objects.select_for_update().get(pk=b.pk)
                if str(b.revision) != request.POST.get("revision"):
                    raise ValueError(
                        "This page changed in another tab. Reload before saving."
                    )
                draft = parse_editor(request, b.draft)
                handle = clean_handle(request.POST.get("handle", ""))
                previous = Handle.objects.filter(pk=handle).first()
                if previous and previous.brand_id != b.pk:
                    raise ValueError("That handle is already claimed.")
                Handle.objects.get_or_create(name=handle, defaults={"brand": b})
                b.draft = draft
                # Keep the public address and content together until the owner publishes.
                b.draft["handle"] = handle
                if request.POST.get("action") == "publish":
                    if (
                        not w.paid
                        or not w.verified
                        or b.suspended
                        or (w.plan == "solo" and w.primary_id != b.pk)
                    ):
                        raise ValueError(
                            "Publishing requires a verified email, an active plan and an eligible page. Use Save draft to keep edits."
                        )
                    if not any(x["kind"] != "heading" for x in draft["links"]):
                        raise ValueError("Add at least one link before publishing.")
                    b.live = draft.copy()
                    b.handle = handle
                    Handle.objects.filter(name=handle, brand=b).update(published=True)
                b.revision += 1
                b.save()
            messages.success(
                request,
                "Page published."
                if request.POST.get("action") == "publish"
                else "Draft saved.",
            )
            return redirect("edit", key=b.key)
        except (ValueError, IntegrityError) as e:
            messages.error(
                request,
                "That handle is already claimed."
                if isinstance(e, IntegrityError)
                else str(e),
            )
    return render(
        request,
        "edit.html",
        {
            "b": b,
            "w": w,
            "d": b.draft,
            "themes": THEMES,
            "share": settings.ORIGIN + reverse("qr_jump", args=[key]),
        },
    )


@login_required
@require_POST
def primary(request, key):
    w = request.user.workspace
    b = get_object_or_404(Brand, workspace=w, key=key)
    w.primary = b
    w.save(update_fields=["primary"])
    messages.success(request, "Primary brand updated.")
    return redirect("studio")


def touch(b, key="", label=""):
    row, _ = Metric.objects.get_or_create(brand=b, day=timezone.localdate(), link=key)
    Metric.objects.filter(pk=row.pk).update(count=F("count") + 1, label=label)


def public(request, handle):
    h = get_object_or_404(Handle.objects.select_related("brand__workspace"), pk=handle)
    b = h.brand
    if not b.visible or not h.published:
        raise Http404
    if handle != b.handle:
        return redirect("public", handle=b.handle)
    if request.method == "GET":
        touch(b)
    return render(
        request,
        "public.html",
        {
            "b": b,
            "d": b.live,
            "fg": foreground(b.live["background"]),
            "button_fg": foreground(b.live["accent"]),
        },
    )


def live_brand(key):
    b = get_object_or_404(Brand.objects.select_related("workspace"), key=key)
    if not b.visible:
        raise Http404
    return b


def go(request, key, link):
    b = live_brand(key)
    for item in b.live["links"]:
        if item["id"] == link and item["kind"] != "heading":
            if request.method == "GET":
                touch(b, link, item["label"])
            return redirect(item["url"])
    raise Http404


def qr_jump(request, key):
    return redirect("public", handle=live_brand(key).handle)


@login_required
def qr(request, key):
    get_object_or_404(Brand, workspace=request.user.workspace, key=key)
    data = io.BytesIO()
    qrcode.make(settings.ORIGIN + reverse("qr_jump", args=[key])).save(
        data, format="PNG"
    )
    return HttpResponse(
        data.getvalue(),
        content_type="image/png",
        headers={"Content-Disposition": 'attachment; filename="wizard-link-qr.png"'},
    )


@login_required
def analytics(request, key):
    b = get_object_or_404(Brand, workspace=request.user.workspace, key=key)
    days = {"7": 7, "30": 30, "90": 90}.get(request.GET.get("days"), 30)
    rows = Metric.objects.filter(
        brand=b, day__gte=timezone.localdate() - timedelta(days=days - 1)
    )
    clicks = rows.exclude(link="")
    return render(
        request,
        "analytics.html",
        {
            "b": b,
            "days": days,
            "views": rows.filter(link="").aggregate(n=Sum("count"))["n"] or 0,
            "clicks": clicks.aggregate(n=Sum("count"))["n"] or 0,
            "rows": clicks.values("label", "link")
            .annotate(total=Sum("count"))
            .order_by("-total"),
        },
    )


def report(request, key):
    b = live_brand(key)
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if 5 <= len(reason) <= 500:
            Report.objects.create(brand=b, reason=reason)
            return render(request, "report.html", {"sent": True})
    return render(request, "report.html", {"b": b})
