from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from uuid import uuid4

from flask import (
    Flask, abort, flash, redirect, render_template, request,
    send_from_directory, url_for
)
from flask_login import (
    LoginManager, UserMixin, current_user, login_required,
    login_user, logout_user
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", BASE_DIR / "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'drink_accounts.db').as_posix()}"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "請先登入。"

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "pdf", "webp"}


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    display_name = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="staff")  # admin/manager/staff
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    @property
    def is_active(self):
        return self.active

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_manager(self):
        return self.role in {"admin", "manager"}

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Supplier(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False, index=True)
    contact_person = db.Column(db.String(100))
    phone = db.Column(db.String(50))
    line_id = db.Column(db.String(100))
    tax_id = db.Column(db.String(30))
    bank_name = db.Column(db.String(100))
    bank_account = db.Column(db.String(100))
    payment_terms = db.Column(db.String(100))
    note = db.Column(db.Text)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    invoices = db.relationship("Payable", backref="supplier", lazy=True)


class Payable(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"), nullable=False)
    invoice_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    due_date = db.Column(db.Date, nullable=True, index=True)
    invoice_no = db.Column(db.String(100))
    item_summary = db.Column(db.String(255), nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    attachment = db.Column(db.String(255))
    note = db.Column(db.Text)
    creator_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    confirmed = db.Column(db.Boolean, nullable=False, default=False)
    version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    creator = db.relationship("User")
    payments = db.relationship(
        "Payment", backref="payable", lazy=True,
        cascade="all, delete-orphan"
    )

    @property
    def paid_amount(self):
        return sum((p.amount for p in self.payments), Decimal("0.00"))

    @property
    def balance(self):
        return Decimal(self.amount) - Decimal(self.paid_amount)

    @property
    def status(self):
        if self.balance <= 0:
            return "paid"
        if self.due_date and self.due_date < date.today():
            return "overdue"
        if self.paid_amount > 0:
            return "partial"
        return "unpaid"


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    payable_id = db.Column(db.Integer, db.ForeignKey("payable.id"), nullable=False)
    payment_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    method = db.Column(db.String(50), nullable=False)
    account_last5 = db.Column(db.String(10))
    attachment = db.Column(db.String(255))
    supplier_confirmed = db.Column(db.Boolean, nullable=False, default=False)
    confirmer_name = db.Column(db.String(100))
    note = db.Column(db.Text)
    creator_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    creator = db.relationship("User")


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    action = db.Column(db.String(50), nullable=False)
    target_type = db.Column(db.String(50), nullable=False)
    target_id = db.Column(db.Integer)
    detail = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    user = db.relationship("User")


@login_manager.user_loader
def load_user(user_id: str):
    return db.session.get(User, int(user_id))


def manager_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_manager:
            flash("此功能限店長或管理者使用。", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            flash("此功能限管理者使用。", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapped


def money(raw: str) -> Decimal:
    try:
        value = Decimal(raw)
    except (InvalidOperation, TypeError):
        raise ValueError("金額格式不正確。")
    if value <= 0:
        raise ValueError("金額必須大於 0。")
    return value.quantize(Decimal("0.01"))


def save_upload(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    ext = file_storage.filename.rsplit(".", 1)[-1].lower() if "." in file_storage.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("附件僅支援 JPG、PNG、WEBP 或 PDF。")
    filename = f"{uuid4().hex}.{ext}"
    file_storage.save(UPLOAD_DIR / filename)
    return filename


def log_action(action, target_type, target_id=None, detail=None):
    db.session.add(AuditLog(
        user_id=current_user.id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
    ))


def can_edit_payable(payable: Payable):
    if current_user.is_manager:
        return True
    return payable.creator_id == current_user.id and not payable.confirmed


@app.route("/manifest.json")
def manifest():
    return send_from_directory(BASE_DIR / "static", "manifest.json")


@app.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/")
@login_required
def dashboard():
    month = request.args.get("month", date.today().strftime("%Y-%m"))
    try:
        start = datetime.strptime(month + "-01", "%Y-%m-%d").date()
    except ValueError:
        start = date.today().replace(day=1)
        month = start.strftime("%Y-%m")
    end = date(start.year + (start.month == 12), 1 if start.month == 12 else start.month + 1, 1)

    payables = Payable.query.filter(
        Payable.invoice_date >= start, Payable.invoice_date < end
    ).all()
    payments = Payment.query.filter(
        Payment.payment_date >= start, Payment.payment_date < end
    ).all()

    total_payable = sum((Decimal(p.amount) for p in payables), Decimal("0"))
    total_paid = sum((Decimal(p.amount) for p in payments), Decimal("0"))
    outstanding = sum((p.balance for p in Payable.query.all() if p.balance > 0), Decimal("0"))
    overdue = sum((p.balance for p in Payable.query.all() if p.status == "overdue"), Decimal("0"))

    due_soon = Payable.query.filter(Payable.due_date.isnot(None)).order_by(Payable.due_date).all()
    due_soon = [p for p in due_soon if p.balance > 0][:10]

    supplier_rows = []
    for supplier in Supplier.query.filter_by(active=True).order_by(Supplier.name).all():
        balance = sum((p.balance for p in supplier.invoices if p.balance > 0), Decimal("0"))
        if balance > 0:
            supplier_rows.append((supplier, balance))

    recent_payments = Payment.query.order_by(Payment.payment_date.desc(), Payment.id.desc()).limit(10).all()

    return render_template(
        "dashboard.html",
        month=month,
        total_payable=total_payable,
        total_paid=total_paid,
        outstanding=outstanding,
        overdue=overdue,
        due_soon=due_soon,
        supplier_rows=supplier_rows,
        recent_payments=recent_payments,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if user and user.active and user.check_password(password):
            login_user(user)
            db.session.commit()
            return redirect(url_for("dashboard"))
        flash("帳號或密碼錯誤，或帳號已停用。", "danger")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/suppliers")
@login_required
def suppliers():
    rows = Supplier.query.order_by(Supplier.active.desc(), Supplier.name).all()
    return render_template("suppliers.html", rows=rows)


@app.route("/suppliers/new", methods=["GET", "POST"])
@manager_required
def supplier_new():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("廠商名稱不可空白。", "danger")
        elif Supplier.query.filter_by(name=name).first():
            flash("此廠商已存在。", "danger")
        else:
            supplier = Supplier(
                name=name,
                contact_person=request.form.get("contact_person", "").strip(),
                phone=request.form.get("phone", "").strip(),
                line_id=request.form.get("line_id", "").strip(),
                tax_id=request.form.get("tax_id", "").strip(),
                bank_name=request.form.get("bank_name", "").strip(),
                bank_account=request.form.get("bank_account", "").strip(),
                payment_terms=request.form.get("payment_terms", "").strip(),
                note=request.form.get("note", "").strip(),
            )
            db.session.add(supplier)
            db.session.flush()
            log_action("create", "supplier", supplier.id, supplier.name)
            db.session.commit()
            flash("廠商已新增。", "success")
            return redirect(url_for("suppliers"))
    return render_template("supplier_form.html", supplier=None)


@app.route("/suppliers/<int:supplier_id>")
@login_required
def supplier_detail(supplier_id):
    supplier = db.get_or_404(Supplier, supplier_id)
    payables = Payable.query.filter_by(supplier_id=supplier.id).order_by(Payable.invoice_date.desc()).all()
    return render_template("supplier_detail.html", supplier=supplier, payables=payables)


@app.route("/suppliers/<int:supplier_id>/edit", methods=["GET", "POST"])
@manager_required
def supplier_edit(supplier_id):
    supplier = db.get_or_404(Supplier, supplier_id)
    if request.method == "POST":
        supplier.name = request.form.get("name", "").strip()
        supplier.contact_person = request.form.get("contact_person", "").strip()
        supplier.phone = request.form.get("phone", "").strip()
        supplier.line_id = request.form.get("line_id", "").strip()
        supplier.tax_id = request.form.get("tax_id", "").strip()
        supplier.bank_name = request.form.get("bank_name", "").strip()
        supplier.bank_account = request.form.get("bank_account", "").strip()
        supplier.payment_terms = request.form.get("payment_terms", "").strip()
        supplier.note = request.form.get("note", "").strip()
        supplier.active = request.form.get("active") == "on"
        log_action("update", "supplier", supplier.id, supplier.name)
        db.session.commit()
        flash("廠商資料已更新。", "success")
        return redirect(url_for("suppliers"))
    return render_template("supplier_form.html", supplier=supplier)


@app.route("/payables")
@login_required
def payables():
    q = Payable.query
    supplier_id = request.args.get("supplier_id", type=int)
    status = request.args.get("status", "")
    keyword = request.args.get("keyword", "").strip()

    if supplier_id:
        q = q.filter_by(supplier_id=supplier_id)
    if keyword:
        q = q.filter(db.or_(
            Payable.invoice_no.contains(keyword),
            Payable.item_summary.contains(keyword),
            Payable.note.contains(keyword)
        ))

    rows = q.order_by(Payable.invoice_date.desc(), Payable.id.desc()).all()
    if status:
        rows = [r for r in rows if r.status == status]

    return render_template(
        "payables.html",
        rows=rows,
        suppliers=Supplier.query.filter_by(active=True).order_by(Supplier.name).all(),
        selected_supplier=supplier_id,
        status=status,
        keyword=keyword,
    )


@app.route("/payables/new", methods=["GET", "POST"])
@login_required
def payable_new():
    suppliers = Supplier.query.filter_by(active=True).order_by(Supplier.name).all()
    if request.method == "POST":
        try:
            payable = Payable(
                supplier_id=int(request.form["supplier_id"]),
                invoice_date=datetime.strptime(request.form["invoice_date"], "%Y-%m-%d").date(),
                due_date=datetime.strptime(request.form["due_date"], "%Y-%m-%d").date()
                    if request.form.get("due_date") else None,
                invoice_no=request.form.get("invoice_no", "").strip(),
                item_summary=request.form.get("item_summary", "").strip(),
                amount=money(request.form["amount"]),
                note=request.form.get("note", "").strip(),
                attachment=save_upload(request.files.get("attachment")),
                creator_id=current_user.id,
            )
            if not payable.item_summary:
                raise ValueError("品項摘要不可空白。")
            db.session.add(payable)
            db.session.flush()
            log_action("create", "payable", payable.id, f"{payable.item_summary} / {payable.amount}")
            db.session.commit()
            flash("應付款已新增。", "success")
            return redirect(url_for("payables"))
        except (ValueError, KeyError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("payable_form.html", payable=None, suppliers=suppliers, today=date.today().isoformat())


@app.route("/payables/<int:payable_id>")
@login_required
def payable_detail(payable_id):
    payable = db.get_or_404(Payable, payable_id)
    return render_template("payable_detail.html", payable=payable)


@app.route("/payables/<int:payable_id>/edit", methods=["GET", "POST"])
@login_required
def payable_edit(payable_id):
    payable = db.get_or_404(Payable, payable_id)
    if not can_edit_payable(payable):
        flash("此筆資料已確認，或您沒有修改權限。", "danger")
        return redirect(url_for("payable_detail", payable_id=payable.id))
    suppliers = Supplier.query.filter_by(active=True).order_by(Supplier.name).all()
    if request.method == "POST":
        try:
            submitted_version = int(request.form.get("version", "0"))
            db.session.refresh(payable)
            if payable.version != submitted_version:
                raise ValueError("資料已被其他人更新，請重新整理後再修改。")
            payable.supplier_id = int(request.form["supplier_id"])
            payable.invoice_date = datetime.strptime(request.form["invoice_date"], "%Y-%m-%d").date()
            payable.due_date = datetime.strptime(request.form["due_date"], "%Y-%m-%d").date() if request.form.get("due_date") else None
            payable.invoice_no = request.form.get("invoice_no", "").strip()
            payable.item_summary = request.form.get("item_summary", "").strip()
            payable.amount = money(request.form["amount"])
            payable.note = request.form.get("note", "").strip()
            new_file = save_upload(request.files.get("attachment"))
            if new_file:
                payable.attachment = new_file
            payable.version += 1
            log_action("update", "payable", payable.id, payable.item_summary)
            db.session.commit()
            flash("應付款已更新。", "success")
            return redirect(url_for("payable_detail", payable_id=payable.id))
        except (ValueError, KeyError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("payable_form.html", payable=payable, suppliers=suppliers, today=date.today().isoformat())


@app.route("/payables/<int:payable_id>/confirm", methods=["POST"])
@manager_required
def payable_confirm(payable_id):
    payable = db.get_or_404(Payable, payable_id)
    payable.confirmed = True
    log_action("confirm", "payable", payable.id, payable.item_summary)
    db.session.commit()
    flash("此筆應付款已確認並鎖定。", "success")
    return redirect(url_for("payable_detail", payable_id=payable.id))


@app.route("/payables/<int:payable_id>/payments/new", methods=["GET", "POST"])
@login_required
def payment_new(payable_id):
    payable = db.get_or_404(Payable, payable_id)
    if request.method == "POST":
        try:
            amount = money(request.form["amount"])
            if amount > payable.balance:
                raise ValueError("付款金額不可大於尚未付款金額。")
            payment = Payment(
                payable_id=payable.id,
                payment_date=datetime.strptime(request.form["payment_date"], "%Y-%m-%d").date(),
                amount=amount,
                method=request.form["method"],
                account_last5=request.form.get("account_last5", "").strip(),
                attachment=save_upload(request.files.get("attachment")),
                supplier_confirmed=request.form.get("supplier_confirmed") == "on",
                confirmer_name=request.form.get("confirmer_name", "").strip(),
                note=request.form.get("note", "").strip(),
                creator_id=current_user.id,
            )
            db.session.add(payment)
            db.session.flush()
            log_action("create", "payment", payment.id, f"{payable.supplier.name} / {payment.amount}")
            db.session.commit()
            flash("付款紀錄已新增。", "success")
            return redirect(url_for("payable_detail", payable_id=payable.id))
        except (ValueError, KeyError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("payment_form.html", payable=payable, today=date.today().isoformat())


@app.route("/payments/<int:payment_id>/delete", methods=["POST"])
@manager_required
def payment_delete(payment_id):
    payment = db.get_or_404(Payment, payment_id)
    payable_id = payment.payable_id
    log_action("delete", "payment", payment.id, f"{payment.amount}")
    db.session.delete(payment)
    db.session.commit()
    flash("付款紀錄已刪除。", "success")
    return redirect(url_for("payable_detail", payable_id=payable_id))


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
        role = request.form.get("role", "staff")
        if not username or not display_name or len(password) < 6:
            flash("帳號、姓名不可空白，密碼至少 6 碼。", "danger")
        elif role not in {"admin", "manager", "staff"}:
            flash("角色不正確。", "danger")
        elif User.query.filter_by(username=username).first():
            flash("此帳號已存在。", "danger")
        else:
            user = User(username=username, display_name=display_name, role=role)
            user.set_password(password)
            db.session.add(user)
            db.session.flush()
            log_action("create", "user", user.id, f"{username} / {role}")
            db.session.commit()
            flash("使用者已新增。", "success")
            return redirect(url_for("users"))
    return render_template("user_form.html", user=None)


@app.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@admin_required
def user_edit(user_id):
    user = db.get_or_404(User, user_id)
    if request.method == "POST":
        user.display_name = request.form.get("display_name", "").strip()
        user.role = request.form.get("role", "staff")
        user.active = request.form.get("active") == "on"
        password = request.form.get("password", "")
        if password:
            if len(password) < 6:
                flash("密碼至少 6 碼。", "danger")
                return render_template("user_form.html", user=user)
            user.set_password(password)
        if user.id == current_user.id and not user.active:
            flash("不可停用目前登入帳號。", "danger")
            return render_template("user_form.html", user=user)
        log_action("update", "user", user.id, f"{user.username} / {user.role}")
        db.session.commit()
        flash("使用者已更新。", "success")
        return redirect(url_for("users"))
    return render_template("user_form.html", user=user)


@app.route("/audit")
@admin_required
def audit():
    logs = AuditLog.query.order_by(AuditLog.id.desc()).limit(500).all()
    return render_template("audit.html", logs=logs)


@app.cli.command("init-db")
def init_db():
    db.create_all()
    if not User.query.filter_by(username="admin").first():
        admin = User(username="admin", display_name="系統管理者", role="admin")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()
        print("已建立預設管理者：admin / admin123")
    else:
        print("資料庫已存在。")


with app.app_context():
    db.create_all()
    if not User.query.filter_by(username="admin").first():
        admin = User(username="admin", display_name="系統管理者", role="admin")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
