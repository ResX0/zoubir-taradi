import importlib
import importlib.util
import json
import os
import time
import re
import logging
import threading
from collections import defaultdict
from datetime import datetime, timedelta
from flask import Flask  


flask_app = Flask(__name__)

@flask_app.route("/")
def home():
    return "Bot is alive"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

if importlib.util.find_spec("telegram") is None:
    raise RuntimeError("Missing dependency: pip install python-telegram-bot")

_telegram = importlib.import_module("telegram")
Update = _telegram.Update
InlineKeyboardButton = _telegram.InlineKeyboardButton
InlineKeyboardMarkup = _telegram.InlineKeyboardMarkup
ReplyKeyboardMarkup = _telegram.ReplyKeyboardMarkup
KeyboardButton = _telegram.KeyboardButton

_ext = importlib.import_module("telegram.ext")
ApplicationBuilder = _ext.ApplicationBuilder
CommandHandler = _ext.CommandHandler
CallbackQueryHandler = _ext.CallbackQueryHandler
MessageHandler = _ext.MessageHandler
filters = _ext.filters
ContextTypes = _ext.ContextTypes


def load_env():
    env_path = ".env"
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, val = line.partition("=")
                    os.environ.setdefault(key.strip(), val.strip())

load_env()

TOKEN              = os.environ.get("BOT_TOKEN", "")
ADMIN_IDS          = [int(x) for x in os.environ.get("ADMIN_IDS", os.environ.get("ADMIN_ID", "0")).split(",") if x.strip()]
ADMIN_ID           = ADMIN_IDS[0] if ADMIN_IDS else 0
ORDERS_RECEIVER_ID = int(os.environ.get("ORDERS_RECEIVER_ID", "0"))
GROUP_CHAT_ID      = int(os.environ.get("GROUP_CHAT_ID", "0"))

if not TOKEN:
    raise RuntimeError("❌ BOT_TOKEN غير موجود! أضفه في ملف .env")
if not ADMIN_IDS:
    raise RuntimeError("❌ ADMIN_IDS غير موجود! أضفه في ملف .env")

DATA_FILE       = "products_data.json"
USERS_FILE      = "users_data.json"
ORDERS_FILE     = "orders_data.json"
OFFERS_FILE     = "offers_data.json"
ORDERS_GROUP_ID = GROUP_CHAT_ID

RATE_LIMIT_MESSAGES = 20
RATE_LIMIT_WINDOW   = 60
BANNED_USERS_FILE   = "banned_users.json"

_rate_data: dict[int, list] = defaultdict(list)

