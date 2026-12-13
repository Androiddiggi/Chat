import asyncio
import datetime
import json
import logging
import os
import random
import sqlite3
import time

from aiohttp import web, ClientSession
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
)

try:
    import psycopg
except ImportError:
    psycopg = None

TOKEN = "7705314975:AAEnijbNvqRETs9lePhB7lE-l641Z7lWZmc"  # Убедитесь, что токен живой (или возьмите новый из @BotFather)
ADMIN_ID = 759978565
GROQ_API_KEY = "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"  # Ключ Groq в кавычках напрямую!
GROQ_MODEL = "llama-3.3-70b-versatile"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_PG = bool(DATABASE_URL)

if USE_PG and psycopg is None:
    raise RuntimeError("Установите пакет psycopg[binary] для работы с PostgreSQL через DATABASE_URL.")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# --- ТАРИФЫ И КОНСТАНТЫ ---
STARS_PRICES = {"7days": 50, "1month": 120, "6months": 300, "1year": 600}
UNBAN_PRICE = 20
RECONNECT_PRICE = 15
AFTER_MSG_PRICE = 5
BOOST_PRIORITY_PRICE = 15
BOOST_KARMA_RESET_PRICE = 20

PROMOCODES = {
    "VIP1": {"vip_days": 1, "karma": 10},
    "VIP3": {"vip_days": 3, "karma": 15},
    "KARMA25": {"vip_days": 0, "karma": 25},
}

AI_PERSONALITIES = {
    "friendly": (
        "Ты дружелюбный, живой и внимательный собеседник в анонимном чате. "
        "Отвечай кратко, по-русски, естественно, без канцелярита и задавай лёгкий уточняющий вопрос."
    ),
    "flirt": (
        "Ты харизматичный, игривый и комплиментарный собеседник в режиме лёгкого флирта. "
        "Общайся на русском языке, красиво, с юмором и лёгкой интригой, без пошлости и грубости."
    ),
    "philosophical": (
        "Ты вдумчивый философский собеседник, который умеет глубоко и образно порассуждать о жизни, "
        "людях, космосе и выборе, но остаётся тёплым и понятным. Отвечай на русском языке."
    ),
}

INTERESTS_LIST = [
    "Ролевые игры", "Мемы", "Одиночество", "Флирт",
    "Игры", "Музыка", "Путешествия", "Аниме",
    "Фильмы", "Питомцы", "Книги", "Спорт"
]

ICEBREAK_QUESTIONS = [
    "Расскажи о своем самом неловком свидании.",
    "Какое твое самое странное увлечение, о котором мало кто знает?",
    "Если бы у тебя был 1 миллион долларов, на что бы ты его потратил прямо сейчас?",
    "Какой фильм или сериал ты готов пересматривать бесконечно?",
    "Опиши свой идеальный день от начала и до конца.",
    "Какую суперсилу вы бы выбрали и почему?",
    "Что тебя больше всего раздражает в людях?",
    "Какое твое самое яркое воспоминание из детства?",
    "Веришь ли ты в любовь с первого взгляда или это миф?",
    "Какое самое безумное решение ты принимал в своей жизни?",
    "Если бы ты мог изменить одно правило в мире, что бы это было?",
    "Твой любимый способ расслабиться после тяжелого дня?",
    "Кем ты мечтал стать в детстве и кем стал в итоге?",
    "Какая песня у тебя сейчас на репите?",
    "Поделись своим главным страхом."
]

ALLOWED_USER_FIELDS = {
    "gender", "age", "interests", "is_vip", "vip_until",
    "karma", "last_daily", "referrer_id", "streak_days",
    "last_quest_date", "daily_chats", "trial_used", "priority_until",
    "ai_style", "reports_count", "last_partner_id"
}

# --- БАЗА ДАННЫХ (POSTGRESQL / SQLITE) ---
def get_db_connection():
    if USE_PG:
        return psycopg.connect(DATABASE_URL)
    return sqlite3.connect("anon_ultimate_bot.db")

def _sql(query: str) -> str:
    return query.replace("?", "%s") if USE_PG else query

def init_db():
    with get_db_connection() as conn:
        cur = conn.cursor()
        if USE_PG:
            cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                gender TEXT DEFAULT 'M',
                age INTEGER DEFAULT 18,
                interests TEXT DEFAULT '',
                is_vip INTEGER DEFAULT 0,
                vip_until BIGINT DEFAULT 0,
                karma INTEGER DEFAULT 100,
                last_daily BIGINT DEFAULT 0,
                referrer_id BIGINT DEFAULT 0,
                streak_days INTEGER DEFAULT 0,
                last_quest_date TEXT DEFAULT '',
                daily_chats INTEGER DEFAULT 0,
                trial_used INTEGER DEFAULT 0,
                priority_until BIGINT DEFAULT 0,
                ai_style TEXT DEFAULT 'friendly',
                reports_count INTEGER DEFAULT 0,
                last_partner_id BIGINT DEFAULT 0
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS ratings (
                from_id BIGINT,
                to_id BIGINT,
                rating_type TEXT,
                PRIMARY KEY (from_id, to_id)
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS search_queue (
                user_id BIGINT PRIMARY KEY,
                target_gender TEXT DEFAULT 'ANY',
                priority INTEGER DEFAULT 0,
                created_at BIGINT DEFAULT 0
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS active_sessions (
                user_id BIGINT PRIMARY KEY,
                partner_id BIGINT NOT NULL
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id SERIAL PRIMARY KEY,
                sender_id BIGINT NOT NULL,
                receiver_id BIGINT NOT NULL,
                content TEXT NOT NULL,
                created_at BIGINT NOT NULL
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS used_promocodes (
                user_id BIGINT,
                code TEXT,
                PRIMARY KEY (user_id, code)
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS funnel_events (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                event_name TEXT NOT NULL,
                created_at BIGINT NOT NULL
            )""")
        else:
            cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                gender TEXT DEFAULT 'M',
                age INTEGER DEFAULT 18,
                interests TEXT DEFAULT '',
                is_vip INTEGER DEFAULT 0,
                vip_until INTEGER DEFAULT 0,
                karma INTEGER DEFAULT 100,
                last_daily INTEGER DEFAULT 0,
                referrer_id INTEGER DEFAULT 0,
                streak_days INTEGER DEFAULT 0,
                last_quest_date TEXT DEFAULT '',
                daily_chats INTEGER DEFAULT 0,
                trial_used INTEGER DEFAULT 0,
                priority_until INTEGER DEFAULT 0,
                ai_style TEXT DEFAULT 'friendly',
                reports_count INTEGER DEFAULT 0,
                last_partner_id INTEGER DEFAULT 0
            )""")
            for col_def in [
                "streak_days INTEGER DEFAULT 0",
                "last_quest_date TEXT DEFAULT ''",
                "daily_chats INTEGER DEFAULT 0",
                "trial_used INTEGER DEFAULT 0",
                "priority_until INTEGER DEFAULT 0",
                "ai_style TEXT DEFAULT 'friendly'",
                "reports_count INTEGER DEFAULT 0",
                "last_partner_id INTEGER DEFAULT 0"
            ]:
                try:
                    cur.execute(f"ALTER TABLE users ADD COLUMN {col_def}")
                except sqlite3.OperationalError:
                    pass

            cur.execute("""
            CREATE TABLE IF NOT EXISTS ratings (
                from_id INTEGER,
                to_id INTEGER,
                rating_type TEXT,
                PRIMARY KEY (from_id, to_id)
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS search_queue (
                user_id INTEGER PRIMARY KEY,
                target_gender TEXT DEFAULT 'ANY',
                priority INTEGER DEFAULT 0,
                created_at INTEGER DEFAULT 0
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS active_sessions (
                user_id INTEGER PRIMARY KEY,
                partner_id INTEGER NOT NULL
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                receiver_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS used_promocodes (
                user_id INTEGER,
                code TEXT,
                PRIMARY KEY (user_id, code)
            )""")
            cur.execute("""
            CREATE TABLE IF NOT EXISTS funnel_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                event_name TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )""")
        conn.commit()

def track_funnel(user_id: int, event_name: str):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            _sql("INSERT INTO funnel_events (user_id, event_name, created_at) VALUES (?, ?, ?)"),
            (user_id, event_name, int(time.time()))
        )
        conn.commit()

def get_funnel_counts() -> dict:
    events = ["start", "profile_edit", "search_start", "trial_vip", "paid_stars", "promo_used", "referral_join"]
    counts = {k: 0 for k in events}
    with get_db_connection() as conn:
        cur = conn.cursor()
        for ev in events:
            cur.execute(_sql("SELECT COUNT(DISTINCT user_id) FROM funnel_events WHERE event_name = ?"), (ev,))
            counts[ev] = cur.fetchone()[0]
    return counts

def user_exists_db(user_id: int) -> bool:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("SELECT 1 FROM users WHERE user_id = ?"), (user_id,))
        return cur.fetchone() is not None

def get_user_db(user_id):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("""
            SELECT gender, age, interests, is_vip, vip_until, karma, last_daily, referrer_id,
                   streak_days, last_quest_date, daily_chats, trial_used, priority_until,
                   ai_style, reports_count, last_partner_id
            FROM users WHERE user_id = ?
        """), (user_id,))
        res = cur.fetchone()

    now = int(time.time())
    if res:
        (
            gender, age, interests, is_vip, vip_until, karma, last_daily, referrer_id,
            streak_days, last_quest_date, daily_chats, trial_used, priority_until,
            ai_style, reports_count, last_partner_id
        ) = res
        if is_vip == 1 and vip_until > 0 and vip_until < now:
            update_user_db(user_id, "is_vip", 0)
            update_user_db(user_id, "vip_until", 0)
            is_vip = 0
        if priority_until > 0 and priority_until < now:
            update_user_db(user_id, "priority_until", 0)
            priority_until = 0
        return (
            gender, age, interests, is_vip, vip_until, karma, last_daily, referrer_id,
            streak_days, last_quest_date, daily_chats, trial_used, priority_until,
            ai_style or "friendly", reports_count or 0, last_partner_id or 0
        )

    with get_db_connection() as conn:
        cur = conn.cursor()
        if USE_PG:
            cur.execute("INSERT INTO users (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING", (user_id,))
        else:
            cur.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
        conn.commit()
    return ('M', 18, '', 0, 0, 100, 0, 0, 0, '', 0, 0, 0, 'friendly', 0, 0)

