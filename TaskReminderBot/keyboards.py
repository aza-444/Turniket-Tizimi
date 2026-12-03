from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from locales import get_text

def get_lang_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="lang_uz")],
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang_ru")],
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="lang_en")]
    ])

def get_main_keyboard(lang: str):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=get_text(lang, "btn_add_task")), KeyboardButton(text=get_text(lang, "btn_my_tasks"))],
            [KeyboardButton(text=get_text(lang, "btn_analytics")), KeyboardButton(text=get_text(lang, "btn_export"))],
            [KeyboardButton(text=get_text(lang, "btn_import")), KeyboardButton(text=get_text(lang, "btn_settings"))]
        ],
        resize_keyboard=True
    )

def get_cancel_keyboard(lang: str):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=get_text(lang, "btn_cancel_reply"))]
        ],
        resize_keyboard=True
    )

def get_admin_approve_keyboard(user_id: int, lang: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=get_text(lang, "btn_approve"), callback_data=f"approve_{user_id}")],
        [InlineKeyboardButton(text=get_text(lang, "btn_reject"), callback_data=f"reject_{user_id}")]
    ])

def get_date_keyboard(lang: str):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=get_text(lang, "btn_today")), KeyboardButton(text=get_text(lang, "btn_tomorrow"))],
            [KeyboardButton(text=get_text(lang, "btn_everyday"))],
            [KeyboardButton(text=get_text(lang, "btn_cancel_reply"))]
        ],
        resize_keyboard=True
    )

def get_priority_keyboard(lang: str):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=get_text(lang, "btn_p_high"))],
            [KeyboardButton(text=get_text(lang, "btn_p_normal")), KeyboardButton(text=get_text(lang, "btn_p_low"))],
            [KeyboardButton(text=get_text(lang, "btn_cancel_reply"))]
        ],
        resize_keyboard=True
    )

def get_task_manage_keyboard(task_id: int, lang: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=get_text(lang, "btn_done"), callback_data=f"task_done_{task_id}"),
            InlineKeyboardButton(text=get_text(lang, "btn_delete"), callback_data=f"task_delete_{task_id}")
        ]
    ])

def get_reminder_keyboard(task_id: int, lang: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=get_text(lang, "btn_started"), callback_data=f"task_started_{task_id}"),
            InlineKeyboardButton(text=get_text(lang, "btn_done"), callback_data=f"task_done_{task_id}")
        ],
        [
            InlineKeyboardButton(text=get_text(lang, "btn_snooze"), callback_data=f"task_snooze_{task_id}"),
            InlineKeyboardButton(text=get_text(lang, "btn_postpone"), callback_data=f"task_postpone_{task_id}")
        ],
        [
            InlineKeyboardButton(text=get_text(lang, "btn_cancel"), callback_data=f"task_cancel_{task_id}")
        ]
    ])
