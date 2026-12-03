"""管理后台路由 — 审批标记点"""
from flask import Blueprint, render_template

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/login")
def login():
    return render_template("admin/login.html")


@admin_bp.route("/")
def admin_panel():
    return render_template("admin/admin.html")
