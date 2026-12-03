"""
Django kontekst protsessori — Barcha shablonlarga tanlangan til lug'atini (t) uzatadi.
"""

from .translations import get_translation


def translation_context(request):
    """
    Sessiya yoki cookie dan joriy tilni oladi ('uz' yoki 'ru')
    va barcha shablonlar uchun 't' va 'current_lang' o'zgaruvchilarini taqdim etadi.
    """
    lang = request.session.get("lang") or request.COOKIES.get("lang") or "uz"
    if lang not in ("uz", "ru"):
        lang = "uz"

    return {
        "current_lang": lang,
        "t": get_translation(lang),
    }
