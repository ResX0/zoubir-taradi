"""
╔══════════════════════════════════════════════╗
║   🌐  API Server — بوت الجملة للإكسسوارات   ║
║   MongoDB Atlas ← بيانات دائمة ✅            ║
╚══════════════════════════════════════════════╝
"""

import os
import functools
import logging
from datetime import datetime

try:
    from flask import Flask, jsonify, request, abort
    from flask_cors import CORS
except ImportError:
    raise RuntimeError("❌ pip install flask flask-cors")

from database import (
    load_data, save_data,
    load_users, save_users,
    load_orders, save_orders,
    load_offers, save_offers,
    load_banned, save_banned,
    get_stats,
)

logger = logging.getLogger(__name__)

API_KEY    = os.environ.get("DASHBOARD_API_KEY", "change-me-in-production")
FLASK_PORT = int(os.environ.get("DASHBOARD_PORT", 5000))
FLASK_HOST = os.environ.get("DASHBOARD_HOST", "0.0.0.0")


def require_key(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        key = request.headers.get("X-API-Key", "")
        if key != API_KEY:
            logger.warning(f"🚫 وصول غير مصرح من {request.remote_addr}")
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

    # ══════════════════════════════════════════
    @app.route("/api/stats")
    @require_key
    def api_stats():
        return jsonify(get_stats())

    # ══════════════════════════════════════════
    @app.route("/api/orders")
    @require_key
    def api_orders():
        orders = load_orders()
        lst = sorted(orders.values(),
                     key=lambda x: x.get("created_at", ""),
                     reverse=True)
        return jsonify(lst)

    @app.route("/api/orders/<order_id>/confirm", methods=["POST"])
    @require_key
    def api_confirm_order(order_id):
        orders = load_orders()
        if order_id not in orders:
            return jsonify({"error": "الطلب غير موجود"}), 404
        if orders[order_id]["status"] != "pending":
            return jsonify({"error": "الطلب تمت معالجته مسبقاً"}), 409
        from database import update_order_status
        update_order_status(order_id, "confirmed", "dashboard")
        return jsonify({"ok": True, "order_id": order_id})

    @app.route("/api/orders/<order_id>/cancel", methods=["POST"])
    @require_key
    def api_cancel_order(order_id):
        orders = load_orders()
        if order_id not in orders:
            return jsonify({"error": "الطلب غير موجود"}), 404
        if orders[order_id]["status"] != "pending":
            return jsonify({"error": "الطلب تمت معالجته مسبقاً"}), 409
        from database import update_order_status
        update_order_status(order_id, "cancelled")
        return jsonify({"ok": True, "order_id": order_id})

    @app.route("/api/orders/<order_id>", methods=["DELETE"])
    @require_key
    def api_delete_order(order_id):
        from database import get_db
        result = get_db().orders.delete_one({"id": order_id})
        if result.deleted_count == 0:
            return jsonify({"error": "الطلب غير موجود"}), 404
        return jsonify({"ok": True, "order_id": order_id})

    # ══════════════════════════════════════════
    @app.route("/api/products")
    @require_key
    def api_products():
        cats   = load_data()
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
        cats     = load_data()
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
        save_data(cats)
        return jsonify({"ok": True}), 201

    @app.route("/api/products/<cat_name>/<int:prod_idx>", methods=["DELETE"])
    @require_key
    def api_delete_product(cat_name, prod_idx):
        cats = load_data()
        if cat_name not in cats:
            return jsonify({"error": "القسم غير موجود"}), 404
        prods = cats[cat_name]["products"]
        if prod_idx >= len(prods):
            return jsonify({"error": "المنتج غير موجود"}), 404
        name = prods.pop(prod_idx)["name"]
        save_data(cats)
        return jsonify({"ok": True, "deleted": name})

    @app.route("/api/products/<cat_name>/<int:prod_idx>", methods=["PUT"])
    @require_key
    def api_edit_product(cat_name, prod_idx):
        data  = request.get_json(silent=True) or {}
        cats  = load_data()
        if cat_name not in cats:
            return jsonify({"error": "القسم غير موجود"}), 404
        prods = cats[cat_name]["products"]
        if prod_idx >= len(prods):
            return jsonify({"error": "المنتج غير موجود"}), 404
        for field in ["name", "price", "min_qty", "description", "photo"]:
            if field in data:
                prods[prod_idx][field] = data[field]
        save_data(cats)
        return jsonify({"ok": True})

    # ══════════════════════════════════════════
    @app.route("/api/users")
    @require_key
    def api_users():
        users  = load_users()
        orders = load_orders()
        order_counts = {}
        for o in orders.values():
            uid = str(o.get("user_id", ""))
            if uid:
                order_counts[uid] = order_counts.get(uid, 0) + 1
        lst = sorted(users.values(),
                     key=lambda x: x.get("joined_date", ""),
                     reverse=True)
        for u in lst:
            u["total_orders"] = order_counts.get(str(u["id"]), 0)
        return jsonify(lst)

    # ══════════════════════════════════════════
    @app.route("/api/banned")
    @require_key
    def api_banned():
        banned = load_banned()
        users  = load_users()
        result = []
        for uid in banned:
            u = users.get(str(uid), {})
            result.append({
                "id":         uid,
                "first_name": u.get("first_name", "—"),
                "username":   u.get("username",   "—"),
            })
        return jsonify(result)

    @app.route("/api/banned", methods=["POST"])
    @require_key
    def api_ban():
        data    = request.get_json(silent=True) or {}
        user_id = data.get("user_id")
        if not user_id or not isinstance(user_id, int):
            return jsonify({"error": "user_id مطلوب"}), 400
        banned = load_banned()
        banned.add(user_id)
        save_banned(banned)
        live_set = _bot_ref.get("banned_set")
        if live_set is not None:
            live_set.add(user_id)
        return jsonify({"ok": True})

    @app.route("/api/banned/<int:user_id>", methods=["DELETE"])
    @require_key
    def api_unban(user_id):
        banned = load_banned()
        if user_id not in banned:
            return jsonify({"error": "المستخدم غير محظور"}), 404
        banned.discard(user_id)
        save_banned(banned)
        live_set = _bot_ref.get("banned_set")
        if live_set is not None:
            live_set.discard(user_id)
        return jsonify({"ok": True})

    # ══════════════════════════════════════════
    @app.route("/api/offers")
    @require_key
    def api_offers():
        return jsonify(load_offers())

    @app.route("/api/offers", methods=["POST"])
    @require_key
    def api_add_offer():
        data = request.get_json(silent=True) or {}
        if not data.get("name") or not data.get("price") or not data.get("qty"):
            return jsonify({"error": "name, price, qty مطلوبة"}), 400
        offers = load_offers()
        if len(offers) >= 50:
            return jsonify({"error": "الحد الأقصى 50 عرض"}), 400
        offers.append({
            "name":      data["name"].strip()[:100],
            "price":     data["price"].strip()[:50],
            "old_price": data.get("old_price", "").strip()[:50],
            "qty":       data["qty"].strip()[:50],
        })
        save_offers(offers)
        return jsonify({"ok": True}), 201

    @app.route("/api/offers/<int:idx>", methods=["DELETE"])
    @require_key
    def api_delete_offer(idx):
        offers = load_offers()
        if idx >= len(offers):
            return jsonify({"error": "العرض غير موجود"}), 404
        name = offers.pop(idx)["name"]
        save_offers(offers)
        return jsonify({"ok": True, "deleted": name})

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
        bot  = _bot_ref["bot"]
        subs = _bot_ref["subscribers"]
        if bot is None:
            users = load_users()
            return jsonify({"ok": False, "info": "البوت غير متصل", "would_send_to": len(users)})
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
        loop = _bot_ref.get("loop")
        if not loop or not loop.is_running():
            return jsonify({"ok": False, "error": "الـ loop غير نشط"}), 500
        future = asyncio.run_coroutine_threadsafe(_send_all(), loop)
        try:
            future.result(timeout=60)
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500
        return jsonify({"ok": True, "sent": ok, "failed": fail})

    app.set_bot_instance = lambda bot, subs, loop=None, banned_set=None: _bot_ref.update({
        "bot": bot, "subscribers": subs, "loop": loop, "banned_set": banned_set
    })

    @app.route("/api/health")
    def health():
        return jsonify({"status": "ok", "timestamp": datetime.now().isoformat(), "version": "2.0.0"})

    @app.route("/api/debug/products")
    def debug_products():
        cats = load_data()
        return jsonify(cats)

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    flask_app = create_app()
    flask_app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False)