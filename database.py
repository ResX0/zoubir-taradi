
import os
import logging
from pymongo import MongoClient
from pymongo.collection import Collection

logger = logging.getLogger(__name__)

MONGODB_URI = os.environ.get("MONGODB_URI", "")

_client = None
_db     = None

def get_db():
    global _client, _db
    if _db is None:
        if not MONGODB_URI:
            raise RuntimeError("❌ MONGODB_URI غير موجود في البيئة!")
        _client = MongoClient(
            MONGODB_URI,
            tls=True,
            tlsAllowInvalidCertificates=True,  
            serverSelectionTimeoutMS=30000,
        )
        _db = _client["botdb"]
        logger.info("✅ متصل بـ MongoDB Atlas")
    return _db



def load_data() -> dict:
    """يرجع dict مثل products_data.json القديم"""
    db   = get_db()
    cats = {}
    for doc in db.categories.find():
        name = doc["name"]
        cats[name] = {
            "icon":     doc.get("icon", "📦"),
            "products": doc.get("products", []),
        }
    return cats

def save_data(data: dict):
    """يحفظ dict كامل في MongoDB"""
    db = get_db()
    for cat_name, cat in data.items():
        db.categories.update_one(
            {"name": cat_name},
            {"$set": {
                "name":     cat_name,
                "icon":     cat.get("icon", "📦"),
                "products": cat.get("products", []),
            }},
            upsert=True
        )
    existing = set(data.keys())
    for doc in db.categories.find({}, {"name": 1}):
        if doc["name"] not in existing:
            db.categories.delete_one({"name": doc["name"]})



def load_users() -> dict:
    db    = get_db()
    users = {}
    for doc in db.users.find():
        uid = str(doc.get("id", doc.get("_id", "")))
        doc.pop("_id", None)
        users[uid] = doc
    return users

def save_users(users: dict):
    db = get_db()
    for uid, user in users.items():
        db.users.update_one(
            {"id": user["id"]},
            {"$set": user},
            upsert=True
        )

def save_user_info(user_id, user_obj, context=None):
    from datetime import datetime
    import re

    def sanitize(text, max_len=50):
        if not text:
            return "—"
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', str(text))
        return text[:max_len].strip()

    db  = get_db()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    existing = db.users.find_one({"id": user_id})
    if not existing:
        db.users.insert_one({
            "id":          user_id,
            "first_name":  sanitize(user_obj.first_name, 50),
            "last_name":   sanitize(user_obj.last_name, 50),
            "username":    sanitize(user_obj.username, 50),
            "joined_date": now,
            "total_orders": 0,
            "last_active": now,
        })
    else:
        db.users.update_one({"id": user_id}, {"$set": {
            "last_active": now,
            "first_name":  sanitize(user_obj.first_name, 50),
            "username":    sanitize(user_obj.username, 50),
        }})



def load_orders() -> dict:
    db     = get_db()
    orders = {}
    for doc in db.orders.find():
        doc.pop("_id", None)
        orders[doc["id"]] = doc
    return orders

def save_orders(orders: dict):
    db = get_db()
    for order_id, order in orders.items():
        db.orders.update_one(
            {"id": order_id},
            {"$set": order},
            upsert=True
        )

def create_order(user_id, user_name, sess) -> str:
    import random
    from datetime import datetime
    order_id = f"ORD-{random.randint(10000, 99999)}"
    items = (
        [{"name": i['name'], "qty": i['qty'], "price": i['price']} for i in sess["cart_items"]]
        if sess.get("mode") == "order_cart"
        else [{"name": sess.get('product_name','—'), "qty": 1, "price": sess.get('product_price','—')}]
    )
    order = {
        "id":            order_id,
        "user_id":       user_id,
        "user_name":     user_name,
        "customer_name": sess.get('cust_name','—'),
        "wilaya":        sess.get('wilaya','—'),
        "phone":         sess.get('phone','—'),
        "items":         items,
        "quantity":      sess.get('quantity','—'),
        "status":        "pending",
        "created_at":    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "confirmed_by":  None,
        "confirmed_at":  None,
    }
    get_db().orders.insert_one(order)
    get_db().users.update_one({"id": user_id}, {"$inc": {"total_orders": 1}})
    return order_id

def update_order_status(order_id, status, confirmed_by=None):
    from datetime import datetime
    update = {"status": status}
    if confirmed_by:
        update["confirmed_by"] = confirmed_by
        update["confirmed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    result = get_db().orders.update_one({"id": order_id}, {"$set": update})
    return result.modified_count > 0



def load_offers() -> list:
    db  = get_db()
    doc = db.config.find_one({"_key": "offers"})
    return doc.get("data", []) if doc else []

def save_offers(offers: list):
    get_db().config.update_one(
        {"_key": "offers"},
        {"$set": {"_key": "offers", "data": offers}},
        upsert=True
    )



def load_banned() -> set:
    db  = get_db()
    doc = db.config.find_one({"_key": "banned"})
    return set(doc.get("data", [])) if doc else set()

def save_banned(banned: set):
    get_db().config.update_one(
        {"_key": "banned"},
        {"$set": {"_key": "banned", "data": list(banned)}},
        upsert=True
    )




def decrease_stock(order_id: str) -> bool:
    """تنقص الـ stock عند تأكيد الطلب"""
    db = get_db()
    order = db.orders.find_one({"id": order_id})
    if not order:
        logger.warning(f"⚠️ decrease_stock: الطلب {order_id} غير موجود")
        return False

    try:
        total_qty = int("".join(filter(str.isdigit, str(order.get("quantity", "1")))) or "1")
    except Exception:
        total_qty = 1

    logger.info(f"📦 decrease_stock: طلب {order_id} — كمية إجمالية: {total_qty}")

    items = order.get("items", [])

    for item in items:
        item_name = item["name"]


        if len(items) > 1:
            item_qty = int(item.get("qty", 1)) * total_qty
        else:
            item_qty = total_qty

        logger.info(f"  ▸ ننقص {item_qty} من [{item_name}]")

        for cat in db.categories.find():
            products = cat.get("products", [])
            updated = False
            for prod in products:
                if prod["name"] == item_name:
                    current_stock = int(prod.get("stock", 0))
                    new_stock = max(0, current_stock - item_qty)
                    prod["stock"] = new_stock
                    updated = True
                    logger.info(f"  ✅ [{item_name}]: {current_stock} → {new_stock}")
            if updated:
                db.categories.update_one(
                    {"name": cat["name"]},
                    {"$set": {"products": products}}
                )

    return True





def get_stats() -> dict:
    from datetime import datetime
    db      = get_db()
    cats    = list(db.categories.find())
    total_prods = sum(len(c.get("products", [])) for c in cats)
    total_orders  = db.orders.count_documents({})
    pending       = db.orders.count_documents({"status": "pending"})
    total_users   = db.users.count_documents({})
    banned_doc    = db.config.find_one({"_key": "banned"})
    banned_count  = len(banned_doc.get("data", [])) if banned_doc else 0
    return {
        "total_users":      total_users,
        "total_orders":     total_orders,
        "pending_orders":   pending,
        "total_products":   total_prods,
        "total_categories": len(cats),
        "banned_count":     banned_count,
        "timestamp":        datetime.now().isoformat(),
    }
