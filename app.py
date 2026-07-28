
from __future__ import annotations
import os
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_sqlalchemy import SQLAlchemy
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret")
database_url = os.environ.get("DATABASE_URL", f"sqlite:///{(BASE_DIR/'customer_payments.db').as_posix()}")
if database_url.startswith("postgres://"):
    database_url = "postgresql+psycopg://" + database_url[len("postgres://"):]
elif database_url.startswith("postgresql://") and "+psycopg" not in database_url:
    database_url = "postgresql+psycopg://" + database_url[len("postgresql://"):]
app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "請先登入。"

PAYMENT_METHODS = ["LINE Pay", "現金", "匯款", "信用卡"]


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    display_name = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="staff")
    active = db.Column(db.Boolean, nullable=False, default=True)

    @property
    def is_active(self): return self.active
    @property
    def is_admin(self): return self.role == "admin"
    def set_password(self, password): self.password_hash = generate_password_hash(password)
    def check_password(self, password): return check_password_hash(self.password_hash, password)


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    pickup_date = db.Column(db.Date, nullable=True, index=True)
    customer_name = db.Column(db.String(120), nullable=False, index=True)
    customer_phone = db.Column(db.String(50))
    order_content = db.Column(db.String(255), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_status = db.Column(db.String(20), nullable=False, default="unpaid", index=True)
    payment_method = db.Column(db.String(30))
    paid_at = db.Column(db.DateTime)
    receiver_name = db.Column(db.String(100))
    note = db.Column(db.Text)
    creator_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    creator = db.relationship("User")


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    action = db.Column(db.String(50), nullable=False)
    order_id = db.Column(db.Integer)
    detail = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    user = db.relationship("User")


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            flash("此功能限管理者使用。", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapped


def parse_amount(raw):
    try:
        value = Decimal(raw)
    except (InvalidOperation, TypeError):
        raise ValueError("金額格式不正確。")
    if value <= 0:
        raise ValueError("金額必須大於 0。")
    return value.quantize(Decimal("0.01"))


def log(action, order_id=None, detail=""):
    db.session.add(AuditLog(user_id=current_user.id, action=action, order_id=order_id, detail=detail))


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
        if user and user.active and user.check_password(request.form.get("password", "")):
            login_user(user)
            return redirect(url_for("dashboard"))
        flash("帳號或密碼錯誤。", "danger")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    today = date.today()
    orders = Order.query.order_by(Order.order_date.desc(), Order.id.desc()).all()
    today_orders = [o for o in orders if o.order_date == today]
    paid_total = sum((Decimal(o.amount) for o in orders if o.payment_status == "paid"), Decimal("0"))
    unpaid_total = sum((Decimal(o.amount) for o in orders if o.payment_status == "unpaid"), Decimal("0"))
    today_total = sum((Decimal(o.amount) for o in today_orders), Decimal("0"))
    return render_template("dashboard.html", orders=orders[:12], paid_total=paid_total,
                           unpaid_total=unpaid_total, today_total=today_total,
                           unpaid_count=sum(o.payment_status=="unpaid" for o in orders))


@app.route("/orders")
@login_required
def orders():
    status = request.args.get("status", "")
    keyword = request.args.get("keyword", "").strip()
    q = Order.query
    if status in {"paid", "unpaid"}:
        q = q.filter_by(payment_status=status)
    if keyword:
        q = q.filter(db.or_(Order.customer_name.contains(keyword),
                            Order.customer_phone.contains(keyword),
                            Order.order_content.contains(keyword)))
    rows = q.order_by(Order.order_date.desc(), Order.id.desc()).all()
    return render_template("orders.html", rows=rows, status=status, keyword=keyword)


@app.route("/orders/new", methods=["GET", "POST"])
@login_required
def order_new():
    if request.method == "POST":
        try:
            status = request.form.get("payment_status", "unpaid")
            method = request.form.get("payment_method", "") if status == "paid" else None
            if status == "paid" and method not in PAYMENT_METHODS:
                raise ValueError("請選擇付款方式。")
            order = Order(
                order_date=datetime.strptime(request.form["order_date"], "%Y-%m-%d").date(),
                pickup_date=datetime.strptime(request.form["pickup_date"], "%Y-%m-%d").date() if request.form.get("pickup_date") else None,
                customer_name=request.form.get("customer_name", "").strip(),
                customer_phone=request.form.get("customer_phone", "").strip(),
                order_content=request.form.get("order_content", "").strip(),
                amount=parse_amount(request.form["amount"]),
                payment_status=status,
                payment_method=method,
                paid_at=datetime.now() if status == "paid" else None,
                receiver_name=current_user.display_name if status == "paid" else None,
                note=request.form.get("note", "").strip(),
                creator_id=current_user.id
            )
            if not order.customer_name or not order.order_content:
                raise ValueError("客戶姓名與訂購內容不可空白。")
            db.session.add(order)
            db.session.flush()
            log("新增訂單", order.id, f"{order.customer_name} / {order.amount}")
            db.session.commit()
            flash("訂單已新增。", "success")
            return redirect(url_for("orders"))
        except (ValueError, KeyError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("order_form.html", order=None, methods=PAYMENT_METHODS, today=date.today().isoformat())


@app.route("/orders/<int:order_id>/edit", methods=["GET", "POST"])
@login_required
def order_edit(order_id):
    order = db.get_or_404(Order, order_id)
    if request.method == "POST":
        try:
            old_status = order.payment_status
            status = request.form.get("payment_status", "unpaid")
            method = request.form.get("payment_method", "") if status == "paid" else None
            if status == "paid" and method not in PAYMENT_METHODS:
                raise ValueError("請選擇付款方式。")
            order.order_date = datetime.strptime(request.form["order_date"], "%Y-%m-%d").date()
            order.pickup_date = datetime.strptime(request.form["pickup_date"], "%Y-%m-%d").date() if request.form.get("pickup_date") else None
            order.customer_name = request.form.get("customer_name", "").strip()
            order.customer_phone = request.form.get("customer_phone", "").strip()
            order.order_content = request.form.get("order_content", "").strip()
            order.amount = parse_amount(request.form["amount"])
            order.payment_status = status
            order.payment_method = method
            order.note = request.form.get("note", "").strip()
            if status == "paid" and old_status != "paid":
                order.paid_at = datetime.now()
                order.receiver_name = current_user.display_name
            elif status == "unpaid":
                order.paid_at = None
                order.receiver_name = None
            log("修改訂單", order.id, f"{order.customer_name} / {status}")
            db.session.commit()
            flash("訂單已更新。", "success")
            return redirect(url_for("orders"))
        except (ValueError, KeyError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("order_form.html", order=order, methods=PAYMENT_METHODS, today=date.today().isoformat())


@app.route("/orders/<int:order_id>/mark-paid", methods=["POST"])
@login_required
def mark_paid(order_id):
    order = db.get_or_404(Order, order_id)
    method = request.form.get("payment_method")
    if method not in PAYMENT_METHODS:
        flash("請選擇付款方式。", "danger")
        return redirect(url_for("orders"))
    order.payment_status = "paid"
    order.payment_method = method
    order.paid_at = datetime.now()
    order.receiver_name = current_user.display_name
    log("確認收款", order.id, f"{method} / {order.amount}")
    db.session.commit()
    flash("已標記為已付款。", "success")
    return redirect(url_for("orders"))


@app.route("/orders/<int:order_id>/mark-unpaid", methods=["POST"])
@login_required
def mark_unpaid(order_id):
    order = db.get_or_404(Order, order_id)
    order.payment_status = "unpaid"
    order.payment_method = None
    order.paid_at = None
    order.receiver_name = None
    log("改為未付款", order.id, f"{order.customer_name} / {order.amount}")
    db.session.commit()
    flash("已改為未付款。", "success")
    return redirect(url_for("orders"))


@app.route("/users")
@admin_required
def users():
    return render_template("users.html", users=User.query.order_by(User.id).all())


@app.route("/users/new", methods=["GET", "POST"])
@admin_required
def user_new():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        display_name = request.form.get("display_name", "").strip()
        password = request.form.get("password", "")
        if not username or not display_name or len(password) < 6:
            flash("帳號、姓名不可空白，密碼至少 6 碼。", "danger")
        elif User.query.filter_by(username=username).first():
            flash("帳號已存在。", "danger")
        else:
            user = User(username=username, display_name=display_name,
                        role=request.form.get("role", "staff"))
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("使用者已新增。", "success")
            return redirect(url_for("users"))
    return render_template("user_form.html")


@app.route("/audit")
@admin_required
def audit():
    return render_template("audit.html", logs=AuditLog.query.order_by(AuditLog.id.desc()).limit(500).all())


with app.app_context():
    db.create_all()
    if not User.query.filter_by(username="admin").first():
        admin = User(username="admin", display_name="管理者", role="admin")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