def update_user_db(user_id, field, value):
    if field not in ALLOWED_USER_FIELDS:
        raise ValueError(f"Недопустимое поле: {field}")
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql(f"UPDATE users SET {field} = ? WHERE user_id = ?"), (value, user_id))
        conn.commit()

def get_all_user_ids():
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT user_id FROM users")
        return [row[0] for row in cur.fetchall()]

def change_karma(user_id, amount):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("UPDATE users SET karma = karma + ? WHERE user_id = ?"), (amount, user_id))
        conn.commit()

def increment_reports(user_id):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("UPDATE users SET reports_count = COALESCE(reports_count, 0) + 1 WHERE user_id = ?"), (user_id,))
        conn.commit()

def get_user_stats(user_id):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("SELECT COUNT(*) FROM ratings WHERE to_id = ? AND rating_type = 'like'"), (user_id,))
        likes = cur.fetchone()[0]
        cur.execute(_sql("SELECT COUNT(*) FROM ratings WHERE to_id = ? AND rating_type = 'dislike'"), (user_id,))
        dislikes = cur.fetchone()[0]
    return likes, dislikes

def save_rating(from_id, to_id, rating_type):
    with get_db_connection() as conn:
        cur = conn.cursor()
        try:
            if USE_PG:
                cur.execute("""
                    INSERT INTO ratings (from_id, to_id, rating_type) VALUES (%s, %s, %s)
                    ON CONFLICT (from_id, to_id) DO UPDATE SET rating_type = EXCLUDED.rating_type
                """, (from_id, to_id, rating_type))
            else:
                cur.execute(
                    "INSERT OR REPLACE INTO ratings (from_id, to_id, rating_type) VALUES (?, ?, ?)",
                    (from_id, to_id, rating_type)
                )
            conn.commit()
        except Exception:
            pass

def add_vip_days(user_id, days):
    res = get_user_db(user_id)
    is_vip, vip_until = res[3], res[4]
    now = int(time.time())
    if is_vip == 1 and vip_until > now:
        new_until = vip_until + (days * 86400)
    else:
        new_until = now + (days * 86400)

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("UPDATE users SET is_vip = 1, vip_until = ? WHERE user_id = ?"), (new_until, user_id))
        conn.commit()

def add_priority_hours(user_id, hours: int):
    res = get_user_db(user_id)
    now = int(time.time())
    base = res[12] if res[12] > now else now
    update_user_db(user_id, "priority_until", base + hours * 3600)

def count_referrals(user_id):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("SELECT COUNT(*) FROM users WHERE referrer_id = ?"), (user_id,))
        return cur.fetchone()[0]

# --- ПЕРСИСТЕНТНЫЕ ОЧЕРЕДИ, СЕССИИ И ИСТОРИЯ СООБЩЕНИЙ ---
def db_queue_add(user_id: int, target_gender: str, priority: int):
    with get_db_connection() as conn:
        cur = conn.cursor()
        if USE_PG:
            cur.execute("""
                INSERT INTO search_queue (user_id, target_gender, priority, created_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id) DO UPDATE
                SET target_gender = EXCLUDED.target_gender, priority = EXCLUDED.priority
            """, (user_id, target_gender, priority, int(time.time())))
        else:
            cur.execute(
                "INSERT OR REPLACE INTO search_queue (user_id, target_gender, priority, created_at) VALUES (?, ?, ?, ?)",
                (user_id, target_gender, priority, int(time.time()))
            )
        conn.commit()

def db_queue_remove(user_id: int):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("DELETE FROM search_queue WHERE user_id = ?"), (user_id,))
        conn.commit()

def db_queue_list() -> list[dict]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT user_id, target_gender, priority, created_at FROM search_queue ORDER BY priority DESC, created_at ASC")
        rows = cur.fetchall()
    return [{"user_id": r[0], "target_gender": r[1], "priority": r[2], "created_at": r[3]} for r in rows]

def db_queue_count() -> int:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM search_queue")
        return cur.fetchone()[0]

def db_set_session(user_id: int, partner_id: int):
    with get_db_connection() as conn:
        cur = conn.cursor()
        if USE_PG:
            cur.execute("""
                INSERT INTO active_sessions (user_id, partner_id) VALUES (%s, %s)
                ON CONFLICT (user_id) DO UPDATE SET partner_id = EXCLUDED.partner_id
            """, (user_id, partner_id))
            cur.execute("""
                INSERT INTO active_sessions (user_id, partner_id) VALUES (%s, %s)
                ON CONFLICT (user_id) DO UPDATE SET partner_id = EXCLUDED.partner_id
            """, (partner_id, user_id))
        else:
            cur.execute("INSERT OR REPLACE INTO active_sessions (user_id, partner_id) VALUES (?, ?)", (user_id, partner_id))
            cur.execute("INSERT OR REPLACE INTO active_sessions (user_id, partner_id) VALUES (?, ?)", (partner_id, user_id))
        conn.commit()

def db_get_partner(user_id: int) -> int | None:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("SELECT partner_id FROM active_sessions WHERE user_id = ?"), (user_id,))
        row = cur.fetchone()
    return row[0] if row else None

def db_clear_session(user_id: int, partner_id: int):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("DELETE FROM active_sessions WHERE user_id IN (?, ?)"), (user_id, partner_id))
        conn.commit()

def db_active_pairs_count() -> int:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM active_sessions")
        return cur.fetchone()[0] // 2

def db_log_message(sender_id: int, receiver_id: int, content: str):
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            _sql("INSERT INTO chat_messages (sender_id, receiver_id, content, created_at) VALUES (?, ?, ?, ?)"),
            (sender_id, receiver_id, content[:500], int(time.time()))
        )
        conn.commit()

def db_get_recent_messages(user_a: int, user_b: int, limit: int = 10) -> list[tuple]:
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("""
            SELECT sender_id, content FROM chat_messages
            WHERE (sender_id = ? AND receiver_id = ?) OR (sender_id = ? AND receiver_id = ?)
            ORDER BY id DESC LIMIT ?
        """), (user_a, user_b, user_b, user_a, limit))
        rows = cur.fetchall()
    return list(reversed(rows))

# --- ИИ-СОБЕСЕДНИК (GROQ API) ---
async def ask_groq_ai(style: str, prompt_text: str) -> str:
    if not GROQ_API_KEY:
        return (
            "🤖 Я ИИ-собеседник в режиме заглушки (ключ `GROQ_API_KEY` пока не задан). "
            "Расскажи, как проходит твой день и какие темы тебе сейчас ближе?"
        )
    system_prompt = AI_PERSONALITIES.get(style, AI_PERSONALITIES["friendly"])
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt_text}
        ],
        "temperature": 0.85,
        "max_tokens": 300,
    }
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        async with ClientSession() as session:
            async with session.post(
                "https://api.groq.com/openai/v1/chat/completions",
                json=payload,
                headers=headers,
                timeout=20
            ) as resp:
                if resp.status != 200:
                    return "🤖 ИИ временно не отвечает, попробуй ещё раз через минуту."
                data = await resp.json()
                return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return "🤖 Не удалось связаться с ИИ-собеседником. Попробуйте позже."

