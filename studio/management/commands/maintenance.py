from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from studio.billing import client, configured, reconcile
from studio.models import Workspace


class Command(BaseCommand):
    help = "Reconcile billing and clear brand content 90 days after confirmed subscription expiry."

    def handle(self, *args, **options):
        if not configured():
            self.stderr.write("Billing configuration missing. Skipping maintenance.")
            return
        api = client()
        for pk in (
            Workspace.objects.exclude(customer=None)
            .values_list("pk", flat=True)
            .iterator()
        ):
            with transaction.atomic():
                w = Workspace.objects.select_for_update().get(pk=pk)
                reconcile(w, api)
                if w.ended_at and w.ended_at < timezone.now() - timedelta(days=90):
                    w.brands.all().delete()
                    w.ended_at = None
                    w.save(update_fields=["ended_at"])
