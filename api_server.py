"""
╔══════════════════════════════════════════════╗
║   🌐  API Server — بوت الجملة للإكسسوارات   ║
║   محلي الآن ← جاهز للنشر الدولي لاحقاً     ║
╚══════════════════════════════════════════════╝

التثبيت:
    pip install flask flask-cors

التشغيل (مع البوت تلقائياً عند main()):
    python bot.py
"""

import json
import os
import functools
import logging
from datetime import datetime

try:
    from flask import Flask, jsonify, request, abort
    from flask_cors import CORS
except ImportError:
    raise RuntimeError(
        "❌ مكتبات Flask غير موجودة!\n"
        "نفّذ:  pip install flask flask-cors"
    )

logger = logging.getLogger(__name__)

API_KEY       = os.environ.get("DASHBOARD_API_KEY", "change-me-in-production")
FLASK_PORT    = int(os.environ.get("DASHBOARD_PORT", 5000))
FLASK_HOST    = os.environ.get("DASHBOARD_HOST", "0.0.0.0")

DATA_FILE     = "products_data.json"
USERS_FILE    = "users_data.json"
ORDERS_FILE   = "orders_data.json"
OFFERS_FILE   = "offers_data.json"
BANNED_FILE   = "banned_users.json"


def _load(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

def require_key(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        key = request.headers.get("X-API-Key", "")
        if key != API_KEY:
            logger.warning(f"🚫 محاولة وصول غير مصرحة من {request.remote_addr}")
            abort(401)
        return f(*args, **kwargs)
    return decorated


def create_app() -> Flask:
    app = Flask(__name__)
    CORS(app, resources={r"/api/*": {"origins": "*"}})

    @app.route("/")
    def home():
        return "Bot is running"

    @app.after_request
    def no_cache(resp):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.route("/api/stats")
    @require_key
    def api_stats():
        orders  = _load(ORDERS_FILE,  {})
        users   = _load(USERS_FILE,   {})
        banned  = _load(BANNED_FILE,  [])
        cats    = _load(DATA_FILE,    {})
        total_prods = sum(len(c.get("products", [])) for c in cats.values())
        pending = sum(1 for o in orders.values() if o.get("status") == "pending")
        return jsonify({
            "total_users":    len(users),
            "total_orders":   len(orders),
            "pending_orders": pending,
            "total_products": total_prods,
            "total_categories": len(cats),
            "banned_count":   len(banned),
            "timestamp":      datetime.now().isoformat(),
        })

    @app.route("/api/orders")
    @require_key
    def api_orders():
        orders = _load(ORDERS_FILE, {})
        lst = sorted(orders.values(),
                     key=lambda x: x.get("created_at", ""),
                     reverse=True)
        return jsonify(lst)

    @app.route("/api/orders/<order_id>/confirm", methods=["POST"])
    @require_key
    def api_confirm_order(order_id):
        orders = _load(ORDERS_FILE, {})
        if order_id not in orders:
            return jsonify({"error": "الطلب غير موجود"}), 404
        if orders[order_id]["status"] != "pending":
            return jsonify({"error": "الطلب تمت معالجته مسبقاً"}), 409
        orders[order_id]["status"]       = "confirmed"
        orders[order_id]["confirmed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        orders[order_id]["confirmed_by"] = "dashboard"
        _save(ORDERS_FILE, orders)
        logger.info(f"✅ طلب مؤكّد من اللوحة: {order_id}")
        return jsonify({"ok": True, "order_id": order_id})

    @app.route("/api/orders/<order_id>/cancel", methods=["POST"])
    @require_key
    def api_cancel_order(order_id):
        orders = _load(ORDERS_FILE, {})
        if order_id not in orders:
            return jsonify({"error": "الطلب غير موجود"}), 404
        if orders[order_id]["status"] != "pending":
            return jsonify({"error": "الطلب تمت معالجته مسبقاً"}), 409
        orders[order_id]["status"]      = "cancelled"
        orders[order_id]["cancelled_at"]= datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save(ORDERS_FILE, orders)
        logger.info(f"❌ طلب ملغى من اللوحة: {order_id}")
        return jsonify({"ok": True, "order_id": order_id})

    @app.route("/api/orders/<order_id>", methods=["DELETE"])
    @require_key
    def api_delete_order(order_id):
        orders = _load(ORDERS_FILE, {})
        if order_id not in orders:
            return jsonify({"error": "الطلب غير موجود"}), 404
        del orders[order_id]
        _save(ORDERS_FILE, orders)
        logger.info(f"🗑️ طلب محذوف من اللوحة: {order_id}")
        return jsonify({"ok": True, "order_id": order_id})

    @app.route("/api/products")
    @require_key
    def api_products():
        cats = _load(DATA_FILE, {})
        result = []
        for cat_name, cat in cats.items():
            for i, p in enumerate(cat.get("products", [])):
                result.append({
                    **p,
                    "category": cat_name,
                    "cat_icon": cat.get("icon", "📦"),
                    "_idx": i,
                })
        return jsonify(result)

    @app.route("/api/products", methods=["POST"])
    @require_key
    def api_add_product():
        data = request.get_json(silent=True) or {}
        required = ["name", "price", "min_qty", "description", "category"]
        for field in required:
            if not data.get(field, "").strip():
                return jsonify({"error": f"الحقل مطلوب: {field}"}), 400

        cats     = _load(DATA_FILE, {})
        cat_name = data["category"].strip()
        if cat_name not in cats:
            icon = cat_name.split()[0] if cat_name.split() else "📦"
            cats[cat_name] = {"icon": icon, "products": []}

        cats[cat_name]["products"].append({
            "name":        data["name"].strip()[:100],
            "price":       data["price"].strip()[:50],
            "min_qty":     data["min_qty"].strip()[:50],
            "description": data["description"].strip()[:500],
            "photo":       data.get("photo", "").strip(),
        })
        _save(DATA_FILE, cats)
        logger.info(f"➕ منتج جديد من اللوحة: {data['name']} في {cat_name}")
        return jsonify({"ok": True}), 201

    @app.route("/api/products/<cat_name>/<int:prod_idx>", methods=["DELETE"])
    @require_key
    def api_delete_product(cat_name, prod_idx):
        cats = _load(DATA_FILE, {})
        if cat_name not in cats:
            return jsonify({"error": "القسم غير موجود"}), 404
        prods = cats[cat_name]["products"]
        if prod_idx >= len(prods):
            return jsonify({"error": "المنتج غير موجود"}), 404
        name = prods.pop(prod_idx)["name"]
        _save(DATA_FILE, cats)
        logger.info(f"🗑️ منتج محذوف من اللوحة: {name}")
        return jsonify({"ok": True, "deleted": name})

    @app.route("/api/users")
    @require_key
    def api_users():
        users  = _load(USERS_FILE,  {})
        orders = _load(ORDERS_FILE, {})
        
        # احسب الطلبات الفعلية لكل مستخدم من orders مباشرة
        order_counts = {}
        for o in orders.values():
            uid = str(o.get("user_id", ""))
            if uid:
                order_counts[uid] = order_counts.get(uid, 0) + 1
        
        lst = sorted(users.values(),
                    key=lambda x: x.get("joined_date", ""),
                    reverse=True)
        
        # استبدل total_orders بالعدد الحقيقي
        for u in lst:
            u["total_orders"] = order_counts.get(str(u["id"]), 0)
        
        return jsonify(lst)

    @app.route("/api/banned")
    @require_key
    def api_banned():
        banned = _load(BANNED_FILE, [])
        users  = _load(USERS_FILE,  {})
        result = []
        for uid in banned:
            u = users.get(str(uid), {})
            result.append({
                "id":         uid,
                "first_name": u.get("first_name", "—"),
                "username":   u.get("username",   "—"),
            })
        return jsonify(result)

    @app.route("/api/banned/<int:user_id>", methods=["DELETE"])
    @require_key
    def api_unban(user_id):
        banned = set(_load(BANNED_FILE, []))
        if user_id not in banned:
            return jsonify({"error": "المستخدم غير محظور"}), 404
        banned.discard(user_id)
        _save(BANNED_FILE, list(banned))
        
        # ← تحديث الذاكرة فوراً ✅
        live_set = _bot_ref.get("banned_set")
        if live_set is not None:
            live_set.discard(user_id)
        
        logger.info(f"✅ رُفع الحظر فوراً من اللوحة: {user_id}")
        return jsonify({"ok": True})

    
    @app.route("/api/banned", methods=["POST"])
    @require_key
    def api_ban():
        data    = request.get_json(silent=True) or {}
        user_id = data.get("user_id")
        if not user_id or not isinstance(user_id, int):
            return jsonify({"error": "user_id مطلوب"}), 400
        
        # ← تحديث الملف
        banned = set(_load(BANNED_FILE, []))
        banned.add(user_id)
        _save(BANNED_FILE, list(banned))
        
        # ← تحديث الذاكرة فوراً ✅
        live_set = _bot_ref.get("banned_set")
        if live_set is not None:
            live_set.add(user_id)
        
        logger.info(f"🔨 حظر فوري من اللوحة: {user_id}")
        return jsonify({"ok": True})

    @app.route("/api/offers")
    @require_key
    def api_offers():
        return jsonify(_load(OFFERS_FILE, []))

    @app.route("/api/offers", methods=["POST"])
    @require_key
    def api_add_offer():
        data = request.get_json(silent=True) or {}
        if not data.get("name") or not data.get("price") or not data.get("qty"):
            return jsonify({"error": "name, price, qty مطلوبة"}), 400
        offers = _load(OFFERS_FILE, [])
        if len(offers) >= 50:
            return jsonify({"error": "الحد الأقصى 50 عرض"}), 400
        offers.append({
            "name":      data["name"].strip()[:100],
            "price":     data["price"].strip()[:50],
            "old_price": data.get("old_price", "").strip()[:50],
            "qty":       data["qty"].strip()[:50],
        })
        _save(OFFERS_FILE, offers)
        return jsonify({"ok": True}), 201

    @app.route("/api/offers/<int:idx>", methods=["DELETE"])
    @require_key
    def api_delete_offer(idx):
        offers = _load(OFFERS_FILE, [])
        if idx >= len(offers):
            return jsonify({"error": "العرض غير موجود"}), 404
        name = offers.pop(idx)["name"]
        _save(OFFERS_FILE, offers)
        return jsonify({"ok": True, "deleted": name})

    # ══════════════════════════════════════════
    # 📢  إشعار جماعي  ← هنا التعديل الرئيسي
    # ══════════════════════════════════════════
    _bot_ref = {"bot": None, "subscribers": set(), "loop": None, "banned_set": None}

    @app.route("/api/broadcast", methods=["POST"])
    @require_key
    def api_broadcast():
        import asyncio

        data = request.get_json(silent=True) or {}
        msg  = data.get("message", "").strip()
        if not msg:
            return jsonify({"error": "الرسالة فارغة"}), 400
        if len(msg) > 1000:
            return jsonify({"error": "الرسالة تتجاوز 1000 حرف"}), 400

        bot   = _bot_ref["bot"]
        subs  = _bot_ref["subscribers"]

        if bot is None:
            users = _load(USERS_FILE, {})
            return jsonify({
                "ok": False,
                "info": "البوت غير متصل بعد — شغّل bot.py",
                "would_send_to": len(users)
            })

        ok = fail = 0
        full_msg = f"📢 *إشعار من المتجر*\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n{msg}"

        async def _send_all():
            nonlocal ok, fail
            for sid in list(subs):
                try:
                    await bot.send_message(sid, full_msg, parse_mode="Markdown")
                    ok += 1
                except Exception as e:
                    logger.warning(f"فشل إرسال لـ {sid}: {e}")
                    fail += 1

        # ── استخدام الـ loop الصحيح المُمرَّر من bot.py ──
        loop = _bot_ref.get("loop")
        if not loop or not loop.is_running():
            return jsonify({"ok": False, "error": "البوت غير مستعد بعد — الـ loop غير نشط"}), 500

        future = asyncio.run_coroutine_threadsafe(_send_all(), loop)
        try:
            future.result(timeout=60)
        except Exception as e:
            logger.error(f"Broadcast error: {e}")
            return jsonify({"ok": False, "error": str(e)}), 500

        logger.info(f"📢 بث من اللوحة — نجح: {ok}، فشل: {fail}")
        return jsonify({"ok": True, "sent": ok, "failed": fail})

    app.set_bot_instance = lambda bot, subs, loop=None, banned_set=None: _bot_ref.update({
    "bot": bot,
    "subscribers": subs,
    "loop": loop,
    "banned_set": banned_set  
    })

    @app.route("/api/health")
    def health():
        return jsonify({
            "status": "ok",
            "timestamp": datetime.now().isoformat(),
            "version": "1.0.0"
        })

    @app.route("/api/debug/products")
    def debug_products():
        cats = _load(DATA_FILE, {})
        return jsonify(cats)

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    flask_app = create_app()
    print(f"🌐 API Server يعمل على http://{FLASK_HOST}:{FLASK_PORT}")
    flask_app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False)