# --- СТРУКТУРЫ ДАННЫХ ЧАТА И FSM ---
deanon_requests = set()     # (user_id, partner_id)
ai_chats = set()            # user_id in AI mode
free_note_targets = {}      # user_id -> target_id (бесплатная анонимная записка после диалога)

group_queue = []            # [user_id, ...]
group_rooms = {}            # user_id -> dict(members, names)

user_last_search_target = {}

class SettingsStates(StatesGroup):
    waiting_for_age = State()
    waiting_for_promo = State()

class AdminStates(StatesGroup):
    waiting_for_broadcast_message = State()

class PostChatStates(StatesGroup):
    waiting_for_after_msg = State()
    waiting_for_free_note = State()

# --- КЛАВИАТУРЫ ---
BTN_SEARCH_ANY = "🚀 Поиск любого собеседника"
BTN_SEARCH_F = "🙋‍♀️ Поиск Ж (Premium 💎)"
BTN_SEARCH_M = "🙋‍♂️ Поиск М (Premium 💎)"
BTN_FLIRT_SEARCH = "💋 Режим «Флирт»"
BTN_AI_CHAT = "🤖 Чат с ИИ"
BTN_GROUP_CHAT = "👥 Комната на троих"
BTN_INTERESTS = "📖 Интересы поиска"
BTN_PROFILE = "👤 Мой профиль"

BTN_CANCEL_SEARCH = "❌ Отменить поиск"
BTN_STOP_CHAT = "🛑 Остановить диалог"
BTN_NEXT_CHAT = "⏭ Следующий собеседник"
BTN_LEAVE_GROUP = "🚪 Выйти из комнаты"
BTN_STOP_AI = "🛑 Завершить чат с ИИ"

def get_search_menu_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=BTN_SEARCH_ANY), KeyboardButton(text=BTN_FLIRT_SEARCH)],
        [KeyboardButton(text=BTN_SEARCH_F), KeyboardButton(text=BTN_SEARCH_M)],
        [KeyboardButton(text=BTN_AI_CHAT), KeyboardButton(text=BTN_GROUP_CHAT)],
        [KeyboardButton(text=BTN_INTERESTS), KeyboardButton(text=BTN_PROFILE)]
    ], resize_keyboard=True)

def get_searching_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=BTN_CANCEL_SEARCH)]
    ], resize_keyboard=True)

def get_active_chat_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=BTN_STOP_CHAT), KeyboardButton(text=BTN_NEXT_CHAT)]
    ], resize_keyboard=True)

def get_ai_chat_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=BTN_STOP_AI)]
    ], resize_keyboard=True)

def get_group_chat_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=BTN_LEAVE_GROUP)]
    ], resize_keyboard=True)

def get_stars_periods_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎁 Пробный VIP 24ч (бесплатно)", callback_data="claim_trial_vip")],
        [InlineKeyboardButton(text=f"⏳ 7 дней — ⭐ {STARS_PRICES['7days']} Stars", callback_data="buy_stars_7days")],
        [InlineKeyboardButton(text=f"📅 1 месяц — ⭐ {STARS_PRICES['1month']} Stars", callback_data="buy_stars_1month")],
        [InlineKeyboardButton(text=f"📦 6 месяцев — ⭐ {STARS_PRICES['6months']} Stars", callback_data="buy_stars_6months")],
        [InlineKeyboardButton(text=f"👑 1 год — ⭐ {STARS_PRICES['1year']} Stars", callback_data="buy_stars_1year")],
        [InlineKeyboardButton(text=f"⚡ Приоритет 24ч — ⭐ {BOOST_PRIORITY_PRICE} Stars", callback_data="buy_boost_priority")],
        [InlineKeyboardButton(text=f"🧼 Сброс кармы до 100 — ⭐ {BOOST_KARMA_RESET_PRICE} Stars", callback_data="buy_boost_karma")],
        [InlineKeyboardButton(text="🎟 Ввести промокод", callback_data="enter_promocode")]
    ])

def get_report_kb(target_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👍 Лайк", callback_data=f"rate_like_{target_id}"),
            InlineKeyboardButton(text="👎 Дизлайк", callback_data=f"rate_dislike_{target_id}")
        ],
        [InlineKeyboardButton(text="🔁 Быстрый рематч", callback_data=f"quick_rematch_{target_id}")],
        [InlineKeyboardButton(text="📝 Анонимная записка", callback_data=f"free_note_{target_id}")],
        [InlineKeyboardButton(text=f"🔄 Вернуть в диалог — ⭐ {RECONNECT_PRICE} Stars", callback_data=f"buy_reconnect_{target_id}")],
        [InlineKeyboardButton(text=f"💌 Вдогонку — ⭐ {AFTER_MSG_PRICE} Stars", callback_data=f"buy_aftermsg_{target_id}")],
        [InlineKeyboardButton(text="📰 Спам и реклама", callback_data=f"report_spam_{target_id}")],
        [InlineKeyboardButton(text="❌ Пошлый собеседник", callback_data=f"report_nsfw_{target_id}")],
        [InlineKeyboardButton(text="🔞 Несовершеннолетний", callback_data=f"report_minor_{target_id}")],
        [InlineKeyboardButton(text="⚠️ Другая жалоба →", callback_data=f"report_other_{target_id}")]
    ])

def get_profile_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👁 Предпросмотр карточки", callback_data="preview_card"), InlineKeyboardButton(text="📖 Интересы", callback_data="quick_interests")],
        [InlineKeyboardButton(text="🔄 Сменить пол", callback_data="toggle_gender"), InlineKeyboardButton(text="🔢 Изменить возраст", callback_data="change_age")],
        [InlineKeyboardButton(text="🔗 Рефералы", callback_data="open_refs"), InlineKeyboardButton(text="💎 VIP / Бусты / Промо", callback_data="open_vip_menu")]
    ])

def get_chat_actions_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎲 Задать случайный вопрос", callback_data="play_icebreaker")],
        [InlineKeyboardButton(text="🎭 Предложить раскрыть профили (Деанон)", callback_data="propose_deanon")]
    ])

def get_ai_style_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="😊 Дружелюбный", callback_data="set_ai_friendly")],
        [InlineKeyboardButton(text="💋 Флирт", callback_data="set_ai_flirt")],
        [InlineKeyboardButton(text="🌌 Философский", callback_data="set_ai_philosophical")]
    ])

def get_unban_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"⚡ Мгновенный разбан — ⭐ {UNBAN_PRICE} Stars", callback_data="buy_unban")],
        [InlineKeyboardButton(text=f"🧼 Сброс кармы — ⭐ {BOOST_KARMA_RESET_PRICE} Stars", callback_data="buy_boost_karma")]
    ])

def get_admin_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Создать рассылку", callback_data="admin_start_broadcast")],
        [InlineKeyboardButton(text="📊 Статистика и воронка", callback_data="admin_stats")]
    ])

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ДЛЯ ПРОФИЛЯ ---
async def send_or_edit_profile(user_id: int, event):
    res = get_user_db(user_id)
    gender, age, interests, is_vip, vip_until, karma, last_daily, _, streak_days, last_quest_date, daily_chats, _, priority_until, ai_style, _, _ = res
    likes, dislikes = get_user_stats(user_id)

    now = int(time.time())
    daily_bonus_applied = False
    if now - last_daily >= 86400:
        change_karma(user_id, 2)
        update_user_db(user_id, "last_daily", now)
        karma += 2
        daily_bonus_applied = True

    today_str = datetime.date.today().isoformat()
    today_progress = daily_chats if last_quest_date == today_str else 0

    g_text = "👨 Мужской" if gender == "M" else "👩 Женский"
    v_text = f"💎 Premium (осталось {max(1, round((vip_until - now) / 86400))} дн.)" if is_vip else "Обычный пользователь"
    prio_text = f"⚡ Активен ({max(1, round((priority_until - now) / 3600))} ч.)" if priority_until > now else "Нет"
    ints_text = interests if interests else "не выбраны"

    profile_text = (
        f"👤 *Ваш профиль:*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 *Пол:* {g_text}\n"
        f"🔢 *Возраст:* {age} лет\n"
        f"🏷 *Интересы:* {ints_text}\n"
        f"👑 *Статус:* {v_text}\n"
        f"⚡ *Приоритет очереди:* {prio_text}\n"
        f"🤖 *Стиль ИИ:* {ai_style}\n\n"
        f"🔥 *Ежедневный квест:* {min(today_progress, 3)}/3 диалогов\n"
        f"📅 *Серия (стрик):* {streak_days} дн. (7 дн. = VIP)\n\n"
        f"📊 *Статистика отзывов:*\n"
        f"🔋 *Общая Карма:* {karma}\n"
        f"👍 *Лайков:* {likes} | 👎 *Дизлайков:* {dislikes}\n"
    )
    if daily_bonus_applied:
        profile_text += "\n🎁 *Вам начислена ежедневная награда: +2 к Карме!*"

    if isinstance(event, Message):
        await event.answer(profile_text, parse_mode="Markdown", reply_markup=get_profile_inline_kb())
    elif isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(profile_text, parse_mode="Markdown", reply_markup=get_profile_inline_kb())
        except TelegramBadRequest:
            pass