def load_banned():
    if os.path.exists(BANNED_USERS_FILE):
        with open(BANNED_USERS_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def save_banned(banned: set):
    with open(BANNED_USERS_FILE, "w", encoding="utf-8") as f:
        json.dump(list(banned), f)

_banned_users: set = load_banned()

def is_rate_limited(uid: int) -> bool:
    now = time.time()
    _rate_data[uid] = [t for t in _rate_data[uid] if now - t < RATE_LIMIT_WINDOW]
    _rate_data[uid].append(now)
    if len(_rate_data[uid]) > RATE_LIMIT_MESSAGES:
        logger.warning(f"🚨 Rate limit: {uid}")
        return True
    return False

def is_banned(uid: int) -> bool:
    return uid in _banned_users

def ban_user(uid: int):
    _banned_users.add(uid)
    save_banned(_banned_users)
    logger.warning(f"🔨 تم حظر: {uid}")

def unban_user(uid: int):
    _banned_users.discard(uid)
    save_banned(_banned_users)
    logger.info(f"✅ رُفع الحظر عن: {uid}")

MAX_TEXT_LENGTH = 200

def sanitize_text(text: str, max_len: int = MAX_TEXT_LENGTH) -> str:
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
    return text[:max_len].strip()

def is_valid_phone(phone: str) -> bool:
    cleaned = re.sub(r'[\s\-\+]', '', phone)
    return bool(re.match(r'^(0[5-7]\d{8}|213[5-7]\d{8})$', cleaned))

def is_valid_quantity(qty: str) -> bool:
    try:
        n = int(re.sub(r'\D', '', qty))
        return 1 <= n <= 10000
    except Exception:
        return False

def is_safe_url(url: str) -> bool:
    return bool(re.match(r'^https?://', url.strip()))


def msg_welcome(first_name: str) -> str:
    name = sanitize_text(first_name or "بك", 30)
    return (
        "🏬 *عالم إكسسوارات الهاتف بالجملة*\n"
        "━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"مرحباً *{name}* 👋\n\n"
        "يسعدنا انضمامك إلى متجرنا المتخصص\n"
        "في أحدث إكسسوارات الهواتف الذكية\n\n"
        "✨ ماذا نقدم لك:\n"
        "▸ تشكيلة واسعة وعصرية\n"
        "▸ أسعار مناسبة لأصحاب التجارة\n"
        "▸ جودة عالية بأسعار مدروسة\n"
        "▸ توصيل سريع لجميع ولايات الجزائر 🇩🇿\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━\n"
        "👇 اختر القسم الذي يناسبك"
    )

def msg_welcome_admin(first_name: str) -> str:
    name = sanitize_text(first_name or "أدمن", 30)
    return (
        "⚙️ *لوحة التحكم*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"مرحباً *{name}* 👑\n\n"
        "استخدم لوحة الأدمن للتحكم الكامل\n"
        "في المنتجات، الطلبات، والمستخدمين"
    )

def msg_category(icon: str, cat_name: str, count: int) -> str:
    return (
        f"{icon} *{cat_name}*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"📦 {count} منتج متاح\n\n"
        "اختر المنتج الذي يناسبك 👇"
    )

def msg_product(prod: dict) -> str:
    return (
        f"📦 *{prod['name']}*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"📝 {prod['description']}\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        f"💰  السعر:          *{prod['price']}*\n"
        f"📦 أقل كمية:  *{prod['min_qty']}*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        "✅ جودة مضمونة  •  🚚 توصيل لكل الولايات"
    )

STEP_ICONS = {1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣"}

def msg_order_step(step_num: int, step_total: int, prompt: str, subtitle: str = "") -> str:
    icon = STEP_ICONS.get(step_num, "▸")
    progress = "●" * step_num + "○" * (step_total - step_num)
    sub = f"\n_{subtitle}_\n" if subtitle else "\n"
    return (
        f"📝 *طلب جديد*  —  الخطوة {step_num}/{step_total}\n"
        f"`{progress}`\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        f"{sub}"
        f"{icon} {prompt}"
    )

def msg_order_confirm_customer(order_id: str, items_txt: str, sess: dict) -> str:
    return (
        "✅ *تم استلام طلبك بنجاح!*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"🔖  رقم الطلب:  `{order_id}`\n\n"
        f"🛒 *المنتجات:*\n{items_txt}\n"
        f"📦  الكمية:     {sess.get('quantity', '—')}\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "📍 *ما يحدث بعد ذلك:*\n\n"
        "  1️⃣  مراجعة طلبك فوراً\n"
        "  2️⃣  التواصل معك خلال ساعة\n"
        "  3️⃣  تأكيد التفاصيل والسعر\n"
        "  4️⃣  الشحن والتوصيل 🚚\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "شكراً لثقتك بنا 🌟"
    )

def msg_order_admin(order_id: str, sess: dict, items_txt: str, uname: str, uid: int) -> str:
    now = datetime.now().strftime("%Y-%m-%d  %H:%M")
    return (
        "🔔 *طلب جديد*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"🔖  رقم الطلب:   `{order_id}`\n"
        f"🕐  الوقت:        {now}\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "👤 *معلومات العميل*\n\n"
        f"  🧑  الاسم:      *{sess.get('cust_name', '—')}*\n"
        f"  🗺️  الولاية:    {sess.get('wilaya', '—')}\n"
        f"  📱  الهاتف:     `{sess.get('phone', '—')}`\n"
        f"  🆔  ID:          `{uid}`\n"
        f"  👤  يوزر:        @{uname}\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "🛒 *تفاصيل الطلب*\n\n"
        f"{items_txt}"
        f"📦  الكمية:      {sess.get('quantity', '—')}\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "⏳  الحالة:  *قيد المراجعة*"
    )

def msg_order_summary(items_txt: str, sess: dict) -> str:
    return (
        "📋 *مراجعة الطلب*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        "🛒 *المنتجات:*\n"
        f"{items_txt}\n"
        f"📦  الكمية:    *{sess.get('quantity', '—')}*\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "👤 *معلوماتك:*\n\n"
        f"  🧑  {sess.get('cust_name', '—')}\n"
        f"  🗺️  {sess.get('wilaya', '—')}\n"
        f"  📱  {sess.get('phone', '—')}\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        "هل المعلومات صحيحة؟"
    )

def msg_cart(cart: list) -> tuple[str, int]:
    total = 0
    lines = ""
    for i, item in enumerate(cart, 1):
        price_n = int("".join(filter(str.isdigit, item["price"])))
        sub     = price_n * item["qty"]
        total  += sub
        lines  += (
            f"  {i}. *{item['name']}*\n"
            f"      {item['price']} × {item['qty']} = *{sub:,} دج*\n\n"
        )
    txt = (
        "🛒 *سلة المشتريات*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"{lines}"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        f"💰  الإجمالي:  *{total:,} دج*"
    )
    return txt, total


CONTACT_MSG = (
    "📞 *تواصل معنا — زبير*\n"
    "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
    "📱  الهاتف:  \u200E+213 550 66 53 66\n"
    "💬  واتساب:  \u200E+213 550 66 53 66\n"
    "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
    "🕐 *أيام العمل:*\n\n"
    "  السبت — الجمعة\n"
    "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
    "🏪 *تجارة الجملة للإكسسوارات — Zoubir Taradi*"
)

def msg_admin_home(cats_count: int, prods_count: int, subs_count: int, banned_count: int) -> str:
    now = datetime.now().strftime("%Y-%m-%d  %H:%M")
    return (
        "⚙️ *لوحة التحكم*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        "📊 *إحصائيات سريعة:*\n\n"
        f"  📂  الأقسام:       *{cats_count}*\n"
        f"  📦  المنتجات:      *{prods_count}*\n"
        f"  👥  المشتركون:     *{subs_count}*\n"
        f"  🔨  المحظورون:    *{banned_count}*\n\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        f"🕐 _آخر تحديث:  {now}_\n\n"
        "اختر العملية التي تريد تنفيذها 👇"
    )

def msg_broadcast_sent(subs_count: int) -> str:
    return (
        f"📢 *إشعار جماعي*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"👥 سيُرسل هذا الإشعار إلى *{subs_count}* مشترك\n\n"
        "أرسل الآن:\n"
        "  📝 *نص* — رسالة نصية عادية\n"
        "  🖼️ *صورة* — مع تعليق أو بدون\n"
    )

def msg_broadcast_wrapper(text: str) -> str:
    return (
        "📢 *إشعار من المتجر*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"{text}"
    )

def msg_order_confirmed_customer(order_id: str) -> str:
    return (
        "✅ *تم تأكيد طلبك!*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"🔖  رقم الطلب:  `{order_id}`\n\n"
        "سيتواصل معك فريقنا قريباً\n"
        "لترتيب التفاصيل والشحن 🚚"
    )

def msg_order_cancelled_customer(order_id: str) -> str:
    return (
        "❌ *تم إلغاء طلبك*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"🔖  رقم الطلب:  `{order_id}`\n\n"
        "للاستفسار يمكنك التواصل معنا 📞"
    )

MSG_RATE_LIMIT = (
    "⏳ *تباطأ قليلاً!*\n\n"
    "أرسلت رسائل كثيرة في وقت قصير\n"
    "انتظر دقيقة ثم حاول مجدداً"
)
MSG_NO_PERMISSION  = "🔒 *ليس لديك صلاحية للوصول إلى هذا القسم*"
MSG_ORDER_EXPIRED  = "⚠️ *انتهت صلاحية الطلب*\n\nابدأ طلباً جديداً من الكتالوج"
MSG_PHONE_INVALID  = "📱 *رقم الهاتف غير صحيح*\n\nأدخل رقماً جزائرياً صحيحاً\n_مثال:  0555 123 456_"
MSG_QTY_INVALID    = "📦 *كمية غير صحيحة*\n\nأدخل رقماً بين 1 و 10,000"
MSG_URL_INVALID    = "🔗 *رابط غير صحيح*\n\nأرسل رابطاً يبدأ بـ https://\nأو أرسل الصورة مباشرة"
MSG_CART_FULL      = "🛒 السلة ممتلئة — الحد الأقصى 20 منتج"
MSG_QTY_MAX        = "📦 الحد الأقصى للكمية هو 999"
MSG_CANCELLED      = "↩️ *تم الإلغاء*\n\nيمكنك العودة للتسوق في أي وقت"


async def smart_edit(message, text, reply_markup=None, parse_mode="Markdown"):
    try:
        if message.photo or message.caption is not None:
            try:
                await message.delete()
            except Exception:
                pass
            await message.chat.send_message(text, reply_markup=reply_markup, parse_mode=parse_mode)
        else:
            await message.edit_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception as e:
        if "Message is not modified" in str(e):
            return
        try:
            await message.chat.send_message(text, reply_markup=reply_markup, parse_mode=parse_mode)
        except Exception:
            pass

from database import (
    load_data, save_data,
    load_users, save_users, save_user_info,
    load_orders, save_orders, create_order, update_order_status,
    load_offers, save_offers,
    load_banned, save_banned,
)

# def load_data():
#     pass
#     if os.path.exists(DATA_FILE):

# def save_data(data):
#     tmp = DATA_FILE + ".tmp"
#     with open(tmp, "w", encoding="utf-8") as f:
#         json.dump(data, f, ensure_ascii=False, indent=2)
#     os.replace(tmp, DATA_FILE)

# def load_users():
#     if os.path.exists(USERS_FILE):
#         with open(USERS_FILE, "r", encoding="utf-8") as f:
#             return json.load(f)
#     return {}

# def save_users(users):
#     tmp = USERS_FILE + ".tmp"
#     with open(tmp, "w", encoding="utf-8") as f:
#         json.dump(users, f, ensure_ascii=False, indent=2)
#     os.replace(tmp, USERS_FILE)

# def save_user_info(user_id, user_obj, context=None):
#     users = load_users()
#     uid_str = str(user_id)
    
#     subscribers.add(int(user_id))  # ✅ دائماً أضفه للذاكرة
    
#     if uid_str not in users:
#         users[uid_str] = {
#             "id": int(user_id),
#             "first_name": sanitize_text(user_obj.first_name or "—", 50),
#             "last_name":  sanitize_text(user_obj.last_name or "", 50),
#             "username":   sanitize_text(user_obj.username or "—", 50),
#             "joined_date": datetime.now().strftime("%Y-%m-%d %H:%M"),
#             "total_orders": 0,
#             "last_active":  datetime.now().strftime("%Y-%m-%d %H:%M"),
#         }
#         logger.info(f"👤 مستخدم جديد محفوظ: {user_id}")
#     else:
#         users[uid_str]["last_active"] = datetime.now().strftime("%Y-%m-%d %H:%M")
#         users[uid_str]["first_name"]  = sanitize_text(user_obj.first_name or users[uid_str].get("first_name","—"), 50)
#         users[uid_str]["username"]    = sanitize_text(user_obj.username or users[uid_str].get("username","—"), 50)
#         users[uid_str]["id"]          = int(user_id)
    
#     save_users(users)

# def load_orders():
#     if os.path.exists(ORDERS_FILE):
#         with open(ORDERS_FILE, "r", encoding="utf-8") as f:
#             return json.load(f)
#     return {}

# def save_orders(orders):
#     tmp = ORDERS_FILE + ".tmp"
#     with open(tmp, "w", encoding="utf-8") as f:
#         json.dump(orders, f, ensure_ascii=False, indent=2)
#     os.replace(tmp, ORDERS_FILE)

# def create_order(user_id, user_name, sess):
#     import random
#     order_id = f"ORD-{random.randint(10000, 99999)}"
#     orders = load_orders()
#     items = (
#         [{"name": i['name'], "qty": i['qty'], "price": i['price']} for i in sess["cart_items"]]
#         if sess.get("mode") == "order_cart"
#         else [{"name": sess.get('product_name','—'), "qty": 1, "price": sess.get('product_price','—')}]
#     )
#     orders[order_id] = {
#         "id": order_id,
#         "user_id": user_id,
#         "user_name": user_name,
#         "customer_name": sess.get('cust_name','—'),
#         "wilaya":  sess.get('wilaya','—'),
#         "phone":   sess.get('phone','—'),
#         "items":   items,
#         "quantity": sess.get('quantity','—'),
#         "status":   "pending",
#         "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#         "confirmed_by": None,
#         "confirmed_at": None,
#     }
#     save_orders(orders)
#     return order_id

# def update_order_status(order_id, status, confirmed_by=None):
#     orders = load_orders()
#     if order_id in orders:
#         orders[order_id]["status"] = status
#         if confirmed_by:
#             orders[order_id]["confirmed_by"] = confirmed_by
#             orders[order_id]["confirmed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
#         save_orders(orders)
#         return True
#     return False

# def load_offers():
#     if os.path.exists(OFFERS_FILE):
#         with open(OFFERS_FILE, "r", encoding="utf-8") as f:
#             return json.load(f)
#     return []

# def save_offers(offers):
#     tmp = OFFERS_FILE + ".tmp"
#     with open(tmp, "w", encoding="utf-8") as f:
#         json.dump(offers, f, ensure_ascii=False, indent=2)
#     os.replace(tmp, OFFERS_FILE)


categories  = load_data()
user_data   = {}
user_carts  = {}

def _load_subscribers() -> set:
    """يقرأ كل المستخدمين من MongoDB"""
    try:
        from database import get_db
        db = get_db()
        users = db.users.find({}, {"id": 1})
        result = set(int(u["id"]) for u in users if "id" in u)
        logger.info(f"📋 تم تحميل {len(result)} مشترك من MongoDB")
        return result
    except Exception as e:
        logger.error(f"⚠️ خطأ في تحميل المشتركين: {e}")
        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                users = json.load(f)
            return set(int(uid) for uid in users.keys())
        return set()

subscribers: set = _load_subscribers()
logger.info(f"📋 تم تحميل {len(subscribers)} مشترك من الملف")

def is_admin(uid):
    return int(uid) in ADMIN_IDS


async def security_check(update: Update) -> bool:
    user = update.effective_user
    if not user:
        return False
    uid = user.id
    if is_admin(uid):
        return True
    if is_banned(uid):
        logger.info(f"🔒 محظور: {uid}")
        return False
    if is_rate_limited(uid):
        try:
            if update.message:
                await update.message.reply_text(MSG_RATE_LIMIT, parse_mode="Markdown")
        except Exception:
            pass
        return False
    return True


def kb_user():
    return ReplyKeyboardMarkup([
        [KeyboardButton("🏠 الرئيسية"),       KeyboardButton("🔥 العروض")],
        [KeyboardButton("📦 الأقسام"),         KeyboardButton("📞 تواصل معنا")],
        [KeyboardButton("🛒 سلة المشتريات"),  KeyboardButton("📋 طلباتي")],
    ], resize_keyboard=True)

def kb_admin():
    return ReplyKeyboardMarkup([
        [KeyboardButton("🏠 الرئيسية"),       KeyboardButton("⚙️ لوحة التحكم")],
        [KeyboardButton("📦 الأقسام"),         KeyboardButton("📞 تواصل معنا")],
        [KeyboardButton("🛒 سلة المشتريات"),  KeyboardButton("📢 إشعار جماعي")],
    ], resize_keyboard=True)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await security_check(update):
        return
    user    = update.effective_user
    user_id = user.id
    subscribers.add(user_id)
    save_user_info(user_id, user, context)
    logger.info(f"▶️ /start — {user_id} (@{user.username})")

    cats_kb = [[InlineKeyboardButton(n, callback_data=f"CAT:{n}")] for n in categories]
    cats_kb.append([
        InlineKeyboardButton("🔥 العروض",  callback_data="OFFERS"),
        InlineKeyboardButton("📞 تواصل",   callback_data="CONTACT"),
    ])

    await update.message.reply_text(
        msg_welcome(user.first_name or ""),
        reply_markup=InlineKeyboardMarkup(cats_kb),
        parse_mode="Markdown"
    )

    if is_admin(user_id):
        await update.message.reply_text(
            msg_welcome_admin(user.first_name or ""),
            reply_markup=kb_admin(),
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            "استخدم القائمة أدناه ⬇️",
            reply_markup=kb_user()
        )


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await security_check(update):
        return
    uid = update.effective_user.id
    if not is_admin(uid):
        logger.warning(f"⛔ غير مصرح /admin — {uid}")
        await update.message.reply_text(MSG_NO_PERMISSION, parse_mode="Markdown")
        return
    await admin_home(update.message)


async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text("الاستخدام:  /ban [user\\_id]", parse_mode="Markdown")
        return
    try:
        target = int(context.args[0])
        ban_user(target)
        await update.message.reply_text(
            f"🔨 *تم الحظر*\n\n`{target}` لن يتمكن من استخدام البوت",
            parse_mode="Markdown"
        )
    except ValueError:
        await update.message.reply_text("❌ ID غير صحيح")

async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text("الاستخدام:  /unban [user\\_id]", parse_mode="Markdown")
        return
    try:
        target = int(context.args[0])
        unban_user(target)
        await update.message.reply_text(
            f"✅ *تم رفع الحظر*\n\n`{target}` يمكنه الآن استخدام البوت",
            parse_mode="Markdown"
        )
    except ValueError:
        await update.message.reply_text("❌ ID غير صحيح")


async def show_category(query, cat_name):
    cat = categories.get(cat_name)
    if not cat:
        await query.answer("القسم غير موجود!", show_alert=True)
        return
    prods = cat["products"]
    kb = [[InlineKeyboardButton(f"▸  {p['name']}   {p['price']}", callback_data=f"PROD:{cat_name}:{i}")]
          for i, p in enumerate(prods)]
    kb.append([InlineKeyboardButton("↩️ الرئيسية", callback_data="HOME")])
    await smart_edit(
        query.message,
        msg_category(cat["icon"], cat_name, len(prods)),
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )


async def show_product(query, cat_name, prod_idx):
    global categories
    categories = load_data()
    prod = categories[cat_name]["products"][prod_idx]
    kb = [
        [InlineKeyboardButton("🛒  اطلب الآن",   callback_data=f"ORDER:{cat_name}:{prod_idx}")],
        [InlineKeyboardButton("🧺  أضف للسلة",   callback_data=f"ADDCART:{cat_name}:{prod_idx}")],
        [InlineKeyboardButton("↩️ القسم",         callback_data=f"CAT:{cat_name}"),
         InlineKeyboardButton("🏠 الرئيسية",       callback_data="HOME")],
    ]
    try:
        await query.message.delete()
        await query.message.chat.send_photo(
            photo=prod["photo"],
            caption=msg_product(prod),
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )
    except Exception:
        await smart_edit(
            query.message,
            msg_product(prod),
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )


async def show_home(query):
    cats_kb = [[InlineKeyboardButton(n, callback_data=f"CAT:{n}")] for n in categories]
    cats_kb.append([
        InlineKeyboardButton("🔥 العروض", callback_data="OFFERS"),
        InlineKeyboardButton("📞 تواصل",  callback_data="CONTACT"),
    ])
    await smart_edit(
        query.message,
        "🏪 *تجارة الجملة للإكسسوارات*\n\n👇 اختر قسماً:",
        reply_markup=InlineKeyboardMarkup(cats_kb),
        parse_mode="Markdown"
    )


async def cart_add(query, cat_name, prod_idx):
    uid  = query.from_user.id
    prod = categories[cat_name]["products"][prod_idx]
    cart = user_carts.setdefault(uid, [])
    if len(cart) >= 20:
        await query.answer(MSG_CART_FULL, show_alert=True)
        return
    for item in cart:
        if item["name"] == prod["name"]:
            item["qty"] += 1
            break
    else:
        cart.append({"name": prod["name"], "price": prod["price"], "cat": cat_name, "qty": 1})
    await query.answer("✅ أُضيف للسلة")
    kb = [
        [InlineKeyboardButton("🛒  عرض السلة",       callback_data="CART")],
        [InlineKeyboardButton("📦  مواصلة التسوق",   callback_data=f"CAT:{cat_name}")],
        [InlineKeyboardButton("🏠  الرئيسية",         callback_data="HOME")],
    ]
    await query.message.reply_text(
        f"✅ *{prod['name']}* أُضيف إلى سلتك",
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )

async def cart_view(query):
    uid  = query.from_user.id
    cart = user_carts.get(uid, [])
    if not cart:
        kb = [[InlineKeyboardButton("📦 تصفح المنتجات", callback_data="CATS")],
              [InlineKeyboardButton("🏠 الرئيسية",       callback_data="HOME")]]
        await smart_edit(
            query.message,
            "🛒 *السلة فارغة*\n\nأضف منتجات من الكتالوج للبدء",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )
        return
    txt, _ = msg_cart(cart)
    kb = []
    for i, item in enumerate(cart):
        kb.append([
            InlineKeyboardButton("➖", callback_data=f"CDEC:{i}"),
            InlineKeyboardButton(f"  {item['name'][:20]}  ", callback_data="CART"),
            InlineKeyboardButton("➕", callback_data=f"CINC:{i}"),
        ])
    kb += [
        [InlineKeyboardButton("🗑️  إفراغ السلة",    callback_data="CCLEAR")],
        [InlineKeyboardButton("✅  تأكيد الطلب",     callback_data="CHECKOUT")],
        [InlineKeyboardButton("📦  مواصلة التسوق",  callback_data="CATS")],
    ]
    await smart_edit(query.message, txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def cart_change(query, action, idx):
    uid  = query.from_user.id
    cart = user_carts.get(uid, [])
    if idx >= len(cart):
        await query.answer("المنتج غير موجود")
        return
    if action == "INC":
        if cart[idx]["qty"] >= 999:
            await query.answer(MSG_QTY_MAX, show_alert=True)
            return
        cart[idx]["qty"] += 1
        await query.answer("➕")
    else:
        if cart[idx]["qty"] > 1:
            cart[idx]["qty"] -= 1
            await query.answer("➖")
        else:
            cart.pop(idx)
            await query.answer("🗑️ حُذف")
    await cart_view(query)

async def cart_clear(query):
    user_carts[query.from_user.id] = []
    kb = [[InlineKeyboardButton("📦 تصفح المنتجات", callback_data="CATS")],
          [InlineKeyboardButton("🏠 الرئيسية",       callback_data="HOME")]]
    await smart_edit(
        query.message,
        "🗑️ *تم إفراغ السلة*",
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )


async def order_begin(query, cat_name, prod_idx):
    uid  = query.from_user.id
    prod = categories[cat_name]["products"][prod_idx]
    user_data[uid] = {
        "mode": "order_single",
        "product_name":  prod["name"],
        "product_price": prod["price"],
        "min_qty":       prod["min_qty"],
        "category":      cat_name,
        "step":          "name",
    }
    kb = [[InlineKeyboardButton("✕  إلغاء", callback_data="CANCEL")]]
    await query.message.reply_text(
        msg_order_step(1, 4,
            "أدخل *اسمك الكامل* أو اسم المحل",
            f"{prod['name']}  —  {prod['price']}  • أقل كمية: {prod['min_qty']}"
        ),
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )

async def checkout_begin(query):
    uid  = query.from_user.id
    cart = user_carts.get(uid, [])
    if not cart:
        await query.answer("السلة فارغة!", show_alert=True)
        return
    user_data[uid] = {"mode": "order_cart", "cart_items": list(cart), "step": "name"}
    kb = [[InlineKeyboardButton("✕  إلغاء", callback_data="CANCEL")]]
    await smart_edit(
        query.message,
        msg_order_step(1, 4, "أدخل *اسمك الكامل* أو اسم المحل"),
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )


async def admin_home(msg_obj, edit=False):
    total_p = sum(len(c["products"]) for c in categories.values())
    txt = msg_admin_home(len(categories), total_p, len(subscribers), len(_banned_users))
    kb = [
        [InlineKeyboardButton("➕  إضافة منتج",    callback_data="ADM:add_prod"),
         InlineKeyboardButton("✏️  تعديل منتج",    callback_data="ADM:edit_prod")],
        [InlineKeyboardButton("🗑️  حذف منتج",      callback_data="ADM:del_prod"),
         InlineKeyboardButton("📂  الأقسام",        callback_data="ADM:cats")],
        [InlineKeyboardButton("🔥  العروض",          callback_data="ADM:offers"),
         InlineKeyboardButton("👥  المستخدمون",     callback_data="ADM:users")],
        [InlineKeyboardButton("🔨  المحظورون",      callback_data="ADM:banned"),
         InlineKeyboardButton("📢  إشعار جماعي",   callback_data="ADM:broadcast")],
        [InlineKeyboardButton("📊  الإحصائيات",     callback_data="ADM:stats")],
        [InlineKeyboardButton("🏠  الرئيسية",        callback_data="HOME")],
    ]
    rm = InlineKeyboardMarkup(kb)
    if edit:
        await msg_obj.edit_text(txt, reply_markup=rm, parse_mode="Markdown")
    else:
        await msg_obj.reply_text(txt, reply_markup=rm, parse_mode="Markdown")


async def show_banned_list(query):
    if not _banned_users:
        kb = [[InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await smart_edit(
            query.message,
            "🔨 *المحظورون*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n✅ لا يوجد مستخدمون محظورون حالياً",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )
        return
    users = load_users()
    lines = ""
    kb = []
    for uid in list(_banned_users):
        u = users.get(str(uid), {})
        name = u.get("first_name", "—")
        lines += f"  🔒  `{uid}`  —  {name}\n"
        kb.append([InlineKeyboardButton(f"✅  رفع الحظر عن {name}", callback_data=f"ADM:unban:{uid}")])
    kb.append([InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")])
    await smart_edit(
        query.message,
        f"🔨 *المحظورون*  ({len(_banned_users)})\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n{lines}",
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )


async def adm_pick_cat(query, action_prefix, title, back_cb="ADM:home"):
    kb = [[InlineKeyboardButton(f"▸  {n}", callback_data=f"{action_prefix}:{n}")] for n in categories]
    kb.append([InlineKeyboardButton("↩️ رجوع", callback_data=back_cb)])
    await smart_edit(
        query.message,
        f"📂 *{title}*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nاختر القسم:",
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )

async def adm_pick_prod(query, action_prefix, cat_name, title, back_cb):
    prods = categories[cat_name]["products"]
    kb = [[InlineKeyboardButton(f"▸  {p['name']}  ({p['price']})",
           callback_data=f"{action_prefix}:{cat_name}:{i}")]
          for i, p in enumerate(prods)]
    kb.append([InlineKeyboardButton("↩️ رجوع", callback_data=back_cb)])
    await smart_edit(
        query.message,
        f"📦 *{title}*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n_القسم:  {cat_name}_\n\nاختر المنتج:",
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )


async def show_users_list(query, page=0):

    all_subs = _load_subscribers()
    subscribers.update(all_subs)
    
    users = load_users()
    logger.info(f"👥 عدد المستخدمين في الملف: {len(users)}")

    if not users:
        kb = [[InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await smart_edit(
            query.message,
            (
                "👥 *المستخدمون*\n"
                "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
                "⚠️ _لا يوجد مستخدمون محفوظون بعد_\n\n"
                f"💾 المشتركون في الذاكرة: *{len(subscribers)}*\n\n"
                "_اطلب من مستخدم يكتب /start ليُسجَّل تلقائياً_"
            ),
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode="Markdown"
        )
        return

    users_list = sorted(users.values(), key=lambda x: x.get("joined_date", ""), reverse=True)

    per_page    = 10
    total_pages = max(1, (len(users_list) + per_page - 1) // per_page)
    page        = min(page, total_pages - 1)
    start       = page * per_page

    txt = (
        f"👥 *المستخدمون*  ({len(users_list)})\n"
        f"┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        f"_الصفحة {page+1} من {total_pages}_\n\n"
    )

    for idx, u in enumerate(users_list[start:start+per_page], start=start+1):
        uname  = f"@{u['username']}" if u.get('username') not in ("—", None, "") else "—"
        banned = "  🔒" if int(u.get('id', 0)) in _banned_users else ""
        txt += (
            f"*{idx}. {u.get('first_name','—')} {u.get('last_name','')}*{banned}\n"
            f"  {uname}  •  `{u.get('id','—')}`\n"
            f"  📅  {u.get('joined_date','—')}\n\n"
        )

    kb = []
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️", callback_data=f"ADM:users_page:{page-1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶️", callback_data=f"ADM:users_page:{page+1}"))
    if nav:
        kb.append(nav)
    kb.append([
        InlineKeyboardButton("📊 إحصائيات", callback_data="ADM:users_stats"),
        InlineKeyboardButton("↩️ رجوع",     callback_data="ADM:home"),
    ])

    await smart_edit(query.message, txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def show_users_stats(query):
    users = load_users()
    if not users:
        await query.answer("لا يوجد مستخدمون!", show_alert=True)
        return
    now = datetime.now()
    total = len(users)
    today = week = month = total_orders = 0
    for u in users.values():
        try:
            d = datetime.strptime(u.get("joined_date",""), "%Y-%m-%d %H:%M")
            days = (now - d).days
            if days == 0: today += 1
            if days <= 7: week  += 1
            if days <= 30: month += 1
        except Exception:
            pass
        total_orders += u.get("total_orders", 0)

    txt = (
        "📊 *إحصائيات المستخدمين*\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"  👥  الإجمالي:         *{total}*\n"
        f"  🆕  اليوم:             *{today}*\n"
        f"  📅  هذا الأسبوع:     *{week}*\n"
        f"  📆  هذا الشهر:       *{month}*\n"
        f"  🛒  إجمالي الطلبات: *{total_orders}*\n"
        f"  🔒  المحظورون:       *{len(_banned_users)}*"
    )
    kb = [
        [InlineKeyboardButton("👥 قائمة المستخدمين", callback_data="ADM:users")],
        [InlineKeyboardButton("↩️ لوحة التحكم",       callback_data="ADM:home")],
    ]
    await smart_edit(query.message, txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global categories  
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id

    if not await security_check(update):
        return

    data = query.data
    save_user_info(uid, query.from_user, context)

    if data == "HOME":
        await show_home(query); return

    if data == "CATS":
        kb = [[InlineKeyboardButton(n, callback_data=f"CAT:{n}")] for n in categories]
        kb.append([InlineKeyboardButton("↩️ الرئيسية", callback_data="HOME")])
        await smart_edit(query.message,
            "📦 *الأقسام*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nاختر القسم الذي تريده:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        ); return

    if data.startswith("CAT:"):
        await show_category(query, data[4:]); return

    if data.startswith("PROD:"):
        _, cat, idx = data.split(":", 2)
        await show_product(query, cat, int(idx)); return

    if data == "OFFERS":
        offers = load_offers()
        if not offers:
            kb = [[InlineKeyboardButton("🛒 تصفح الكتالوج", callback_data="CATS")],
                  [InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME")]]
            await smart_edit(query.message,
                "🔖 *العروض الحصرية*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nلا توجد عروض متاحة حالياً\n\n⏰ تابعونا قريباً لأحدث العروض!",
                reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
            return

        first_offer = offers[0]
        caption = f"🔥 *العرض الأول* 🔥\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        caption += f"*{first_offer['name']}*\n"
        if first_offer.get('old_price'):
            caption += f"~~{first_offer['old_price']}~~  →  *{first_offer['price']}*\n"
        else:
            caption += f"💰  *{first_offer['price']}*\n"
        caption += f"📦  {first_offer['qty']}\n\n"
        caption += "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n⏰ _العروض محدودة — لا تفوّتها!_"

        nav_buttons = []
        if len(offers) > 1:
            nav_buttons.append(InlineKeyboardButton("⏩ التالي", callback_data="OFFER_NEXT:0"))
        nav_buttons.append(InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME"))
        kb = [nav_buttons,
              [InlineKeyboardButton("🛒 تصفح الكتالوج", callback_data="CATS")]]

        try:
            if first_offer.get('photo') and first_offer['photo'].startswith('http'):
                await query.message.reply_photo(photo=first_offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
                await query.message.delete() # حذف الرسالة القديمة (القائمة)
            elif first_offer.get('photo'):
                await query.message.reply_photo(photo=first_offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
                await query.message.delete()
            else:
                await smart_edit(query.message, caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"خطأ في إرسال صورة العرض: {e}")
            await smart_edit(query.message, caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        return

    if data.startswith("OFFER_NEXT:"):
        current_index = int(data.split(":")[1])
        offers = load_offers()
        if not offers:
            await show_home(query)
            return

        next_index = (current_index + 1) % len(offers)
        offer = offers[next_index]

        caption = f"🔥 *العرض {next_index+1}* 🔥\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        caption += f"*{offer['name']}*\n"
        if offer.get('old_price'):
            caption += f"~~{offer['old_price']}~~  →  *{offer['price']}*\n"
        else:
            caption += f"💰  *{offer['price']}*\n"
        caption += f"📦  {offer['qty']}\n\n"
        caption += "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n⏰ _العروض محدودة — لا تفوّتها!_"

        nav_buttons = []
        if len(offers) > 1:
            nav_buttons.append(InlineKeyboardButton("⏪ السابق", callback_data=f"OFFER_PREV:{next_index}"))
            nav_buttons.append(InlineKeyboardButton("⏩ التالي", callback_data=f"OFFER_NEXT:{next_index}"))
        nav_buttons.append(InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME"))
        kb = [nav_buttons,
              [InlineKeyboardButton("🛒 تصفح الكتالوج", callback_data="CATS")]]

        try:
            if offer.get('photo') and offer['photo'].startswith('http'):
                await query.message.reply_photo(photo=offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
                await query.message.delete()
            elif offer.get('photo'):
                await query.message.reply_photo(photo=offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
                await query.message.delete()
            else:
                await query.message.edit_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"خطأ في التنقل بين العروض: {e}")
            await query.message.edit_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        return

    if data.startswith("OFFER_PREV:"):
        current_index = int(data.split(":")[1])
        offers = load_offers()
        if not offers:
            await show_home(query)
            return

        prev_index = (current_index - 1) % len(offers)
        offer = offers[prev_index]

        caption = f"🔥 *العرض {prev_index+1}* 🔥\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        caption += f"*{offer['name']}*\n"
        if offer.get('old_price'):
            caption += f"~~{offer['old_price']}~~  →  *{offer['price']}*\n"
        else:
            caption += f"💰  *{offer['price']}*\n"
        caption += f"📦  {offer['qty']}\n\n"
        caption += "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n⏰ _العروض محدودة — لا تفوّتها!_"

        nav_buttons = [
            InlineKeyboardButton("⏪ السابق", callback_data=f"OFFER_PREV:{prev_index}"),
            InlineKeyboardButton("⏩ التالي", callback_data=f"OFFER_NEXT:{prev_index}"),
            InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME")
        ]
        kb = [nav_buttons,
              [InlineKeyboardButton("🛒 تصفح الكتالوج", callback_data="CATS")]]

        try:
            if offer.get('photo') and offer['photo'].startswith('http'):
                await query.message.reply_photo(photo=offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
                await query.message.delete()
            elif offer.get('photo'):
                await query.message.reply_photo(photo=offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
                await query.message.delete()
            else:
                await query.message.edit_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"خطأ في التنقل بين العروض: {e}")
            await query.message.edit_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        return

    if data == "CONTACT":
        kb = [[InlineKeyboardButton("💬 واتساب", url="https://wa.me/213555123456")],
              [InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME")]]
        await smart_edit(query.message, CONTACT_MSG,
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data.startswith("ADDCART:"):
        _, cat, idx = data.split(":", 2)
        await cart_add(query, cat, int(idx)); return

    if data == "CART":   await cart_view(query); return
    if data.startswith("CINC:"): await cart_change(query, "INC", int(data[5:])); return
    if data.startswith("CDEC:"): await cart_change(query, "DEC", int(data[5:])); return
    if data == "CCLEAR": await cart_clear(query); return
    if data == "CHECKOUT": await checkout_begin(query); return

    if data.startswith("ORDER:"):
        _, cat, idx = data.split(":", 2)
        await order_begin(query, cat, int(idx)); return

    if data == "CONFIRM_ORDER":
        await do_confirm_order(query, context); return

    if data.startswith("ORDER_CONFIRM:"):
        order_id = data.split(":", 1)[1]
        orders = load_orders()
        if order_id in orders and orders[order_id]["status"] == "pending":
            update_order_status(order_id, "confirmed", uid)

            try:
                from database import decrease_stock
                decrease_stock(order_id)
                logger.info(f"📦 تم تنقيص الـ stock للطلب #{order_id}")
                categories = load_data()
                logger.info("🔄 تم تحديث categories من MongoDB")
            except Exception as e:
                logger.error(f"⚠️ خطأ في تنقيص الـ stock: {e}")

            confirmer = query.from_user.first_name or "مشرف"
            try:
                original = query.message.text or query.message.caption or ""
                new_text = original + f"\n\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n✅ *تم التأكيد بواسطة:*  {confirmer}"
                await query.message.edit_text(new_text, parse_mode="Markdown")
            except Exception as e:
                logger.warning(f"⚠️ فشل تحديث رسالة المجموعة: {e}")

            try:
                await context.bot.send_message(
                    orders[order_id]["user_id"],
                    msg_order_confirmed_customer(order_id),
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.warning(f"⚠️ فشل إشعار العميل: {e}")

            await query.answer("✅ تم تأكيد الطلب!", show_alert=True)

        elif order_id in orders and orders[order_id]["status"] == "confirmed":
            await query.answer("⚠️ الطلب مؤكد مسبقاً!", show_alert=True)
        else:
            await query.answer("⚠️ الطلب غير موجود!", show_alert=True)
        return

    if data.startswith("ORDER_CANCEL:"):
        order_id = data.split(":", 1)[1]
        orders = load_orders()
        if order_id in orders and orders[order_id]["status"] == "pending":
            update_order_status(order_id, "cancelled", uid)
            canceller = query.from_user.first_name or "مشرف"
            new_text = query.message.text + f"\n\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n❌ *تم الإلغاء بواسطة:*  {canceller}"
            try: await query.message.edit_text(new_text, parse_mode="Markdown")
            except Exception: pass
            try:
                await context.bot.send_message(
                    orders[order_id]["user_id"],
                    msg_order_cancelled_customer(order_id),
                    parse_mode="Markdown"
                )
            except Exception: pass
            await query.answer("❌ تم إلغاء الطلب", show_alert=True)
        else:
            await query.answer("الطلب غير موجود أو تمت معالجته", show_alert=True)
        return

    if data.startswith("ORDER_USER:"):
        user_id = int(data.split(":", 1)[1])
        users = load_users()
        if str(user_id) in users:
            u = users[str(user_id)]
            await query.answer(
                f"👤 {u['first_name']} {u.get('last_name','')}\n"
                f"@{u['username']}  •  {u['id']}\n"
                f"انضم: {u.get('joined_date','—')}\n"
                f"الطلبات: {u.get('total_orders',0)}",
                show_alert=True
            )
        else:
            await query.answer("معلومات غير متوفرة", show_alert=True)
        return

    if data == "CANCEL":
        user_data.pop(uid, None)
        kb = [[InlineKeyboardButton("🏠 الرئيسية",      callback_data="HOME")],
              [InlineKeyboardButton("📦 تصفح المنتجات", callback_data="CATS")]]
        await smart_edit(query.message, MSG_CANCELLED,
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if not is_admin(uid):
        logger.warning(f"⛔ غير مصرح ADM — {uid}")
        await query.answer("🔒 ليس لديك صلاحية!", show_alert=True); return

    if data == "ADM:home": await admin_home(query.message, edit=True); return

    if data.startswith("ADM:unban:"):
        target = int(data.split(":")[-1])
        unban_user(target)
        await query.answer(f"✅ رُفع الحظر عن {target}", show_alert=True)
        await show_banned_list(query); return

    if data == "ADM:banned": await show_banned_list(query); return

    if data == "ADM:add_prod":
        await adm_pick_cat(query, "ADM:add_selcat", "إضافة منتج — اختر القسم"); return

    if data.startswith("ADM:add_selcat:"):
        cat = data[len("ADM:add_selcat:"):]
        user_data[uid] = {"mode": "adm_add", "category": cat, "step": "prod_name"}
        kb = [[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:home")]]
        await smart_edit(query.message,
            f"➕ *إضافة منتج جديد*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n_القسم:  {cat}_\n\n*الخطوة 1/5*  —  أدخل اسم المنتج:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:edit_prod":
        await adm_pick_cat(query, "ADM:edit_selcat", "تعديل منتج — اختر القسم"); return

    if data.startswith("ADM:edit_selcat:"):
        cat = data[len("ADM:edit_selcat:"):]
        await adm_pick_prod(query, "ADM:edit_selprod", cat, "تعديل منتج — اختر المنتج", "ADM:edit_prod"); return

    if data.startswith("ADM:edit_selprod:"):
        rest = data[len("ADM:edit_selprod:"):]
        lc = rest.rfind(":")
        cat, idx = rest[:lc], int(rest[lc+1:])
        prod = categories[cat]["products"][idx]
        prod_stock = prod.get("stock", "غير محدد")
        kb = [
            [InlineKeyboardButton("📝 الاسم",         callback_data=f"ADM:ef:{cat}:{idx}:name"),
             InlineKeyboardButton("💰 السعر",          callback_data=f"ADM:ef:{cat}:{idx}:price")],
            [InlineKeyboardButton("📦أقل كمية", callback_data=f"ADM:ef:{cat}:{idx}:min_qty"),
             InlineKeyboardButton("📄 الوصف",          callback_data=f"ADM:ef:{cat}:{idx}:description")],
            [InlineKeyboardButton(f"🏭 المخزون: {prod_stock}", callback_data=f"ADM:ef:{cat}:{idx}:stock")],
            [InlineKeyboardButton("🖼️ الصورة",         callback_data=f"ADM:ef:{cat}:{idx}:photo")],
            [InlineKeyboardButton("↩️ رجوع", callback_data=f"ADM:edit_selcat:{cat}")],
        ]
        await smart_edit(query.message,
            f"✏️ *تعديل:*  {prod['name']}\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nاختر الحقل الذي تريد تعديله:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data.startswith("ADM:ef:"):
        parts = data[len("ADM:ef:"):].split(":")
        field, idx, cat = parts[-1], int(parts[-2]), ":".join(parts[:-2])
        labels = {"name":"الاسم","price":"السعر","min_qty":"ا أقل كمية","description":"الوصف","photo":"الصورة","stock":"المخزون"}
        user_data[uid] = {"mode":"adm_edit","category":cat,"prod_idx":idx,"field":field,"step":"value"}
        hint = "\n\n📸 _أرسل صورة مباشرة أو رابط URL_" if field == "photo" else ""
        kb = [[InlineKeyboardButton("✕ إلغاء", callback_data=f"ADM:edit_selprod:{cat}:{idx}")]]
        await smart_edit(query.message,
            f"✏️ *تعديل {labels.get(field,field)}*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nالقيمة الحالية:\n`{categories[cat]['products'][idx].get(field,'—')}`\n\nأدخل القيمة الجديدة:{hint}",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:del_prod":
        await adm_pick_cat(query, "ADM:del_selcat", "حذف منتج — اختر القسم"); return

    if data.startswith("ADM:del_selcat:"):
        cat = data[len("ADM:del_selcat:"):]
        await adm_pick_prod(query, "ADM:del_selprod", cat, "حذف منتج — اختر المنتج", "ADM:del_prod"); return

    if data.startswith("ADM:del_selprod:"):
        rest = data[len("ADM:del_selprod:"):]
        lc = rest.rfind(":")
        cat, idx = rest[:lc], int(rest[lc+1:])
        prod = categories[cat]["products"][idx]
        kb = [
            [InlineKeyboardButton("✅ نعم، احذف",  callback_data=f"ADM:del_confirm:{cat}:{idx}")],
            [InlineKeyboardButton("✕ إلغاء",       callback_data=f"ADM:del_selcat:{cat}")],
        ]
        await smart_edit(query.message,
            f"⚠️ *تأكيد الحذف*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n📦  {prod['name']}\n💰  {prod['price']}\n\n_هذا الإجراء لا يمكن التراجع عنه_",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data.startswith("ADM:del_confirm:"):
        rest = data[len("ADM:del_confirm:"):]
        lc = rest.rfind(":")
        cat, idx = rest[:lc], int(rest[lc+1:])
        name = categories[cat]["products"].pop(idx)["name"]
        save_data(categories)
        logger.info(f"🗑️ حُذف: {name}")
        kb = [[InlineKeyboardButton("🗑️ حذف آخر",    callback_data="ADM:del_prod")],
              [InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await smart_edit(query.message,
            f"✅ *تم الحذف*\n\n_{name}_ حُذف بنجاح",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:cats":
        lines = "\n".join(f"  ▸  {n}:  {len(c['products'])} منتج" for n, c in categories.items())
        kb = [
            [InlineKeyboardButton("➕ إضافة قسم", callback_data="ADM:cat_add"),
             InlineKeyboardButton("🗑️ حذف قسم",  callback_data="ADM:cat_del")],
            [InlineKeyboardButton("↩️ رجوع",       callback_data="ADM:home")],
        ]
        await smart_edit(query.message,
            f"📂 *الأقسام*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n{lines}",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:cat_add":
        user_data[uid] = {"mode": "adm_cat_add", "step": "cat_name"}
        kb = [[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:cats")]]
        await smart_edit(query.message,
            "➕ *قسم جديد*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nأدخل اسم القسم مع الإيموجي\n_مثال:  🎮 ألعاب وجوي ستيك_",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:cat_del":
        kb = [[InlineKeyboardButton(f"▸  {n}  ({len(c['products'])} منتج)",
               callback_data=f"ADM:cat_del_confirm:{n}")] for n, c in categories.items()]
        kb.append([InlineKeyboardButton("↩️ رجوع", callback_data="ADM:cats")])
        await smart_edit(query.message,
            "🗑️ *حذف قسم*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n⚠️ _سيُحذف القسم مع جميع منتجاته_\n\nاختر القسم:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data.startswith("ADM:cat_del_confirm:"):
        cat = data[len("ADM:cat_del_confirm:"):]
        kb = [
            [InlineKeyboardButton("✅ نعم، احذف القسم", callback_data=f"ADM:cat_del_do:{cat}")],
            [InlineKeyboardButton("✕ إلغاء",            callback_data="ADM:cat_del")],
        ]
        await smart_edit(query.message,
            f"⚠️ *تأكيد حذف القسم*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n📂  {cat}\n📦  {len(categories[cat]['products'])} منتج\n\nهل أنت متأكد؟",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data.startswith("ADM:cat_del_do:"):
        cat = data[len("ADM:cat_del_do:"):]
        if cat in categories:
            del categories[cat]
            save_data(categories)
            logger.info(f"🗑️ حُذف القسم: {cat}")
        kb = [[InlineKeyboardButton("📂 الأقسام",       callback_data="ADM:cats")],
              [InlineKeyboardButton("↩️ لوحة التحكم",   callback_data="ADM:home")]]
        await smart_edit(query.message,
            f"✅ *تم الحذف*\n\nالقسم _{cat}_ حُذف بنجاح",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return


    if data == "ADM:offers":
        offers = load_offers()
        lines = "\n".join(
            f"  {i+1}.  *{o['name']}*  —  {o['price']}  ({o['qty']})"
            for i, o in enumerate(offers)
        ) if offers else "  _لا توجد عروض بعد_"
        kb = [
            [InlineKeyboardButton("➕ إضافة عرض",  callback_data="ADM:offer_add"),
             InlineKeyboardButton("🗑️ حذف عرض",   callback_data="ADM:offer_del")],
            [InlineKeyboardButton("↩️ رجوع",        callback_data="ADM:home")],
        ]
        await smart_edit(query.message,
            f"🔥 *العروض*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n{lines}",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:offer_add":
        user_data[uid] = {"mode": "adm_offer_add", "step": "name"}
        kb = [[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:offers")]]
        await smart_edit(query.message,
            "➕ *عرض جديد*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n*الخطوة 1/5*  —  أدخل اسم المنتج:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:offer_del":
        offers = load_offers()
        if not offers:
            await query.answer("لا توجد عروض للحذف!", show_alert=True); return
        kb = [[InlineKeyboardButton(f"▸  {o['name']}  —  {o['price']}", callback_data=f"ADM:offer_del_confirm:{i}")]
              for i, o in enumerate(offers)]
        kb.append([InlineKeyboardButton("↩️ رجوع", callback_data="ADM:offers")])
        await smart_edit(query.message,
            "🗑️ *حذف عرض*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nاختر العرض الذي تريد حذفه:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data.startswith("ADM:offer_del_confirm:"):
        idx = int(data.split(":")[-1])
        offers = load_offers()
        if idx < len(offers):
            name = offers.pop(idx)["name"]
            save_offers(offers)
            kb = [[InlineKeyboardButton("➕ إضافة عرض",   callback_data="ADM:offer_add")],
                  [InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
            await smart_edit(query.message,
                f"✅ *تم الحذف*\n\nعرض _{name}_ حُذف بنجاح",
                reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        return


    if data == "ADM:broadcast":
        all_subs = _load_subscribers()
        subscribers.update(all_subs)
        users_only_count = len([s for s in subscribers if s not in ADMIN_IDS])
        user_data[uid] = {"mode": "adm_broadcast", "step": "msg"}
        kb = [[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:home")]]
        await smart_edit(query.message,
            msg_broadcast_sent(users_only_count),
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return

    if data == "ADM:users": await show_users_list(query, 0); return
    if data.startswith("ADM:users_page:"): await show_users_list(query, int(data.split(":")[-1])); return
    if data == "ADM:users_stats": await show_users_stats(query); return

    if data == "ADM:stats":
        lines = "\n".join(f"  ▸  *{n}*:  {len(c['products'])} منتج" for n, c in categories.items())
        total = sum(len(c["products"]) for c in categories.values())
        kb = [[InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await smart_edit(query.message,
            f"📊 *إحصائيات المتجر*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n{lines}\n\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n📦  الإجمالي:     *{total}*\n👥  المشتركون:   *{len(subscribers)}*",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"); return


async def do_confirm_order(query, context):
    uid  = query.from_user.id
    sess = user_data.get(uid, {})
    if not sess:
        await smart_edit(query.message, MSG_ORDER_EXPIRED, parse_mode="Markdown")
        return

    uname = query.from_user.username or "—"
    fname = query.from_user.first_name or "—"

    if sess.get("mode") == "order_cart":
        items_txt = "".join(f"  ▸  {i['name']} × {i['qty']}  ({i['price']})\n" for i in sess["cart_items"])
    else:
        items_txt = f"  ▸  {sess.get('product_name','—')}  ({sess.get('product_price','—')})\n"

    order_id = create_order(uid, fname, sess)
    logger.info(f"📦 طلب جديد #{order_id} — {uid}")

    admin_txt = msg_order_admin(order_id, sess, items_txt, uname, uid)

    order_kb = [
        [InlineKeyboardButton("✅  تأكيد الطلب", callback_data=f"ORDER_CONFIRM:{order_id}"),
         InlineKeyboardButton("❌  إلغاء الطلب", callback_data=f"ORDER_CANCEL:{order_id}")],
        [InlineKeyboardButton("👤  تفاصيل العميل", callback_data=f"ORDER_USER:{uid}")]
    ]

    group_id = int(os.environ.get("GROUP_CHAT_ID", "0"))
    if group_id:
        try:
            await context.bot.send_message(
                chat_id=group_id,
                text=admin_txt,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(order_kb)
            )
            logger.info(f"✅ تم إرسال الطلب #{order_id} للمجموعة")
        except Exception as e:
            logger.error(f"⚠️ فشل إرسال المجموعة {group_id}: {e}")
            for rid in ADMIN_IDS:
                try:
                    await context.bot.send_message(
                        rid, admin_txt,
                        parse_mode="Markdown",
                        reply_markup=InlineKeyboardMarkup(order_kb)
                    )
                except Exception: pass
    else:
        logger.warning("⚠️ GROUP_CHAT_ID فارغ!")
        for rid in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    rid, admin_txt,
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup(order_kb)
                )
            except Exception: pass

    users = load_users()
    if str(uid) in users:
        users[str(uid)]["total_orders"] = users[str(uid)].get("total_orders", 0) + 1
        save_users(users)

    user_data.pop(uid, None)
    if sess.get("mode") == "order_cart":
        user_carts[uid] = []

    kb = [[InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME"),
           InlineKeyboardButton("📞 تواصل",    callback_data="CONTACT")]]
    await smart_edit(
        query.message,
        msg_order_confirm_customer(order_id, items_txt, sess),
        reply_markup=InlineKeyboardMarkup(kb),
        parse_mode="Markdown"
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await security_check(update):
        return
    uid  = update.effective_user.id
    text = sanitize_text(update.message.text.strip())
    save_user_info(uid, update.effective_user, context)

    if text == "🏠 الرئيسية":
        kb = [[InlineKeyboardButton(n, callback_data=f"CAT:{n}")] for n in categories]
        kb.append([InlineKeyboardButton("🔥 العروض", callback_data="OFFERS"),
                   InlineKeyboardButton("📞 تواصل",  callback_data="CONTACT")])
        await update.message.reply_text(
            "🏪 *تجارة الجملة للإكسسوارات*\n\n👇 اختر قسماً:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        ); return

    if text == "📦 الأقسام":
        kb = [[InlineKeyboardButton(n, callback_data=f"CAT:{n}")] for n in categories]
        kb.append([InlineKeyboardButton("↩️ الرئيسية", callback_data="HOME")])
        await update.message.reply_text(
            "📦 *الأقسام*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nاختر القسم:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        ); return

    if text == "🔥 العروض": 
        offers = load_offers()
        if not offers:
            kb = [[InlineKeyboardButton("🛒 تصفح الكتالوج", callback_data="CATS")],
                  [InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME")]]
            await update.message.reply_text(
                "🔖 *العروض الحصرية*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\nلا توجد عروض متاحة حالياً\n\n⏰ تابعونا قريباً لأحدث العروض!",
                reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
            )
            return

        first_offer = offers[0]
        caption = f"🔥 *العرض الأول* 🔥\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        caption += f"*{first_offer['name']}*\n"
        if first_offer.get('old_price'):
            caption += f"~~{first_offer['old_price']}~~  →  *{first_offer['price']}*\n"
        else:
            caption += f"💰  *{first_offer['price']}*\n"
        caption += f"📦  {first_offer['qty']}\n\n"
        caption += "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n⏰ _العروض محدودة — لا تفوّتها!_"

        nav_buttons = []
        if len(offers) > 1:
            nav_buttons.append(InlineKeyboardButton("⏩ التالي", callback_data="OFFER_NEXT:0"))
        nav_buttons.append(InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME"))
        kb = [nav_buttons,
              [InlineKeyboardButton("🛒 تصفح الكتالوج", callback_data="CATS")]]

        try:
            if first_offer.get('photo') and first_offer['photo'].startswith('http'):
                await update.message.reply_photo(photo=first_offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
            elif first_offer.get('photo'):
                await update.message.reply_photo(photo=first_offer['photo'], caption=caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
            else:
                await update.message.reply_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"خطأ في إرسال صورة العرض: {e}")
            await update.message.reply_text(caption, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        return

    if text == "📞 تواصل معنا":
        kb = [[InlineKeyboardButton("💬 واتساب", url="https://wa.me/213555123456")],
              [InlineKeyboardButton("🏠 الرئيسية", callback_data="HOME")]]
        await update.message.reply_text(
            CONTACT_MSG, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        ); return

    if text == "🛒 سلة المشتريات":
        cart = user_carts.get(uid, [])
        if not cart:
            kb = [[InlineKeyboardButton("📦 تصفح المنتجات", callback_data="CATS")]]
            await update.message.reply_text(
                "🛒 *السلة فارغة*\n\nأضف منتجات من الكتالوج للبدء",
                reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
            )
        else:
            txt, _ = msg_cart(cart)
            kb = [[InlineKeyboardButton("✅ تأكيد الطلب",  callback_data="CHECKOUT")],
                  [InlineKeyboardButton("🗑️ إفراغ السلة",  callback_data="CCLEAR")],
                  [InlineKeyboardButton("📦 تصفح المنتجات", callback_data="CATS")]]
            await update.message.reply_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
        return

    if text == "⚙️ لوحة التحكم":
        if is_admin(uid):
            await admin_home(update.message)
        else:
            logger.warning(f"⛔ غير مصرح لوحة التحكم — {uid}")
            await update.message.reply_text(MSG_NO_PERMISSION, parse_mode="Markdown")
        return

    if text == "📢 إشعار جماعي":
        if is_admin(uid):
            all_subs = _load_subscribers()
            subscribers.update(all_subs)
            users_only_count = len([s for s in subscribers if s not in ADMIN_IDS])
            user_data[uid] = {"mode": "adm_broadcast", "step": "msg"}
            await update.message.reply_text(
                msg_broadcast_sent(users_only_count),
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:home")]]),
                parse_mode="Markdown"
            )
        return

    sess = user_data.get(uid)
    if sess:
        await handle_session_text(update, context, uid, text, sess)
        return

    await update.message.reply_text(
        "اكتب /start للبدء من جديد",
        reply_markup=kb_admin() if is_admin(uid) else kb_user()
    )


async def on_photo(update, context):
    if not await security_check(update):
        return
    uid  = update.effective_user.id
    sess = user_data.get(uid)
    file_id = update.message.photo[-1].file_id

    if sess and sess.get("mode") == "adm_broadcast" and sess.get("step") == "msg":
        caption = update.message.caption or ""
        broadcast_text = sanitize_text(caption, 1000) if caption else ""
        all_subs = _load_subscribers()
        subscribers.update(all_subs)
        target_users = [sid for sid in subscribers if sid not in ADMIN_IDS]
        ok = fail = 0
        await update.message.reply_text(f"📤 _جاري الإرسال لـ {len(target_users)} مستخدم..._", parse_mode="Markdown")
        for sid in target_users:
            try:
                await context.bot.send_photo(
                    chat_id=sid,
                    photo=file_id,
                    caption=msg_broadcast_wrapper(broadcast_text) if broadcast_text else None,
                    parse_mode="Markdown"
                )
                ok += 1
            except Exception as e:
                logger.warning(f"⚠️ فشل إرسال لـ {sid}: {e}")
                fail += 1
        user_data.pop(uid, None)
        await update.message.reply_text(
            f"📢 *اكتمل الإرسال*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n✅  نجح:  *{ok}*\n❌  فشل:  *{fail}*",
            parse_mode="Markdown"
        )
        return
    if not sess:
        return


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await security_check(update):
        return
    uid     = update.effective_user.id
    sess    = user_data.get(uid)
    file_id = update.message.photo[-1].file_id

    # ✅ إشعار جماعي بصورة
    if sess and sess.get("mode") == "adm_broadcast" and sess.get("step") == "msg":
        caption = update.message.caption or ""
        broadcast_text = sanitize_text(caption, 1000) if caption else ""
        all_subs = _load_subscribers()
        subscribers.update(all_subs)
        target_users = [sid for sid in subscribers if sid not in ADMIN_IDS]
        ok = fail = 0
        await update.message.reply_text(
            f"📤 _جاري الإرسال لـ {len(target_users)} مستخدم..._",
            parse_mode="Markdown"
        )
        for sid in target_users:
            try:
                await context.bot.send_photo(
                    chat_id=sid,
                    photo=file_id,
                    caption=msg_broadcast_wrapper(broadcast_text) if broadcast_text else None,
                    parse_mode="Markdown"
                )
                ok += 1
            except Exception as e:
                logger.warning(f"⚠️ فشل إرسال لـ {sid}: {e}")
                fail += 1
        user_data.pop(uid, None)
        logger.info(f"📢 بث جماعي بصورة — نجح: {ok}، فشل: {fail}")
        await update.message.reply_text(
            f"📢 *اكتمل الإرسال*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n✅  نجح:  *{ok}*\n❌  فشل:  *{fail}*",
            parse_mode="Markdown"
        )
        return

    # ✅ إضافة منتج جديد
    if sess and sess.get("mode") == "adm_add" and sess.get("step") == "prod_photo":
        await _adm_save_new_product(update, uid, file_id, is_url=False)
        return

    # ✅ تعديل صورة منتج
    if sess and sess.get("mode") == "adm_edit" and sess.get("step") == "value" and sess.get("field") == "photo":
        cat, idx = sess["category"], sess["prod_idx"]
        categories[cat]["products"][idx]["photo"] = file_id
        save_data(categories)
        user_data.pop(uid, None)
        kb = [[InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await update.message.reply_text(
            "✅ *تم تحديث الصورة بنجاح*",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        )
        return

    if sess and sess.get("mode") == "adm_offer_add" and sess.get("step") == "photo":
        await _adm_save_offer(update, uid, file_id)
        return


async def handle_session_text(update, context, uid, text, sess):
    global categories  
    from database import get_db
    mode = sess.get("mode")
    step = sess.get("step")

    if mode in ("order_single", "order_cart"):
        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("✕ إلغاء", callback_data="CANCEL")]])
        if step == "name":
            sess["cust_name"] = sanitize_text(text, 80)
            sess["step"] = "wilaya"
            await update.message.reply_text(
                msg_order_step(2, 4, "أدخل *اسم الولاية*"),
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "wilaya":
            sess["wilaya"] = sanitize_text(text, 50)
            sess["step"] = "phone"
            await update.message.reply_text(
                msg_order_step(3, 4, "أدخل *رقم هاتفك*", "مثال:  0555 123 456"),
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "phone":
            if not is_valid_phone(text):
                await update.message.reply_text(MSG_PHONE_INVALID, parse_mode="Markdown")
                return
            sess["phone"] = sanitize_text(text, 20)
            sess["step"]  = "quantity"
            min_q = sess.get("min_qty", "—")
            await update.message.reply_text(
                msg_order_step(4, 4, "أدخل *الكمية* المطلوبة", f"ا أقل كمية: {min_q}"),
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "quantity":
            if not is_valid_quantity(text):
                await update.message.reply_text(MSG_QTY_INVALID, parse_mode="Markdown")
                return
            sess["quantity"] = sanitize_text(text, 20)
            sess["step"] = "confirming"
            items_txt = (
                "".join(f"  ▸  {i['name']} × {i['qty']}\n" for i in sess["cart_items"])
                if sess.get("mode") == "order_cart"
                else f"  ▸  {sess.get('product_name','—')}  ({sess.get('product_price','—')})\n"
            )
            kb = [
                [InlineKeyboardButton("✅  نعم، أكّد الطلب", callback_data="CONFIRM_ORDER")],
                [InlineKeyboardButton("✕  إلغاء",            callback_data="CANCEL")],
            ]
            await update.message.reply_text(
                msg_order_summary(items_txt, sess),
                reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
            )
        return

    if mode == "adm_add":
        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:home")]])
        steps = {
            "prod_name":  ("new_name",   "prod_price",  "100", "*الخطوة 2/5*  —  أدخل السعر:\n_مثال: 1500 دج_"),
            "prod_price": ("new_price",  "prod_minqty", "50",  "*الخطوة 3/5*  —  أدخلأقل كمية:\n_مثال: 6 قطع_"),
            "prod_minqty":("new_minqty", "prod_desc",   "50",  "*الخطوة 4/5*  —  أدخل وصف المنتج:"),
            "prod_desc":  ("new_desc",   "prod_photo",  "500", "*الخطوة 5/5*  —  أرسل صورة المنتج أو رابط URL:"),
        }
        if step in steps:
            key, next_step, max_l, prompt = steps[step]
            sess[key]   = sanitize_text(text, int(max_l))
            sess["step"] = next_step
            await update.message.reply_text(prompt, reply_markup=cancel_kb, parse_mode="Markdown")
        elif step == "prod_photo":
            if not is_safe_url(text):
                await update.message.reply_text(MSG_URL_INVALID, parse_mode="Markdown")
                return
            await _adm_save_new_product(update, uid, text, is_url=True)
        return

    if mode == "adm_edit" and step == "value":
        cat, idx, field = sess["category"], sess["prod_idx"], sess["field"]
        if field == "photo" and not is_safe_url(text):
            await update.message.reply_text(MSG_URL_INVALID, parse_mode="Markdown")
            return
        if field == "stock":
            try:
                value = int("".join(filter(str.isdigit, text)) or "0")
            except Exception:
                value = 0
        else:
            value = sanitize_text(text, 500)

        db = get_db()
        cat_doc = db.categories.find_one({"name": cat})
        if cat_doc:
            products = cat_doc.get("products", [])
            if idx < len(products):
                products[idx][field] = value
                db.categories.update_one(
                    {"name": cat},
                    {"$set": {"products": products}}
                )
                logger.info(f"✅ تم تحديث [{field}] للمنتج [{products[idx]['name']}] → {value}")

        categories = load_data()

        user_data.pop(uid, None)
        labels = {"name":"الاسم","price":"السعر","min_qty":"ا أقل كمية","description":"الوصف","photo":"الصورة","stock":"المخزون"}
        kb = [[InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await update.message.reply_text(
            f"✅ *تم التحديث*\n\n{labels.get(field,field)} تم تغييره إلى:\n`{value}`",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        )
        return

    if mode == "adm_cat_add" and step == "cat_name":
        cat_name = sanitize_text(text, 50)
        icon = cat_name.split()[0] if cat_name.split() else "📦"
        categories[cat_name] = {"icon": icon, "products": []}
        save_data(categories)
        user_data.pop(uid, None)
        kb = [[InlineKeyboardButton("➕ أضف منتجاً", callback_data=f"ADM:add_selcat:{cat_name}")],
              [InlineKeyboardButton("↩️ لوحة التحكم", callback_data="ADM:home")]]
        await update.message.reply_text(
            f"✅ *تم إضافة القسم*\n\n_{cat_name}_ جاهز الآن لاستقبال المنتجات",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
        )
        return


    if mode == "adm_offer_add":
        cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("✕ إلغاء", callback_data="ADM:offers")]])
        if step == "name":
            sess["offer_name"] = sanitize_text(text, 100)
            sess["step"] = "price"
            await update.message.reply_text(
                "*الخطوة 2/5*  —  أدخل السعر الجديد:\n_مثال: 700 دج_",
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "price":
            sess["offer_price"] = sanitize_text(text, 50)
            sess["step"] = "old_price"
            await update.message.reply_text(
                "*الخطوة 3/5*  —  أدخل السعر القديم _(اختياري)_:\nأرسل `-` للتخطي",
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "old_price":
            sess["offer_old_price"] = "" if text.strip() == "-" else sanitize_text(text, 50)
            sess["step"] = "qty"
            await update.message.reply_text(
                "*الخطوة 4/5*  —  أدخلأقل كمية:\n_مثال: +12 قطعة_",
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "qty":
            sess["offer_qty"] = sanitize_text(text, 50)
            sess["step"] = "photo"
            await update.message.reply_text(
                "*الخطوة 5/5*  —  أرسل صورة العرض:\n\n"
                "📸 أرسل صورة مباشرة *أو* رابط URL\n"
                "أو أرسل `-` لتخطي الصورة",
                reply_markup=cancel_kb, parse_mode="Markdown"
            )
        elif step == "photo":
            if text.strip() == "-":
                photo_val = ""
            elif is_safe_url(text):
                photo_val = text.strip()
            else:
                await update.message.reply_text(
                    "📸 أرسل صورة مباشرة، رابط يبدأ بـ https://، أو `-` للتخطي",
                    reply_markup=cancel_kb, parse_mode="Markdown"
                )
                return
            await _adm_save_offer(update, uid, photo_val)
        return


    if mode == "adm_broadcast" and step == "msg":
        broadcast_text = sanitize_text(text, 1000)

        all_subs = _load_subscribers()
        subscribers.update(all_subs)

        target_users = [sid for sid in subscribers if sid not in ADMIN_IDS]

        ok = fail = 0
        await update.message.reply_text(
            f"📤 _جاري الإرسال لـ {len(target_users)} مستخدم..._",
            parse_mode="Markdown"
        )
        for sid in target_users:
            try:
                await context.bot.send_message(sid, msg_broadcast_wrapper(broadcast_text), parse_mode="Markdown")
                ok += 1
            except Exception as e:
                logger.warning(f"⚠️ فشل إرسال لـ {sid}: {e}")
                fail += 1
        user_data.pop(uid, None)
        logger.info(f"📢 بث جماعي — نجح: {ok}، فشل: {fail}")
        await update.message.reply_text(
            f"📢 *اكتمل الإرسال*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n✅  نجح:  *{ok}*\n❌  فشل:  *{fail}*",
            parse_mode="Markdown"
        )


async def _adm_save_new_product(update, uid, photo_val, is_url):
    sess = user_data.get(uid, {})
    cat  = sess["category"]
    new_prod = {
        "name":        sess["new_name"],
        "price":       sess["new_price"],
        "min_qty":     sess["new_minqty"],
        "description": sess["new_desc"],
        "photo":       photo_val,
        "stock":       0,  
    }
    categories[cat]["products"].append(new_prod)
    save_data(categories)
    user_data.pop(uid, None)
    logger.info(f"➕ منتج جديد: {new_prod['name']} في {cat}")
    kb = [[InlineKeyboardButton("➕ إضافة منتج آخر", callback_data="ADM:add_prod")],
          [InlineKeyboardButton("↩️ لوحة التحكم",    callback_data="ADM:home")]]
    await update.message.reply_text(
        f"✅ *تم الإضافة بنجاح*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n📦  *{new_prod['name']}*\n💰  {new_prod['price']}\n📦 أقل كمية: {new_prod['min_qty']}\n📂  القسم: {cat}",
        reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
    )


async def _adm_save_offer(update, uid, photo_val):
    """حفظ العرض بعد الانتهاء من جميع الخطوات"""
    sess = user_data.get(uid, {})

    offers = load_offers()
    if len(offers) >= 50:
        await update.message.reply_text(
            "⚠️ *الحد الأقصى للعروض هو 50*\n\nاحذف عرضاً قديماً أولاً",
            parse_mode="Markdown"
        )
        user_data.pop(uid, None)
        return

    offers.append({
        "name":      sess["offer_name"],
        "price":     sess["offer_price"],
        "old_price": sess.get("offer_old_price", ""),
        "qty":       sess.get("offer_qty", "—"),
        "photo":     photo_val,
    })
    save_offers(offers)
    user_data.pop(uid, None)

    logger.info(f"➕ عرض جديد: {sess['offer_name']}")

    kb = [
        [InlineKeyboardButton("➕ إضافة عرض آخر", callback_data="ADM:offer_add")],
        [InlineKeyboardButton("↩️ لوحة التحكم",   callback_data="ADM:home")],
    ]

    photo_status = "✅ مع صورة" if photo_val else "➖ بدون صورة"
    await update.message.reply_text(
        f"✅ *تم إضافة العرض*\n"
        f"┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"🔖  *{sess['offer_name']}*\n"
        f"💰  {sess['offer_price']}\n"
        f"📦  {sess.get('offer_qty','—')}\n"
        f"🖼️  {photo_status}",
        reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown"
    )


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text(MSG_NO_PERMISSION, parse_mode="Markdown")
        return
    if not context.args:
        await update.message.reply_text("الاستخدام:  /broadcast رسالتك هنا")
        return
    msg  = sanitize_text(" ".join(context.args), 1000)

    all_subs = _load_subscribers()
    subscribers.update(all_subs)

    target_users = [sid for sid in subscribers if sid not in ADMIN_IDS]

    ok = fail = 0
    await update.message.reply_text(f"📤 _جاري الإرسال لـ {len(target_users)} مستخدم..._", parse_mode="Markdown")
    for sid in target_users:
        try:
            await context.bot.send_message(sid, msg_broadcast_wrapper(msg), parse_mode="Markdown")
            ok += 1
        except Exception as e:
            logger.warning(f"⚠️ فشل إرسال لـ {sid}: {e}")
            fail += 1
    await update.message.reply_text(
        f"📢 *اكتمل الإرسال*\n\n✅  نجح: {ok}\n❌  فشل: {fail}",
        parse_mode="Markdown"
    )


async def error_handler(update, context):
    import telegram.error as tg_err
    err = context.error
    if isinstance(err, (tg_err.TimedOut, tg_err.NetworkError, tg_err.RetryAfter)):
        logger.warning(f"⚠️ خطأ شبكة: {err}")
        return
    logger.error(f"❌ خطأ غير متوقع: {err}", exc_info=True)



def start_api_server(bot_instance=None, loop=None):
    try:
        from api_server import create_app
        flask_app = create_app()

        if bot_instance and loop:
            flask_app.set_bot_instance(bot_instance, subscribers, loop, _banned_users)

        host = os.environ.get("DASHBOARD_HOST", "0.0.0.0")
        port = int(os.environ.get("PORT", os.environ.get("DASHBOARD_PORT", 5000)))

        t = threading.Thread(
            target=lambda: flask_app.run(host=host, port=port, debug=False, use_reloader=False),
            daemon=True,
            name="FlaskAPI"
        )
        t.start()
        logger.info(f"🌐 Dashboard API يعمل على http://{host}:{port}")
        return flask_app
    except Exception as e:
        logger.error(f"⚠️ تعذّر تشغيل Flask API: {e}")
        return None



def main():
    import asyncio
    from telegram.request import HTTPXRequest

    request = HTTPXRequest(connect_timeout=30, read_timeout=30, write_timeout=30, pool_timeout=30)
    app = ApplicationBuilder().token(TOKEN).request(request).build()

    app.add_handler(CommandHandler("start",     cmd_start))
    app.add_handler(CommandHandler("admin",     cmd_admin))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("ban",       cmd_ban))
    app.add_handler(CommandHandler("unban",     cmd_unban))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(error_handler)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    start_api_server(bot_instance=app.bot, loop=loop)

    print("┌──────────────────────────────────────┐")
    print("│  🤖  بوت الجملة للإكسسوارات          │")
    print("│  ✅  النسخة المربوطة باللوحة تعمل     │")
    print("│  🔒  التوكن محمي في .env              │")
    print("│  🛡️  Rate Limiting فعّال               │")
    print("│  📋  السجلات في bot.log               │")
    print("└──────────────────────────────────────┘")

    loop.run_until_complete(app.run_polling(drop_pending_updates=True, timeout=30))


if __name__ == "__main__":
    import threading
    
    def run_flask_server():
        port = int(os.environ.get("PORT", 10000))
        # استخدام flask_app بدلاً من app
        flask_app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
    
    flask_thread = threading.Thread(target=run_flask_server, daemon=True)
    flask_thread.start()
    
    main()  