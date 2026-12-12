"""Middleware — Birinchi kirishda dastlabki parolni majburiy almashtirish."""

from django.shortcuts import redirect
from django.urls import reverse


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