# --- ПРОВЕРКА ДОПУСКА К ПОИСКУ (ТОЛЬКО КАРМА) ---
async def can_user_search(user_id: int) -> bool:
    karma = get_user_db(user_id)[5]
    if karma < 20:
        await bot.send_message(
            user_id,
            "⚠️ *Вы заблокированы!*\nВаша карма опустилась ниже допустимого уровня (20) из-за жалоб пользователей.\n\n"
            "Вы можете разблокировать аккаунт за Stars или активировать промокод.",
            parse_mode="Markdown", reply_markup=get_unban_kb()
        )
        return False
    return True

# --- ЛОГИКА ПОИСКА ПАРТНЕРОВ 1 НА 1 (УМНАЯ ОЧЕРЕДЬ ПО КАРМЕ + ПРИОРИТЕТ) ---
async def try_match(user_id, target_gender):
    if not await can_user_search(user_id):
        return

    res = get_user_db(user_id)
    u_gen, _, interests, is_vip, _, u_karma, _, _, _, _, _, _, priority_until, _, _, _ = res
    now = int(time.time())
    has_priority = bool(is_vip or priority_until > now)
    low_karma_pool = u_karma < 50

    track_funnel(user_id, "search_start")
    user_last_search_target[user_id] = target_gender
    u_ints = set(interests.split(",")) if interests else set()
    partner_id = None

    for peer in db_queue_list():
        p_id = peer["user_id"]
        p_target_gender = peer["target_gender"]
        if p_id == user_id:
            continue

        p_res = get_user_db(p_id)
        p_gen, p_interests, _, _, p_karma = p_res[0], p_res[2], p_res[3], p_res[4], p_res[5]
        p_low_pool = p_karma < 50
        if low_karma_pool != p_low_pool:
            continue

        p_ints = set(p_interests.split(",")) if p_interests else set()

        if target_gender != "ANY" and target_gender != p_gen:
            continue
        if p_target_gender != "ANY" and p_target_gender != u_gen:
            continue

        interests_match = True
        if u_ints or p_ints:
            if not u_ints.intersection(p_ints):
                interests_match = False

        if interests_match:
            partner_id = p_id
            db_queue_remove(p_id)
            break

    if partner_id:
        db_queue_remove(user_id)
        db_set_session(user_id, partner_id)
        deanon_requests.discard((user_id, partner_id))
        deanon_requests.discard((partner_id, user_id))

        await bot.send_message(user_id, "🎉 Собеседник найден! Приятного общения.", reply_markup=get_active_chat_kb())
        await bot.send_message(user_id, "✨ Интерактив в диалоге:", reply_markup=get_chat_actions_kb())

        await bot.send_message(partner_id, "🎉 Собеседник найден! Приятного общения.", reply_markup=get_active_chat_kb())
        await bot.send_message(partner_id, "✨ Интерактив в диалоге:", reply_markup=get_chat_actions_kb())
    else:
        db_queue_add(user_id, target_gender, 1 if has_priority else 0)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🤖 Перейти в чат с ИИ", callback_data="fallback_to_ai")]
        ])
        await bot.send_message(
            user_id,
            "🔍 Ищу собеседника... Ожидайте или переключитесь на ИИ.",
            reply_markup=get_searching_kb()
        )
        await bot.send_message(user_id, "Свободных собеседников по фильтру сейчас мало:", reply_markup=kb)

async def close_chat(user_id, partner_id, initiator_id):
    db_clear_session(user_id, partner_id)
    deanon_requests.discard((user_id, partner_id))
    deanon_requests.discard((partner_id, user_id))

    update_user_db(user_id, "last_partner_id", partner_id)
    update_user_db(partner_id, "last_partner_id", user_id)

    text_report = (
        "Если хотите, оставьте мнение о вашем собеседнике или воспользуйтесь дополнительными функциями.\n\n"
        "⚠️ Если ваш собеседник нарушал правила чата, вы можете отправить на него жалобу."
    )

    target_for_initiator = partner_id if initiator_id == user_id else user_id
    await bot.send_message(initiator_id, "Вы закончили связь с собеседником 🙄\n\n" + text_report, reply_markup=get_search_menu_kb())
    await bot.send_message(initiator_id, "Действия после диалога:", reply_markup=get_report_kb(target_for_initiator))

    await bot.send_message(target_for_initiator, "Собеседник прервал диалог 😢\n\n" + text_report, reply_markup=get_search_menu_kb())
    await bot.send_message(target_for_initiator, "Действия после диалога:", reply_markup=get_report_kb(initiator_id))

# --- ГРУППОВАЯ КОМНАТА НА ТРОИХ ---
@dp.message(F.text == BTN_GROUP_CHAT)
async def join_group_room(message: Message):
    user_id = message.from_user.id
    if db_get_partner(user_id) is not None or user_id in group_rooms:
        await message.answer("Сначала завершите текущий диалог.")
        return
    if not await can_user_search(user_id):
        return

    if user_id not in group_queue:
        group_queue.append(user_id)

    if len(group_queue) >= 3:
        members = [group_queue.pop(0) for _ in range(3)]
        room_set = set(members)
        labels = ["🦊 Лиса", "🐺 Волк", "🐼 Панда"]
        random.shuffle(labels)
        member_names = dict(zip(members, labels))

        for m_id in members:
            group_rooms[m_id] = {"members": room_set, "names": member_names}
            await bot.send_message(
                m_id,
                f"👥 *Комната на троих собрана!*\nВаш псевдоним в комнате: *{member_names[m_id]}*\n\nПриятного общения!",
                parse_mode="Markdown",
                reply_markup=get_group_chat_kb()
            )
    else:
        await message.answer(f"👥 Ищем компанию ({len(group_queue)}/3 чел.)... Ожидайте.", reply_markup=get_searching_kb())

@dp.message(F.text == BTN_LEAVE_GROUP)
async def leave_group_room(message: Message):
    user_id = message.from_user.id
    if user_id not in group_rooms:
        await message.answer("Вы не в комнате.", reply_markup=get_search_menu_kb())
        return

    room_data = group_rooms[user_id]
    members = room_data["members"]
    leaver_name = room_data["names"][user_id]

    for m_id in members:
        group_rooms.pop(m_id, None)
        if m_id == user_id:
            await bot.send_message(m_id, "🚪 Вы покинули групповую комнату.", reply_markup=get_search_menu_kb())
        else:
            await bot.send_message(m_id, f"🚪 Участник *{leaver_name}* покинул комнату. Чат расформирован.", parse_mode="Markdown", reply_markup=get_search_menu_kb())

# --- РЕЖИМ «ФЛИРТ» И ЧАТ С ИИ ---
@dp.message(F.text == BTN_FLIRT_SEARCH)
async def search_flirt(message: Message):
    user_id = message.from_user.id
    if db_get_partner(user_id) is not None or user_id in group_rooms:
        return
    res = get_user_db(user_id)
    ints = set(res[2].split(",")) if res[2] else set()
    ints.add("Флирт")
    update_user_db(user_id, "interests", ",".join(ints))
    await try_match(user_id, "ANY")

