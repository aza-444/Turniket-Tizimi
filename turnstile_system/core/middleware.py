"""Middleware — Birinchi kirishda dastlabki parolni majburiy almashtirish va Litsenziya nazorati."""

from django.shortcuts import redirect
from django.urls import reverse

from .license_service import get_current_license_status


class ForcePasswordChangeMiddleware:
    """
    Agar foydalanuvchi profilida `must_change_password=True` bo'lsa,
    parolni o'zgartirmaguncha boshqa sahifalarga o'tishga ruxsat bermaydi.
    """

    EXEMPT_PREFIXES = (
        "/change-password/",
        "/logout/",
        "/login/",
        "/set-language/",
        "/static/",
        "/api/",
        "/admin/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            profile = getattr(user, "profile", None)
            if profile and getattr(profile, "must_change_password", False):
                path = request.path or "/"
                if not any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
                    return redirect(reverse("change_password"))
        return self.get_response(request)


class LicenseCheckMiddleware:
    """
    14 kunlik sinov muddati tugagandan so'ng faol litsenziya bo'lmasa,
    foydalanuvchini Litsenziya faollashtirish sahifasiga yo'naltiradi.
    """

    EXEMPT_PREFIXES = (
        "/license/",
        "/login/",
        "/logout/",
        "/change-password/",
        "/set-language/",
        "/organization/logo/",
        "/static/",
        "/api/",
        "/admin/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            path = request.path or "/"
            if not any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
                status = get_current_license_status()
                if not status.get("valid", False):
                    return redirect(reverse("license_settings"))
        return self.get_response(request)
