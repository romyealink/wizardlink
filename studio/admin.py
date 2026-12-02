from django.contrib import admin
from .models import Brand, Workspace, Report


@admin.register(Workspace)
class WorkspaceAdmin(admin.ModelAdmin):
    list_display = ("owner", "state", "plan", "verified")
    search_fields = ("owner__email", "customer")
    readonly_fields = (
        "owner",
        "state",
        "plan",
        "customer",
        "subscription",
        "checkout",
        "failed_since",
        "paid_until",
        "ended_at",
        "primary",
    )


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ("handle", "workspace", "suspended")
    search_fields = ("handle", "workspace__owner__email")
    readonly_fields = ("workspace", "handle", "draft", "live", "revision")


admin.site.register(Report)
admin.site.site_header = "Wizard Link administration"