@dp.message(F.text == BTN_AI_CHAT)
@dp.callback_query(F.data == "fallback_to_ai")
async def start_ai_mode(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if isinstance(event, CallbackQuery):
        await event.answer()
        db_queue_remove(user_id)
        send_target = event.message
    else:
        send_target = event

    if db_get_partner(user_id) is not None or user_id in group_rooms:
        await send_target.answer("Сначала завершите текущий диалог.")
        return

    ai_chats.add(user_id)
    style = get_user_db(user_id)[13]
    await send_target.answer(
        f"🤖 *Режим чата с ИИ включён!* (текущий характер: *{style}*)\n"
        f"Просто напишите сообщение или выберите характер ниже:",
        parse_mode="Markdown",
        reply_markup=get_ai_chat_kb()
    )
    await send_target.answer("🎭 Выберите стиль собеседника:", reply_markup=get_ai_style_kb())

@dp.callback_query(F.data.startswith("set_ai_"))
async def callback_set_ai_style(callback: CallbackQuery):
    style = callback.data.split("set_ai_")[1]
    if style in AI_PERSONALITIES:
        update_user_db(callback.from_user.id, "ai_style", style)
        await callback.answer(f"Стиль ИИ изменён на {style}")
        await callback.message.edit_text(f"🤖 Выбран стиль ИИ: *{style}*", parse_mode="Markdown")

@dp.message(F.text == BTN_STOP_AI)
async def stop_ai_mode(message: Message):
    ai_chats.discard(message.from_user.id)
    await message.answer("🤖 Вы вышли из чата с ИИ.", reply_markup=get_search_menu_kb())

# --- ПАНЕЛЬ АДМИНИСТРАТОРА, РАССЫЛКА И ВОРОНКА ---
@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("🛠 *Панель администратора*", parse_mode="Markdown", reply_markup=get_admin_kb())

@dp.callback_query(F.data == "admin_stats")
async def callback_admin_stats(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return
    users = get_all_user_ids()
    funnel = get_funnel_counts()
    await callback.message.answer(
        f"📊 *Статистика и воронка конверсии:*\n\n"
        f"👥 Всего пользователей в базе: *{len(users)}*\n"
        f"💬 Активных диалогов 1x1: *{db_active_pairs_count()}*\n"
        f"👥 Активных комнат на троих: *{len(group_rooms) // 3}*\n"
        f"🔎 В очереди поиска 1x1: *{db_queue_count()}*\n\n"
        f"📉 *Воронка пользователей:*\n"
        f"• Нажали /start: *{funnel['start']}*\n"
        f"• Меняли профиль/интересы: *{funnel['profile_edit']}*\n"
        f"• Запускали поиск: *{funnel['search_start']}*\n"
        f"• Активировали триал VIP: *{funnel['trial_vip']}*\n"
        f"• Оплатили Stars: *{funnel['paid_stars']}*\n"
        f"• Использовали промокод: *{funnel['promo_used']}*\n"
        f"• Пришли по рефералам: *{funnel['referral_join']}*",
        parse_mode="Markdown"
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_start_broadcast")
async def callback_start_broadcast(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return
    await callback.message.answer("📥 Отправьте сообщение для рассылки (текст, фото или видео).\n\nВсё, что вы отправите, будет переслано всем пользователям базы.")
    await state.set_state(AdminStates.waiting_for_broadcast_message)
    await callback.answer()

@dp.message(AdminStates.waiting_for_broadcast_message)
async def process_broadcast_message(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    users = get_all_user_ids()
    await message.answer(f"🚀 Начинаю рассылку на {len(users)} пользователей...")

    success = 0
    blocked = 0

    for uid in users:
        try:
            await message.copy_to(chat_id=uid)
            success += 1
            await asyncio.sleep(0.05)
        except Exception:
            blocked += 1

    await state.clear()
    await message.answer(f"✅ *Рассылка завершена!*\n\nУспешно доставлено: *{success}*\nЗаблокировали бота / Ошибка: *{blocked}*", parse_mode="Markdown")

@dp.callback_query(F.data.startswith("mod_"))
async def callback_admin_moderate(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return
    parts = callback.data.split("_")
    action, target_id = parts[1], int(parts[2])
    if action == "ban":
        update_user_db(target_id, "karma", 0)
        await callback.answer("Пользователь заблокирован (карма = 0)")
    elif action == "karma15":
        change_karma(target_id, -15)
        await callback.answer("Начислен штраф -15 кармы")
    elif action == "dismiss":
        await callback.answer("Жалоба отклонена")
    try:
        await callback.message.edit_text(callback.message.text + f"\n\n🛡 *Решение админа:* `{action}`", parse_mode="Markdown")
    except TelegramBadRequest:
        pass

# --- КОМАНДА СТАРТ + РЕФЕРАЛЫ ---
@dp.message(CommandStart())
async def cmd_start(message: Message):
    user_id = message.from_user.id
    args = message.text.split()

    exists = user_exists_db(user_id)
    get_user_db(user_id)
    track_funnel(user_id, "start")

    if not exists and len(args) > 1 and args[1].isdigit():
        ref_id = int(args[1])
        if ref_id != user_id and user_exists_db(ref_id):
            update_user_db(user_id, "referrer_id", ref_id)
            change_karma(ref_id, 20)
            add_vip_days(ref_id, 1)
            track_funnel(user_id, "referral_join")
            try:
                await bot.send_message(ref_id, "🎉 По вашей ссылке зарегистрировался новый пользователь!\n🎁 Вам начислено: *+20 Кармы* и *1 день VIP*!", parse_mode="Markdown")
            except Exception:
                pass

    await message.answer("👋 Добро пожаловать в анонимный чат!\n\nИспользуйте меню для поиска собеседников.", reply_markup=get_search_menu_kb())

# --- ОТОБРАЖЕНИЕ, КАРТОЧКА И УПРАВЛЕНИЕ ПРОФИЛЕМ ---
@dp.message(F.text == BTN_PROFILE)
@dp.message(Command("profile"))
@dp.message(Command("settings"))
async def cmd_profile(message: Message):
    await send_or_edit_profile(message.from_user.id, message)

@dp.callback_query(F.data == "preview_card")
async def callback_preview_card(callback: CallbackQuery):
    gender, age, interests, is_vip, _, karma = get_user_db(callback.from_user.id)[:6]
    likes, dislikes = get_user_stats(callback.from_user.id)
    g_text = "👨 М" if gender == "M" else "👩 Ж"
    vip_badge = " 💎VIP" if is_vip else ""
    ints_text = interests if interests else "не указаны"
    card = (
        f"🪪 *Предпросмотр вашей карточки в поиске:*\n"
        f"• {g_text}, *{age} лет*{vip_badge}\n"
        f"• Интересы: *{ints_text}*\n"
        f"• Карма: *{karma}* (👍 {likes} / 👎 {dislikes})"
    )
    await callback.answer()
    await callback.message.answer(card, parse_mode="Markdown")

@dp.callback_query(F.data == "quick_interests")
async def callback_quick_interests(callback: CallbackQuery):
    interests = get_user_db(callback.from_user.id)[2]
    await callback.answer()
    await callback.message.answer("Выберите интересы для поиска:", reply_markup=build_interests_keyboard(interests))

@dp.callback_query(F.data == "toggle_gender")
async def inline_toggle_gender(callback: CallbackQuery):
    user_id = callback.from_user.id
    gender = get_user_db(user_id)[0]
    update_user_db(user_id, "gender", "F" if gender == "M" else "M")
    track_funnel(user_id, "profile_edit")
    await callback.answer("Пол изменен!")
    await send_or_edit_profile(user_id, callback)

@dp.callback_query(F.data == "open_refs")
async def callback_open_refs(callback: CallbackQuery):
    user_id = callback.from_user.id
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start={user_id}"
    ref_count = count_referrals(user_id)

    text = (
        f"🔗 *Ваша реферальная ссылка:*\n`{ref_link}`\n\n"
        f"👥 Приглашено друзей: *{ref_count}*\n\n"
        f"🎁 За каждого приглашенного друга вы получаете:\n"
        f"• *+20 к Карме*\n"
        f"• *1 день VIP-статуса бесплатно!*"
    )
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад в профиль", callback_data="back_to_profile")]]))
    await callback.answer()

@dp.callback_query(F.data == "open_vip_menu")
@dp.callback_query(F.data == "back_to_periods")
async def callback_vip_menu(callback: CallbackQuery):
    await callback.message.edit_text("👑 *VIP, бусты и промокоды:*\n\nВыберите нужный вариант:", parse_mode="Markdown", reply_markup=get_stars_periods_kb())
    await callback.answer()

@dp.callback_query(F.data == "claim_trial_vip")
async def callback_claim_trial_vip(callback: CallbackQuery):
    user_id = callback.from_user.id
    trial_used = get_user_db(user_id)[11]
    if trial_used:
        await callback.answer("Пробный VIP уже был активирован ранее.", show_alert=True)
        return
    update_user_db(user_id, "trial_used", 1)
    add_vip_days(user_id, 1)
    track_funnel(user_id, "trial_vip")
    await callback.answer("Активирован пробный VIP на 24 часа!", show_alert=True)
    await send_or_edit_profile(user_id, callback)

@dp.message(Command("promo"))
@dp.callback_query(F.data == "enter_promocode")
async def start_promocode_entry(event: Message | CallbackQuery, state: FSMContext):
    if isinstance(event, CallbackQuery):
        await event.answer()
        await event.message.answer("🎟 Введите промокод:")
    else:
        await event.answer("🎟 Введите промокод:")
    await state.set_state(SettingsStates.waiting_for_promo)

@dp.message(SettingsStates.waiting_for_promo)
async def process_promocode(message: Message, state: FSMContext):
    user_id = message.from_user.id
    code = (message.text or "").strip().upper()
    await state.clear()
    if code not in PROMOCODES:
        await message.answer("❌ Неверный промокод.", reply_markup=get_search_menu_kb())
        return
    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute(_sql("SELECT 1 FROM used_promocodes WHERE user_id = ? AND code = ?"), (user_id, code))
        if cur.fetchone():
            await message.answer("⚠️ Вы уже использовали этот промокод.", reply_markup=get_search_menu_kb())
            return
        if USE_PG:
            cur.execute("INSERT INTO used_promocodes (user_id, code) VALUES (%s, %s)", (user_id, code))
        else:
            cur.execute("INSERT INTO used_promocodes (user_id, code) VALUES (?, ?)", (user_id, code))
        conn.commit()

    reward = PROMOCODES[code]
    if reward["vip_days"]:
        add_vip_days(user_id, reward["vip_days"])
    if reward["karma"]:
        change_karma(user_id, reward["karma"])
    track_funnel(user_id, "promo_used")
    await message.answer(
        f"🎉 Промокод *{code}* активирован! Начислено: VIP *{reward['vip_days']} дн.*, карма *+{reward['karma']}*.",
        parse_mode="Markdown",
        reply_markup=get_search_menu_kb()
    )

@dp.callback_query(F.data == "back_to_profile")
async def callback_back_profile(callback: CallbackQuery):
    await send_or_edit_profile(callback.from_user.id, callback)
    await callback.answer()

@dp.callback_query(F.data == "change_age")
async def inline_change_age(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("Введите ваш новый возраст (числом):")
    await state.set_state(SettingsStates.waiting_for_age)

@dp.message(SettingsStates.waiting_for_age)
async def process_change_age(message: Message, state: FSMContext):
    if message.text and message.text.isdigit() and 10 <= int(message.text) <= 99:
        update_user_db(message.from_user.id, "age", int(message.text))
        track_funnel(message.from_user.id, "profile_edit")
        await state.clear()
        await message.answer("✅ Возраст изменен!", reply_markup=get_search_menu_kb())
    else:
        await message.answer("Введите корректный возраст (число от 10 до 99).")

# --- ДОПОЛНИТЕЛЬНЫЕ КОМАНДЫ ---
@dp.message(Command("link"))
async def cmd_link(message: Message):
    user_id = message.from_user.id
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start={user_id}"
    ref_count = count_referrals(user_id)
    await message.answer(
        f"🔗 *Ваша реферальная ссылка:*\n`{ref_link}`\n\n"
        f"👥 Приглашено друзей: *{ref_count}*\n\n"
        f"🎁 За каждого друга: *+20 Кармы* и *1 день VIP*!",
        parse_mode="Markdown"
    )

@dp.message(Command("rules"))
async def cmd_rules(message: Message):
    rules_text = (
        "📜 *Правила общения в анонимном чате:*\n\n"
        "1. Запрещена реклама, спам и коммерция.\n"
        "2. Запрещен оскорбительный контент, шантаж и домогательства.\n"
        "3. Запрещено распространение материалов 18+ и контента с несовершеннолетними.\n\n"
        "⚠️ При падении кармы ниже 20 ваш аккаунт блокируется автоматически."
    )
    await message.answer(rules_text, parse_mode="Markdown")

@dp.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"🆔 Ваш Telegram ID: `{message.from_user.id}`", parse_mode="Markdown")

@dp.message(Command("help"))
async def cmd_help(message: Message):
    help_text = (
        "⚙️ *Доступные команды:*\n\n"
        "• /start — Запустить бота и открыть главное меню\n"
        "• /profile — Посмотреть и изменить профиль\n"
        "• /interests — Настройка интересов для поиска\n"
        "• /promo — Активировать промокод\n"
        "• /link — Ваша реферальная ссылка\n"
        "• /rules — Правила бота\n"
        "• /myid — Узнать свой Telegram ID\n"
        "• /stop — Завершить текущий диалог или выйти из поиска"
    )
    await message.answer(help_text, parse_mode="Markdown")

# --- ИНТЕРАКТИВ ВНУТРИ ЧАТА (ИГРА + ДЕАНОН) ---
@dp.callback_query(F.data == "play_icebreaker")
async def callback_icebreaker(callback: CallbackQuery):
    user_id = callback.from_user.id
    partner_id = db_get_partner(user_id)
    if partner_id is None:
        await callback.answer("Вы не в активном диалоге.", show_alert=True)
        return

    question = random.choice(ICEBREAK_QUESTIONS)
    game_msg = f"🎲 *Игра «Разговорный ледокол»*\n━━━━━━━━━━━━━━━━━━━━\nВопрос для обсуждения:\n\n_\"{question}\"_"

    await bot.send_message(user_id, game_msg, parse_mode="Markdown")
    await bot.send_message(partner_id, game_msg, parse_mode="Markdown")
    await callback.answer()

@dp.callback_query(F.data == "propose_deanon")
async def callback_propose_deanon(callback: CallbackQuery):
    user_id = callback.from_user.id
    partner_id = db_get_partner(user_id)
    if partner_id is None:
        await callback.answer("Вы не в активном диалоге.", show_alert=True)
        return

    deanon_requests.add((user_id, partner_id))

    if (partner_id, user_id) in deanon_requests:
        u_chat = await bot.get_chat(user_id)
        p_chat = await bot.get_chat(partner_id)
        u_link = f"@{u_chat.username}" if u_chat.username else f"[{u_chat.first_name}](tg://user?id={user_id})"
        p_link = f"@{p_chat.username}" if p_chat.username else f"[{p_chat.first_name}](tg://user?id={partner_id})"

        await bot.send_message(user_id, f"🎭 *Взаимное раскрытие!*\nПрофиль вашего собеседника: {p_link}", parse_mode="Markdown")
        await bot.send_message(partner_id, f"🎭 *Взаимное раскрытие!*\nПрофиль вашего собеседника: {u_link}", parse_mode="Markdown")
        deanon_requests.discard((user_id, partner_id))
        deanon_requests.discard((partner_id, user_id))
    else:
        await bot.send_message(user_id, "⏳ Запрос на раскрытие профилей отправлен собеседнику. Ожидаем его согласия...")
        await bot.send_message(
            partner_id,
            "🎭 *Собеседник предлагает раскрыть ваши профили (обменяться контактами)!*\n"
            "Нажмите кнопку «🎭 Предложить раскрыть профили» выше, если вы согласны.",
            parse_mode="Markdown"
        )
    await callback.answer()

# --- ОБРАБОТКА ПОИСКА, РЕМАТЧА И УПРАВЛЕНИЯ ЧАТОМ ---
@dp.message(F.text.in_([BTN_SEARCH_F, BTN_SEARCH_M]))
async def search_by_gender(message: Message):
    user_id = message.from_user.id
    is_vip = get_user_db(user_id)[3]
    if not is_vip:
        await message.answer("⚠️ *Поиск по полу доступен только Premium пользователям!*", parse_mode="Markdown", reply_markup=get_stars_periods_kb())
        return
    if db_get_partner(user_id) is not None or user_id in group_rooms:
        return
    ai_chats.discard(user_id)
    target = "F" if message.text == BTN_SEARCH_F else "M"
    await try_match(user_id, target)

@dp.message(F.text == BTN_SEARCH_ANY)
async def search_any(message: Message):
    user_id = message.from_user.id
    if db_get_partner(user_id) is not None or user_id in group_rooms:
        return
    ai_chats.discard(user_id)
    await try_match(user_id, "ANY")

@dp.message(F.text == BTN_CANCEL_SEARCH)
async def cancel_search_handler(message: Message):
    user_id = message.from_user.id
    db_queue_remove(user_id)
    if user_id in group_queue:
        group_queue.remove(user_id)
    await message.answer("❌ Поиск отменен.", reply_markup=get_search_menu_kb())

@dp.message(F.text == BTN_STOP_CHAT)
@dp.message(Command("stop"))
async def cmd_stop(message: Message):
    user_id = message.from_user.id
    db_queue_remove(user_id)
    ai_chats.discard(user_id)
    if user_id in group_queue:
        group_queue.remove(user_id)

    partner_id = db_get_partner(user_id)
    if partner_id is not None:
        await close_chat(user_id, partner_id, initiator_id=user_id)
    elif user_id in group_rooms:
        await leave_group_room(message)
    else:
        await message.answer("Ты сейчас ни с кем не общаешься.", reply_markup=get_search_menu_kb())

@dp.message(F.text == BTN_NEXT_CHAT)
async def next_chat_handler(message: Message):
    user_id = message.from_user.id
    target_gender = user_last_search_target.get(user_id, "ANY")
    partner_id = db_get_partner(user_id)
    if partner_id is not None:
        await close_chat(user_id, partner_id, initiator_id=user_id)
    await try_match(user_id, target_gender)

@dp.callback_query(F.data.startswith("quick_rematch_"))
async def callback_quick_rematch(callback: CallbackQuery):
    user_id = callback.from_user.id
    target_id = int(callback.data.split("quick_rematch_")[1])
    if db_get_partner(user_id) is not None or db_get_partner(target_id) is not None:
        await callback.answer("Кто-то из вас уже в диалоге!", show_alert=True)
        return
    await callback.answer("Запрос на быстрый рематч отправлен!")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Принять рематч", callback_data=f"accept_reconn_{user_id}")],
        [InlineKeyboardButton(text="❌ Отклонить", callback_data="decline_reconn")]
    ])
    try:
        await bot.send_message(target_id, "🔁 *Быстрый рематч!* Прошлый собеседник предлагает снова пообщаться.", parse_mode="Markdown", reply_markup=kb)
    except Exception:
        pass

# --- АНОНИМНАЯ ЗАПИСКА ПОСЛЕ ДИАЛОГА ---
@dp.callback_query(F.data.startswith("free_note_"))
async def callback_start_free_note(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    target_id = int(callback.data.split("free_note_")[1])
    if free_note_targets.get(user_id) == -1:
        await callback.answer("Вы уже отправили анонимную записку после этого диалога.", show_alert=True)
        return
    free_note_targets[user_id] = target_id
    await state.set_state(PostChatStates.waiting_for_free_note)
    await callback.answer()
    await callback.message.answer("📝 Напишите короткую анонимную записку бывшему собеседнику:")

@dp.message(PostChatStates.waiting_for_free_note)
async def process_free_note(message: Message, state: FSMContext):
    user_id = message.from_user.id
    target_id = free_note_targets.get(user_id)
    await state.clear()
    if not target_id or target_id <= 0 or not message.text:
        await message.answer("⚠️ Записка должна быть текстовой.", reply_markup=get_search_menu_kb())
        return
    free_note_targets[user_id] = -1
    try:
        await bot.send_message(target_id, f"📝 *Анонимная записка после диалога:*\n\n_{message.text}_", parse_mode="Markdown")
        await message.answer("✅ Анонимная записка отправлена!", reply_markup=get_search_menu_kb())
    except Exception:
        await message.answer("⚠️ Не удалось доставить записку.", reply_markup=get_search_menu_kb())

# --- РАБОТА С ПЛАТЕЖАМИ TELEGRAM STARS ---
@dp.callback_query(F.data.startswith("buy_stars_"))
async def process_stars_invoice(callback: CallbackQuery):
    await callback.answer()
    period = callback.data.split("buy_stars_")[1]
    stars_amount = STARS_PRICES[period]
    ru_names = {"7days": "7 дней", "1month": "1 месяц", "6months": "6 месяцев", "1year": "1 год"}

    await callback.message.answer_invoice(
        title=f"VIP Premium ({ru_names[period]})",
        description=f"Активация VIP-доступа на {ru_names[period]} за Telegram Stars.",
        payload=f"vip_stars_{period}",
        provider_token="", currency="XTR",
        prices=[LabeledPrice(label=f"Premium {ru_names[period]}", amount=stars_amount)]
    )

@dp.callback_query(F.data == "buy_boost_priority")
async def process_boost_priority_invoice(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer_invoice(
        title="Приоритетный поиск на 24 часа",
        description="Повышенный приоритет в очереди поиска в течение 24 часов.",
        payload="boost_priority_24h",
        provider_token="", currency="XTR",
        prices=[LabeledPrice(label="Приоритет 24ч", amount=BOOST_PRIORITY_PRICE)]
    )

@dp.callback_query(F.data == "buy_boost_karma")
async def process_boost_karma_invoice(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer_invoice(
        title="Сброс кармы до 100",
        description="Восстановление кармы до 100 единиц.",
        payload="boost_karma_100",
        provider_token="", currency="XTR",
        prices=[LabeledPrice(label="Сброс кармы", amount=BOOST_KARMA_RESET_PRICE)]
    )

@dp.callback_query(F.data == "buy_unban")
async def process_unban_invoice(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer_invoice(
        title="Мгновенная разблокировка аккаунта",
        description="Сброс штрафной кармы до базовых 100 единиц и допуск ко всем поискам.",
        payload="unban_stars",
        provider_token="", currency="XTR",
        prices=[LabeledPrice(label="Снятие блокировки", amount=UNBAN_PRICE)]
    )

@dp.callback_query(F.data.startswith("buy_reconnect_"))
async def process_reconnect_invoice(callback: CallbackQuery):
    target_id = int(callback.data.split("buy_reconnect_")[1])
    if db_get_partner(target_id) is not None:
        await callback.answer("Этот пользователь уже общается в другом чате!", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer_invoice(
        title="Вернуть последнего собеседника",
        description="Отправка запроса бывшему собеседнику на возобновление диалога.",
        payload=f"reconnect_{target_id}",
        provider_token="", currency="XTR",
        prices=[LabeledPrice(label="Возврат собеседника", amount=RECONNECT_PRICE)]
    )

@dp.callback_query(F.data.startswith("buy_aftermsg_"))
async def process_aftermsg_invoice(callback: CallbackQuery):
    target_id = int(callback.data.split("buy_aftermsg_")[1])
    await callback.answer()
    await callback.message.answer_invoice(
        title="Анонимное сообщение вдогонку",
        description="Отправить одно сообщение бывшему собеседнику после закрытия чата.",
        payload=f"aftermsg_{target_id}",
        provider_token="", currency="XTR",
        prices=[LabeledPrice(label="Сообщение после чата", amount=AFTER_MSG_PRICE)]
    )

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: Message, state: FSMContext):
    user_id = message.from_user.id
    payload = message.successful_payment.invoice_payload
    track_funnel(user_id, "paid_stars")

    if "vip_stars_" in payload:
        period = payload.split("vip_stars_")[1]
        days = {"7days": 7, "1month": 30, "6months": 180, "1year": 365}[period]
        add_vip_days(user_id, days)
        await message.answer("🎉 *VIP-статус успешно активирован!*", parse_mode="Markdown", reply_markup=get_search_menu_kb())

    elif payload == "boost_priority_24h":
        add_priority_hours(user_id, 24)
        await message.answer("⚡ *Приоритетный поиск на 24 часа активирован!*", parse_mode="Markdown", reply_markup=get_search_menu_kb())

    elif payload in ("unban_stars", "boost_karma_100"):
        update_user_db(user_id, "karma", 100)
        await message.answer("🧼 *Ваша карма восстановлена до 100!*", parse_mode="Markdown", reply_markup=get_search_menu_kb())

    elif payload.startswith("reconnect_"):
        target_id = int(payload.split("reconnect_")[1])
        await message.answer("📨 Запрос на возврат в диалог отправлен собеседнику!")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Вернуться в диалог", callback_data=f"accept_reconn_{user_id}")],
            [InlineKeyboardButton(text="❌ Отказаться", callback_data="decline_reconn")]
        ])
        try:
            await bot.send_message(target_id, "🔄 *Ваш прошлый собеседник хочет продолжить диалог!*\nПринять запрос?", parse_mode="Markdown", reply_markup=kb)
        except Exception:
            await message.answer("⚠️ Не удалось доставить запрос (пользователь заблокировал бота).")

    elif payload.startswith("aftermsg_"):
        target_id = int(payload.split("aftermsg_")[1])
        await state.update_data(after_target_id=target_id)
        await state.set_state(PostChatStates.waiting_for_after_msg)
        await message.answer("💌 Напишите текстовое сообщение, которое нужно передать бывшему собеседнику:")

@dp.callback_query(F.data.startswith("accept_reconn_"))
async def callback_accept_reconnect(callback: CallbackQuery):
    user_id = callback.from_user.id
    requester_id = int(callback.data.split("accept_reconn_")[1])

    if db_get_partner(user_id) is not None or db_get_partner(requester_id) is not None:
        await callback.answer("Один из вас уже находится в другом диалоге!", show_alert=True)
        return

    db_queue_remove(user_id)
    db_queue_remove(requester_id)
    db_set_session(user_id, requester_id)

    await callback.message.delete()
    await bot.send_message(user_id, "🎉 Диалог возобновлен! Приятного общения.", reply_markup=get_active_chat_kb())
    await bot.send_message(requester_id, "🎉 Собеседник принял запрос! Диалог возобновлен.", reply_markup=get_active_chat_kb())

@dp.callback_query(F.data == "decline_reconn")
async def callback_decline_reconnect(callback: CallbackQuery):
    await callback.message.edit_text("❌ Вы отклонили запрос на возврат в диалог.")

@dp.message(PostChatStates.waiting_for_after_msg)
async def process_after_msg_text(message: Message, state: FSMContext):
    data = await state.get_data()
    target_id = data.get("after_target_id")
    await state.clear()

    if not message.text:
        await message.answer("⚠️ Можно отправить только текстовое сообщение.")
        return

    try:
        await bot.send_message(target_id, f"💌 *Сообщение от прошлого собеседника:*\n\n_{message.text}_", parse_mode="Markdown")
        await message.answer("✅ Ваше сообщение успешно доставлено!", reply_markup=get_search_menu_kb())
    except Exception:
        await message.answer("⚠️ Не удалось доставить сообщение.", reply_markup=get_search_menu_kb())

# --- ОЦЕНКИ И «ТИХАЯ ПРОВЕРКА» ЖАЛОБ ---
@dp.callback_query(F.data.startswith("rate_"))
async def process_rating(callback: CallbackQuery):
    data_parts = callback.data.split("_")
    action, target_id = data_parts[1], int(data_parts[2])
    save_rating(callback.from_user.id, target_id, action)
    change_karma(target_id, 1 if action == "like" else -1)
    await callback.answer("Оценка учтена!")
    try:
        await callback.message.edit_text(text=callback.message.text + f"\n\n✅ *Вы поставили: {'Лайк 👍' if action == 'like' else 'Дизлайк 👎'}*", parse_mode="Markdown", reply_markup=None)
    except TelegramBadRequest:
        pass

@dp.callback_query(F.data.startswith("report_"))
async def process_reporting(callback: CallbackQuery):
    data_parts = callback.data.split("_")
    reason, target_id = data_parts[1], int(data_parts[2])
    reporter_id = callback.from_user.id
    penalty = {"spam": -10, "nsfw": -15, "minor": -25, "other": -5}[reason]
    change_karma(target_id, penalty)
    increment_reports(target_id)

    t_res = get_user_db(target_id)
    recent_msgs = db_get_recent_messages(reporter_id, target_id, limit=10)
    transcript = "\n".join(
        [f"{'Жалобщик' if s == reporter_id else 'Нарушитель'}: {txt}" for s, txt in recent_msgs]
    ) or "(нет сохранённых текстовых сообщений)"

    mod_kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔨 Бан (карма 0)", callback_data=f"mod_ban_{target_id}"),
            InlineKeyboardButton(text="📉 -15 кармы", callback_data=f"mod_karma15_{target_id}"),
            InlineKeyboardButton(text="🕊 Отклонить", callback_data=f"mod_dismiss_{target_id}")
        ]
    ])
    try:
        await bot.send_message(
            ADMIN_ID,
            f"🛡 *Тихая проверка жалобы*\n"
            f"• Нарушитель ID: `{target_id}` | Карма: *{t_res[5]}* | VIP: *{t_res[3]}* | Жалоб: *{t_res[14]}*\n"
            f"• Причина: *{reason}* (автоштраф `{penalty}`)\n\n"
            f"📜 *Последние сообщения диалога:*\n```\n{transcript}\n```",
            parse_mode="Markdown",
            reply_markup=mod_kb
        )
    except Exception:
        pass

    await callback.answer("Жалоба отправлена!", show_alert=True)
    try:
        await callback.message.edit_text(text=callback.message.text + "\n\n✅ *Отправлена жалоба на собеседника.*", parse_mode="Markdown", reply_markup=None)
    except TelegramBadRequest:
        pass

# --- ИНТЕРЕСЫ И ТЕГИ ---
def build_interests_keyboard(user_interests_str):
    active_set = set(user_interests_str.split(",")) if user_interests_str else set()
    buttons = []
    for i in range(0, len(INTERESTS_LIST), 2):
        row = []
        for j in range(2):
            if i + j < len(INTERESTS_LIST):
                item = INTERESTS_LIST[i + j]
                row.append(InlineKeyboardButton(text=f"✅ {item}" if item in active_set else item, callback_data=f"tag_toggle_{item}"))
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="❌ Сбросить", callback_data="tag_reset")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.message(F.text == BTN_INTERESTS)
@dp.message(Command("interests"))
async def cmd_interests(message: Message):
    interests = get_user_db(message.from_user.id)[2]
    await message.answer("Выберите ваши интересы для точного поиска:", reply_markup=build_interests_keyboard(interests))

@dp.callback_query(F.data.startswith("tag_toggle_"))
async def callback_tag_toggle(callback: CallbackQuery):
    item = callback.data.split("tag_toggle_")[1]
    interests = get_user_db(callback.from_user.id)[2]
    active_set = set(interests.split(",")) if interests else set()
    if item in active_set:
        active_set.remove(item)
    else:
        active_set.add(item)
    update_user_db(callback.from_user.id, "interests", ",".join(filter(None, active_set)))
    track_funnel(callback.from_user.id, "profile_edit")
    try:
        await callback.message.edit_reply_markup(reply_markup=build_interests_keyboard(",".join(filter(None, active_set))))
    except TelegramBadRequest:
        pass
    await callback.answer()

@dp.callback_query(F.data == "tag_reset")
async def callback_tag_reset(callback: CallbackQuery):
    update_user_db(callback.from_user.id, "interests", "")
    try:
        await callback.message.edit_reply_markup(reply_markup=build_interests_keyboard(""))
    except TelegramBadRequest:
        pass
    await callback.answer("Сброшено")

# --- ЧАТ-РОУТЕР ---
@dp.message()
async def chat_router(message: Message):
    user_id = message.from_user.id

    if message.text and message.text.startswith("/"):
        return

    # 0. Чат с ИИ
    if user_id in ai_chats:
        if not message.text:
            await message.answer("🤖 В чате с ИИ пока поддерживаются текстовые сообщения.")
            return
        style = get_user_db(user_id)[13]
        reply = await ask_groq_ai(style, message.text)
        await message.answer(reply)
        return

    # 1. Групповая комната на троих
    if user_id in group_rooms:
        room_data = group_rooms[user_id]
        sender_name = room_data["names"][user_id]
        for m_id in room_data["members"]:
            if m_id == user_id:
                continue
            try:
                if message.text:
                    await bot.send_message(m_id, f"*{sender_name}:* {message.text}", parse_mode="Markdown")
                else:
                    await bot.send_message(m_id, f"*{sender_name}* отправил(а) медиа:", parse_mode="Markdown")
                    await message.send_copy(chat_id=m_id)
            except Exception:
                pass
        return

    # 2. Обычный диалог 1 на 1
    partner_id = db_get_partner(user_id)
    if partner_id is None:
        await message.answer("Вы не находитесь в чате. Нажмите кнопку поиска.", reply_markup=get_search_menu_kb())
        return

    try:
        await message.send_copy(chat_id=partner_id)
        db_log_message(user_id, partner_id, message.text or "[медиа]")
    except Exception:
        await message.answer("⚠️ Сообщение не доставлено. Возможно, собеседник вышел.")

# --- ВЕБ-СЕРВЕР ДЛЯ АНТИ-СНА НА RENDER ---
async def health_handler(request: web.Request) -> web.Response:
    return web.Response(text="OK", status=200)

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "10000"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info("HTTP keep-alive сервер запущен на порту %s", port)

# --- ЗАПУСК ---
async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    await start_web_server()

    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить бота"),
        BotCommand(command="profile", description="Мой профиль"),
        BotCommand(command="interests", description="Настройка интересов"),
        BotCommand(command="promo", description="Активировать промокод"),
        BotCommand(command="link", description="Реферальная ссылка"),
        BotCommand(command="settings", description="Настройки профиля"),
        BotCommand(command="rules", description="Правила чата"),
        BotCommand(command="myid", description="Мой Telegram ID"),
        BotCommand(command="help", description="Помощь по командам"),
        BotCommand(command="stop", description="Остановить поиск / диалог")
    ])

    print("Бот успешно запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
