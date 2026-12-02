from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path
from django.views.generic import TemplateView
from . import views as v, billing as b

urlpatterns = [
    path("", TemplateView.as_view(template_name="home.html"), name="home"),
    path("demo/", TemplateView.as_view(template_name="demo.html"), name="demo"),
    path("admin/", admin.site.urls),
    path("health/", v.health),
    path("signup/", v.signup, name="signup"),
    path("login/", auth.LoginView.as_view(), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("verify/resend/", v.resend, name="resend"),
    path("verify/<str:token>/", v.verify, name="verify"),
    path("reset/", auth.PasswordResetView.as_view(), name="password_reset"),
    path(
        "reset/sent/", auth.PasswordResetDoneView.as_view(), name="password_reset_done"
    ),
    path(
        "reset/confirm/<uidb64>/<token>/",
        auth.PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path(
        "reset/done/",
        auth.PasswordResetCompleteView.as_view(),
        name="password_reset_complete",
    ),
    path("studio/", v.studio, name="studio"),
    path("studio/<uuid:key>/", v.edit, name="edit"),
    path("studio/<uuid:key>/qr/", v.qr, name="qr"),
    path("studio/<uuid:key>/primary/", v.primary, name="primary"),
    path("studio/<uuid:key>/analytics/", v.analytics, name="analytics"),
    path("billing/", b.billing, name="billing"),
    path("api/stripe/", b.webhook, name="stripe_webhook"),
    path("go/<uuid:key>/<slug:link>/", v.go, name="go"),
    path("report/<uuid:key>/", v.report, name="report"),
    path("q/<uuid:key>/", v.qr_jump, name="qr_jump"),
    path("<slug:handle>/", v.public, name="public"),
]
