
"""Welcome notifier bot — aiogram 3 + SQLite. Needs env: BOT_TOKEN, DEV_ID"""
import asyncio
import html
import logging
import os
import random
import sqlite3
import time

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import (
    Command,
    CommandStart,
    ChatMemberUpdatedFilter,
    JOIN_TRANSITION,
)
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestChat,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

TOKEN = os.environ["BOT_TOKEN"]
DEV_ID = int(os.environ["DEV_ID"])

PV = F.chat.type == "private"
dp = Dispatcher()
state: dict[int, tuple] = {}

DEFAULTS = [
    "أهلاً وسهلاً {name} 🌸",
    "نورت المجموعة يا {name} ✨",
    "هلا بيك {name} بين أهلك 🤍",
    "وصل {name}، حياك الله 👋",
    "منور {name}، نتمنالك وقت حلو 🌷",
]

db = sqlite3.connect(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "welcome.db")
)

db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS links(main INTEGER PRIMARY KEY, owner INTEGER, dest INTEGER, title TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS welcomes(id INTEGER PRIMARY KEY, text TEXT);
CREATE TABLE IF NOT EXISTS channels(username TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS joins(ts INTEGER);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
""")


def q(sql, *args):
    with db:
        return db.execute(sql, args).fetchall()


if not q("SELECT 1 FROM settings WHERE k='seeded'"):
    for t in DEFAULTS:
        q("INSERT INTO welcomes(text) VALUES(?)", t)
    q("INSERT INTO settings VALUES('seeded','1')")


def enabled():
    r = q("SELECT v FROM settings WHERE k='on'")
    return not r or r[0][0] == "1"


def kb(*rows):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t, callback_data=d) for t, d in row]
            for row in rows
        ]
    )


def home_kb(uid):
    rows = [
        [("➕ ربط مجموعة", "link")],
        [("📋 مجموعاتي", "mine")],
    ]

    if uid == DEV_ID:
        rows.append([("🛠 لوحة المطور", "dev")])

    return kb(*rows)


def dev_kb():
    return kb(
        [("✅ البوت مفعل" if enabled() else "⛔️ البوت معطل", "d:power")],
        [("➕ إضافة ترحيب", "d:addw"), ("📜 الترحيبات", "d:w:0")],
        [("📢 الاشتراك الإجباري", "d:ch"), ("👥 كل المجموعات", "d:groups")],
        [("📊 الإحصائيات", "d:stats"), ("📣 إذاعة", "d:cast")],
        [("🔙 رجوع", "home")],
    )


def picker(rid, label, extra=()):
    rows = [
        [
            KeyboardButton(
                text=label,
                request_chat=KeyboardButtonRequestChat(
                    request_id=rid,
                    chat_is_channel=False,
                ),
            )
        ]
    ]

    rows += [[KeyboardButton(text=t)] for t in extra]
    rows.append([KeyboardButton(text="إلغاء")])

    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
    )


async def is_admin(bot, chat, user):
    try:
        return (
            await bot.get_chat_member(chat, user)
        ).status in ("creator", "administrator")
    except Exception:
        return False


async def missing_channels(bot, uid):
    out = []

    if uid == DEV_ID:
        return out

    for (ch,) in q("SELECT username FROM channels"):
        try:
            if (
                await bot.get_chat_member(ch, uid)
            ).status in ("left", "kicked"):
                out.append(ch)
        except Exception as e:
            logging.warning("channel %s: %s", ch, e)

    return out


async def allowed(bot, uid):
    q("INSERT OR IGNORE INTO users VALUES(?)", uid)

    miss = await missing_channels(bot, uid)

    if miss:
        await bot.send_message(
            uid,
            "اشترك أولاً ثم أرسل /start\n" + "\n".join(miss),
        )
        return False

    if not enabled() and uid != DEV_ID:
        await bot.send_message(uid, "البوت متوقف حالياً.")
        return False

    return True


async def save_link(m: Message, bot: Bot, main: int, dest: int):
    chat = await bot.get_chat(main)

    q(
        "INSERT OR REPLACE INTO links VALUES(?,?,?,?,1)",
        main,
        m.from_user.id,
        dest,
        chat.title,
    )

    state.pop(m.from_user.id, None)

    await m.answer(
        "✅ تم الربط.",
        reply_markup=ReplyKeyboardRemove(),
    )

    await m.answer(
        "القائمة:",
        reply_markup=home_kb(m.from_user.id),
    )


@dp.message(PV, CommandStart())
@dp.message(PV, Command("cancel"))
@dp.message(PV, F.text == "إلغاء")
async def start(m: Message, bot: Bot):
    state.pop(m.from_user.id, None)

    if await allowed(bot, m.from_user.id):
        await m.answer(
            "أهلاً 👋",
            reply_markup=ReplyKeyboardRemove(),
        )

        await m.answer(
            "أضف البوت مشرفاً بمجموعتك الأساسية ثم اضغط «ربط مجموعة».",
            reply_markup=home_kb(m.from_user.id),
        )


@dp.message(PV, F.chat_shared)
async def shared(m: Message, bot: Bot):
    uid = m.from_user.id
    cid = m.chat_shared.chat_id

    if not await allowed(bot, uid):
        return

    if not await is_admin(bot, cid, uid):
        return await m.answer(
            "لازم تكون مشرف بالمجموعة، والبوت مضاف إلها."
        )

    if m.chat_shared.request_id == 1:
        if not await is_admin(bot, cid, bot.id):
            return await m.answer(
                "ارفع البوت مشرف بالمجموعة الأساسية وبعدها اخترها من جديد."
            )

        state[uid] = ("dest", cid)

        return await m.answer(
            "وين أدز الإشعارات؟",
            reply_markup=picker(
                2,
                "👮 اختيار مجموعة الإدارة",
                ["📩 إلي بالخاص"],
            ),
        )

    st = state.get(uid)

    if not st or st[0] != "dest":
        return await m.answer(
            "ابدأ الربط من جديد: /start"
        )

    if cid == st[1]:
        return await m.answer(
            "اختار مجموعة غير الأساسية."
        )

    try:
        await bot.send_message(
            cid,
            "✅ هذه مجموعة استلام إشعارات الأعضاء الجدد.",
        )
    except Exception:
        return await m.answer(
            "ما أكدر أرسل هناك، أضف البوت للمجموعة أولاً."
        )

    await save_link(m, bot, st[1], cid)


@dp.message(PV)
async def text_input(m: Message, bot: Bot):
    uid = m.from_user.id

    if not await allowed(bot, uid):
        return

    st = state.get(uid)

    if st and st[0] == "dest" and m.text == "📩 إلي بالخاص":
        return await save_link(m, bot, st[1], uid)

    if not st or uid != DEV_ID:
        return await m.answer(
            "القائمة:",
            reply_markup=home_kb(uid),
        )

    if st[0] == "addw" and m.text:
        lines = [
            x.strip()[:500]
            for x in m.text.splitlines()
            if x.strip()
        ]

        for t in lines:
            q("INSERT INTO welcomes(text) VALUES(?)", t)

        await m.answer(
            f"✅ انضاف {len(lines)}",
            reply_markup=dev_kb(),
        )

    elif st[0] == "addch" and m.text:
        ch = "@" + m.text.strip().split("/")[-1].lstrip("@")

        if not await is_admin(bot, ch, bot.id):
            return await m.answer(
                "ارفع البوت مشرف بالقناة أولاً ثم أرسل اليوزر."
            )

        q(
            "INSERT OR IGNORE INTO channels VALUES(?)",
            ch,
        )

        await m.answer(
            "✅ انضافت القناة",
            reply_markup=dev_kb(),
        )

    elif st[0] == "cast":
        ok = 0

        for (u,) in q("SELECT id FROM users"):
            try:
                await m.copy_to(u)
                ok += 1
            except Exception:
                pass

            await asyncio.sleep(0.05)

        await m.answer(
            f"📣 وصلت إلى {ok}",
            reply_markup=dev_kb(),
        )

    state.pop(uid, None)


def groups_view(uid, everyone=False):
    rows = q(
        "SELECT main,title,active FROM links"
        + ("" if everyone else " WHERE owner=?"),
        *(() if everyone else (uid,)),
    )

    scope = "a" if everyone else "m"

    btns = [
        [
            (f"{'🟢' if a else '🔴'} {t[:30]}", f"t:{scope}:{i}"),
            ("🗑", f"x:{scope}:{i}"),
        ]
        for i, t, a in rows[-40:]
    ]

    btns.append([
        ("🔙 رجوع", "dev" if everyone else "home")
    ])

    return (
        "المجموعات (اضغط للتفعيل/التعطيل):"
        if rows else "ماكو مجموعات.",
        kb(*btns),
    )


def welcomes_view(page):
    rows = q("SELECT id,text FROM welcomes ORDER BY id")

    page = max(
        0,
        min(page, (len(rows) - 1) // 8),
    )

    part = rows[page * 8:page * 8 + 8]

    text = "\n\n".join(
        f"{page * 8 + n}. {html.escape(t)}"
        for n, (_, t) in enumerate(part, 1)
    )

    btns = [
        [(f"🗑 {page * 8 + n}", f"d:delw:{i}:{page}")]
        for n, (i, _) in enumerate(part, 1)
    ]

    btns.append([
        ("⬅️", f"d:w:{page - 1}"),
        ("➡️", f"d:w:{page + 1}"),
    ])

    btns.append([
        ("🔙 رجوع", "dev")
    ])

    return (
        text[:4000] or "ماكو ترحيبات، راح يُستخدم ترحيب افتراضي.",
        kb(*btns),
    )


def channels_view():
    btns = [
        [(f"🗑 {c}", f"d:delch:{c}")]
        for (c,) in q("SELECT username FROM channels")
    ]

    btns += [
        [("➕ إضافة قناة", "d:addch")],
        [("🔙 رجوع", "dev")],
    ]

    return "قنوات الاشتراك الإجباري:", kb(*btns)


async def show(cq: CallbackQuery, text, markup):
    try:
        await cq.message.edit_text(
            text,
            reply_markup=markup,
        )
    except Exception as e:
        logging.info("edit: %s", e)


@dp.callback_query(F.message.chat.type == "private")
async def buttons(cq: CallbackQuery, bot: Bot):
    uid = cq.from_user.id
    p = cq.data.split(":")

    await cq.answer()

    if not await allowed(bot, uid):
        return

    if p[0] == "home":
        state.pop(uid, None)
        await show(cq, "القائمة:", home_kb(uid))

    elif p[0] == "link":
        await cq.message.answer(
            "اختار المجموعة الأساسية:",
            reply_markup=picker(1, "👥 اختيار المجموعة"),
        )

    elif p[0] == "mine":
        await show(cq, *groups_view(uid))

    elif p[0] in ("t", "x"):
        main = int(p[2])

        row = q(
            "SELECT owner FROM links WHERE main=?",
            main,
        )

        if not row or uid not in (row[0][0], DEV_ID):
            return

        if p[0] == "t":
            q(
                "UPDATE links SET active=1-active WHERE main=?",
                main,
            )
        else:
            q(
                "DELETE FROM links WHERE main=?",
                main,
            )

        await show(
            cq,
            *groups_view(uid, p[1] == "a" and uid == DEV_ID),
        )

    elif uid != DEV_ID:
        return

    elif p[0] == "dev":
        state.pop(uid, None)
        await show(cq, "🛠 لوحة المطور", dev_kb())

    elif p[1] == "power":
        q(
            "INSERT OR REPLACE INTO settings VALUES('on',?)",
            "0" if enabled() else "1",
        )

        await show(cq, "🛠 لوحة المطور", dev_kb())

    elif p[1] in ("addw", "addch", "cast"):
        state[uid] = (p[1],)

        ask = {
            "addw": "أرسل ترحيب واحد، أو لستة (كل سطر ترحيب). {name} = اسم العضو أو يوزره.",
            "addch": "أرسل يوزر القناة (البوت مشرف بيها).",
            "cast": "أرسل رسالة الإذاعة.",
        }[p[1]]

        await cq.message.answer(
            ask + "\nللإلغاء /cancel"
        )

    elif p[1] == "w":
        await show(
            cq,
            *welcomes_view(int(p[2])),
        )

    elif p[1] == "delw":
        q(
            "DELETE FROM welcomes WHERE id=?",
            int(p[2]),
        )

        await show(
            cq,
            *welcomes_view(int(p[3])),
        )

    elif p[1] == "ch":
        await show(
            cq,
            *channels_view(),
        )

    elif p[1] == "delch":
        q(
            "DELETE FROM channels WHERE username=?",
            p[2],
        )

        await show(
            cq,
            *channels_view(),
        )

    elif p[1] == "groups":
        await show(
            cq,
            *groups_view(uid, True),
        )

    elif p[1] == "stats":

        def n(sql, *a):
            return q(sql, *a)[0][0]

        await show(
            cq,
            f"📊 الإحصائيات\n\nالمستخدمين: {n('SELECT COUNT(*) FROM users')}\n"
            f"المجموعات: {n('SELECT COUNT(*) FROM links')}\n"
            f"المفعلة: {n('SELECT COUNT(*) FROM links WHERE active=1')}\n"
            f"الترحيبات: {n('SELECT COUNT(*) FROM welcomes')}\n"
            f"كل الدخول: {n('SELECT COUNT(*) FROM joins')}\n"
            f"آخر 24 ساعة: {n('SELECT COUNT(*) FROM joins WHERE ts>?', int(time.time()) - 86400)}",
            dev_kb(),
        )


@dp.chat_member(ChatMemberUpdatedFilter(JOIN_TRANSITION))
async def joined(e: ChatMemberUpdated, bot: Bot):
    user = e.new_chat_member.user

    row = q(
        "SELECT owner,dest FROM links WHERE main=? AND active=1",
        e.chat.id,
    )

    if user.is_bot or not row or not enabled():
        return

    owner, dest = row[0]

    if dest == owner and not await is_admin(bot, e.chat.id, owner):
        return

    # اختيار الاسم الظاهر حسب وجود اليوزر
    if user.username:
        display_name = "@" + user.username
    else:
        display_name = user.full_name

    # اختيار رسالة الترحيب
    texts = q("SELECT text FROM welcomes")

    welcome_template = (
        random.choice(texts)[0] if texts else DEFAULTS[0]
    )

    # استبدال {name} باليوزر أو الاسم الحقيقي
    display_name = html.escape(display_name)

    welcome = html.escape(welcome_template).replace(
        "{name}",
        display_name,
    )

    # إذا الترحيب المضاف لا يحتوي على {name}
    if "{name}" not in welcome_template:
        welcome += "\n\n" + display_name

    q(
        "INSERT INTO joins VALUES(?)",
        int(time.time()),
    )

    try:
        await bot.send_message(dest, welcome)

    except Exception as ex:
        logging.warning(
            "send to %s failed: %s",
            dest,
            ex,
        )


async def main():
    logging.basicConfig(level=logging.INFO)

    bot = Bot(
        TOKEN,
        default=DefaultBotProperties(parse_mode="HTML"),
    )

    try:
        await bot.set_my_short_description(
            "Get a warm welcome alert for every new member of your group."
        )

        await bot.set_my_description(
            "Welcome Notifier: when someone joins your group, I send a random welcome "
            "with their username to your admin group or private chat. I stay silent in the main group."
        )

    except Exception as e:
        logging.warning("description: %s", e)

    await dp.start_polling(
        bot,
        allowed_updates=dp.resolve_used_update_types(),
    )


if __name__ == "__main__":
    asyncio.run(main())
