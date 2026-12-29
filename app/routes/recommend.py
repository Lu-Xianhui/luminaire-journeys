"""途中发现 — 基于 OpenStreetMap 的周边地点。"""
from __future__ import annotations

import logging
import math

import requests
from flask import Blueprint, jsonify, render_template, request

from app.services.i18n import get_locale, t
from app.services.poi_service import find_nearby

recommend_bp = Blueprint("recommend", __name__)
logger = logging.getLogger(__name__)


@recommend_bp.route("/")
def recommend_page():
    return render_template("recommend/recommend_page.html")


@recommend_bp.route("/input")
def input_page():
    return render_template("recommend/recommend_page.html")


@recommend_bp.route("/api/nearby")
def nearby():
    try:
        lat = float(request.args.get("lat", ""))
        lng = float(request.args.get("lng", ""))
        food_radius = min(max(int(request.args.get("food_radius", 2500)), 250), 20_000)
        attraction_radius = min(max(int(request.args.get("attraction_radius", 10_000)), 500), 50_000)
        if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": t("error.recommend_bad_coords")}), 400

    try:
        result = find_nearby(round(lat, 5), round(lng, 5), food_radius, attraction_radius, get_locale())
    except (requests.RequestException, ValueError):
        logger.exception("OpenStreetMap 周边查询失败")
        return jsonify({"error": t("error.recommend_osm_failed")}), 502
    return jsonify({**result, "query": {"lat": lat, "lng": lng}})
