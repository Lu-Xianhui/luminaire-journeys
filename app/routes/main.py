"""主页面路由 — 封面、首页"""
from flask import Blueprint, render_template

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def cover():
    return render_template("cover.html")


@main_bp.route("/index")
def index():
    return render_template("index.html")
