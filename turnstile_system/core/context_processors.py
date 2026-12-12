"""
Django kontekst protsessori — Barcha shablonlarga tanlangan til lug'atini (t), brend va tashkilot ma'lumotlarini uzatadi.
"""

from .translations import get_translation

BRAND_INFO = {
    "name": "Smart Control",
    "tagline_uz": "Aqlli Davomat va Kirish-Chiqish Nazorat Tizimi",
    "tagline_ru": "Умная система контроля доступа и учёта времени",
    "developer": "Aziz B",
    "telegram_handle": "@Aziz_555",
    "telegram_url": "https://t.me/Aziz_555",
    "phone_display": "+998 94 002 14 44",
    "phone_href": "tel:+998940021444",
}


def translation_context(request):
    """
    Sessiya yoki cookie dan joriy tilni oladi ('uz' yoki 'ru')
    va barcha shablonlar uchun 't', 'current_lang', 'brand' va 'org' o'zgaruvchilarini taqdim etadi.
    """
    lang = request.session.get("lang") or request.COOKIES.get("lang") or "uz"
    if lang not in ("uz", "ru"):
        lang = "uz"

    org = None
    try:
        from .models import OrganizationSettings
        org = OrganizationSettings.objects.filter(pk=1).first()
    except Exception:
        org = None

    return {
        "current_lang": lang,
        "t": get_translation(lang),
        "brand": BRAND_INFO,
        "org": org,
    }
