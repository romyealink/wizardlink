import uuid
from datetime import timedelta
from django.conf import settings
from django.db import models
from django.utils import timezone


class Workspace(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    verified = models.BooleanField(default=False)
    customer = models.CharField(max_length=120, unique=True, null=True, blank=True)
    subscription = models.CharField(max_length=120, blank=True)
    checkout = models.CharField(max_length=120, blank=True)
    plan = models.CharField(max_length=12, default="solo")
    state = models.CharField(max_length=24, default="draft")
    failed_since = models.DateTimeField(null=True, blank=True)
    paid_until = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    primary = models.ForeignKey(
        "Brand", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    @property
    def paid(self):
        now = timezone.now()
        if self.state == "past_due":
            return self.failed_since and now < self.failed_since + timedelta(days=7)
        return (
            self.state in ("active", "trialing")
            and self.paid_until
            and now < self.paid_until
        )

    @property
    def capacity(self):
        return 5 if self.plan == "multi" and self.paid else 1

    def __str__(self):
        return self.owner.email


class Brand(models.Model):
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="brands"
    )
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    handle = models.SlugField(unique=True)
    draft = models.JSONField(default=dict)
    live = models.JSONField(default=dict, blank=True)
    suspended = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=0)

    @property
    def visible(self):
        w = self.workspace
        return (
            self.live
            and not self.suspended
            and w.paid
            and (w.plan == "multi" or w.primary_id == self.pk)
        )

    def __str__(self):
        return self.handle


class Handle(models.Model):
    published = models.BooleanField(default=False)
    name = models.SlugField(primary_key=True)
    brand = models.ForeignKey(Brand, on_delete=models.CASCADE, related_name="handles")


class Metric(models.Model):
    brand = models.ForeignKey(Brand, on_delete=models.CASCADE)
    day = models.DateField()
    link = models.CharField(max_length=40, blank=True)
    label = models.CharField(max_length=100, blank=True)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["brand", "day", "link"], name="metric_by_day"
            )
        ]


class Report(models.Model):
    brand = models.ForeignKey(Brand, on_delete=models.CASCADE)
    reason = models.TextField(max_length=500)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Report for {self.brand}"
