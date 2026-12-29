"""Lightweight JSON-backed i18n service with single-source key maps for Jinja, Python, and JS."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from flask import Flask, g, has_request_context, jsonify, make_response, request

I18N_DIR = Path(__file__).resolve().parent.parent / "i18n"
COOKIE_NAME = "luminaire_lang"
DEFAULT_LOCALE = "zh"
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")

_cache: dict[str, tuple[float, Any]] = {}


def _load_json_cached(path: Path) -> Any:
    mtime = path.stat().st_mtime
    cached = _cache.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    _cache[str(path)] = (mtime, data)
    return data


def _flatten(mapping: dict[str, Any], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in mapping.items():
        full_key = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            flat.update(_flatten(value, full_key))
        else:
            flat[full_key] = str(value)
    return flat


def supported_locales() -> list[dict[str, str]]:
    """Return registered locales from app/i18n/locales.json."""
    return list(_load_json_cached(I18N_DIR / "locales.json"))


def locale_codes() -> tuple[str, ...]:
    return tuple(item["code"] for item in supported_locales())


def html_lang_for(locale: str) -> str:
    for item in supported_locales():
        if item["code"] == locale:
            return item.get("html_lang", locale)
    return "zh-CN"


def load_catalog(locale: str) -> dict[str, str]:
    """Load and flatten a locale JSON catalog, caching by file mtime for live editing."""
    codes = locale_codes()
    code = locale if locale in codes else DEFAULT_LOCALE
    path = I18N_DIR / f"{code}.json"
    cache_key = f"flat:{path}"
    mtime = path.stat().st_mtime
    cached = _cache.get(cache_key)
    if cached and cached[0] == mtime:
        return cached[1]
    flat = _flatten(_load_json_cached(path))
    _cache[cache_key] = (mtime, flat)
    return flat


def get_locale() -> str:
    """Resolve active locale from request context (query param > cookie > default)."""
    if not has_request_context():
        return DEFAULT_LOCALE
    existing = getattr(g, "locale", None)
    if existing:
        return existing
    codes = locale_codes()
    for candidate in (
        request.args.get("lang"),
        request.cookies.get(COOKIE_NAME),
    ):
        if candidate and candidate in codes:
            g.locale = candidate
            return candidate
    g.locale = DEFAULT_LOCALE
    return DEFAULT_LOCALE


def t(key: str, locale: str | None = None, **params: Any) -> str:
    """Translate a dotted key with optional {name} interpolation."""
    active = locale or get_locale()
    catalog = load_catalog(active)
    text = catalog.get(key)
    if text is None and active != DEFAULT_LOCALE:
        text = load_catalog(DEFAULT_LOCALE).get(key)
    if text is None:
        return key
    if not params:
        return text
    return _PLACEHOLDER_RE.sub(
        lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0),
        text,
    )


def frontend_bundle(locale: str | None = None) -> dict[str, str]:
    """Return merged flat key map (default fallback + active locale) for frontend JS."""
    active = locale or get_locale()
    base = dict(load_catalog(DEFAULT_LOCALE))
    if active != DEFAULT_LOCALE:
        base.update(load_catalog(active))
    return base


def init_i18n(app: Flask) -> None:
    """Register Jinja globals, context processor, and language-switch endpoint."""

    @app.context_processor
    def inject_i18n():
        active = get_locale()
        return {
            "t": t,
            "current_locale": active,
            "current_html_lang": html_lang_for(active),
            "supported_locales": supported_locales(),
            "i18n_bundle": frontend_bundle(active),
        }

    @app.route("/api/language", methods=["POST"])
    def set_language():
        payload = request.get_json(silent=True) or {}
        code = str(payload.get("lang") or request.form.get("lang") or "").strip()
        if code not in locale_codes():
            return jsonify({"error": t("error.unsupported_language")}), 400
        response = make_response(jsonify({"lang": code, "html_lang": html_lang_for(code)}))
        response.set_cookie(
            COOKIE_NAME,
            code,
            max_age=365 * 24 * 3600,
            samesite="Lax",
            path="/",
        )
        return response
