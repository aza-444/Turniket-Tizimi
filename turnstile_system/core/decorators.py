"""Rollar bo'yicha kirish huquqlarini tekshiruvchi decoratorlar."""

from functools import wraps
from django.contrib import messages
from django.shortcuts import redirect
from django.core.exceptions import PermissionDenied


def get_user_role(user) -> str:
    """Foydalanuvchi rolini xavfsiz aniqlash."""
    if not user.is_authenticated:
        return ""
    if user.is_superuser:
        return "admin"
    if hasattr(user, "profile"):
        return user.profile.role
    return "hr"


def admin_required(view_func):
    """Faqat Administrator uchun mo'ljallangan sahifalar."""
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        if hasattr(request.user, "profile") and request.user.profile.is_admin:
            return view_func(request, *args, **kwargs)
        
        messages.error(request, "Ushbu amalni bajarish uchun faqat Administrator huquqi talab qilinadi!")
        return redirect("dashboard")
    return _wrapped_view


def hr_required(view_func):
    """Admin yoki Kadrlar bo'limi (Otdel kadr) uchun."""
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        if hasattr(request.user, "profile") and request.user.profile.is_hr:
            return view_func(request, *args, **kwargs)
        
        messages.error(request, "Sizda kadrlar bo'limiga tegishli ushbu sahifaga kirish huquqi yo'q!")
        return redirect("dashboard")
    return _wrapped_view


def security_required(view_func):
    """Admin, Kadrlar bo'limi yoki Xavfsizlik xodimi uchun."""
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        if hasattr(request.user, "profile") and request.user.profile.is_security:
            return view_func(request, *args, **kwargs)
        
        messages.error(request, "Sizda ushbu sahifaga kirish ruxsati yo'q!")
        return redirect("dashboard")
    return _wrapped_view
