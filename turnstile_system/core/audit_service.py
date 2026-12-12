"""Audit jurnali yozuvlarini yozib borish servisi."""

from typing import Optional
from .models import AuditLog


def get_client_ip(request) -> str:
    """So'rovdan mijoz IP manzilini ajratib oladi."""
    if not request or not hasattr(request, "META"):
        return ""
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()[:64]
    return (request.META.get("REMOTE_ADDR") or "")[:64]


def record_audit(
    request_or_user,
    action: str,
    model_name: str,
    obj=None,
    details: str = "",
    object_id: str = "",
    object_repr: str = "",
) -> Optional[AuditLog]:
    """Tizimdagi amalni AuditLog jadvaliga yozadi."""
    user = None
    ip_address = ""

    if request_or_user is not None:
        if hasattr(request_or_user, "META"):
            ip_address = get_client_ip(request_or_user)
            u = getattr(request_or_user, "user", None)
            if u is not None and getattr(u, "is_authenticated", False):
                user = u
        elif getattr(request_or_user, "is_authenticated", False):
            user = request_or_user

    if obj is not None:
        if not object_id and getattr(obj, "pk", None) is not None:
            object_id = str(obj.pk)
        if not object_repr:
            object_repr = str(obj)

    username = user.username if user else "system"
    try:
        return AuditLog.objects.create(
            user=user,
            username=username[:150],
            action=action,
            model_name=model_name[:80],
            object_id=str(object_id)[:64],
            object_repr=str(object_repr)[:255],
            details=str(details or ""),
            ip_address=ip_address,
        )
    except Exception:
        return None
