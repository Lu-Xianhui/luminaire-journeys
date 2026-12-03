"""AI 照片文案 — 与本地日志视觉一致的可选能力。"""
from __future__ import annotations

import base64
import logging
import tempfile
from io import BytesIO
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps
from flask import Blueprint, current_app, jsonify, redirect, render_template, request, url_for

from app.services.ai_service import analyze_images
from app.services.exif_parser import extract_gps

pillow_heif.register_heif_opener()
caption_bp = Blueprint("caption", __name__)
logger = logging.getLogger(__name__)


@caption_bp.route("/")
def caption_page():
    return render_template("caption/caption_page.html", ai_ready=bool(current_app.config.get("LLM_API_KEY")))


@caption_bp.route("/generate")
def generate_page():
    return redirect(url_for("caption.caption_page"))


@caption_bp.route("/api/analyze", methods=["POST"])
def analyze_caption():
    if not current_app.config.get("LLM_API_KEY"):
        return jsonify({"error": "尚未配置图像模型。请在 .env 中设置 LLM_API_KEY 后重启应用。"}), 503
    files = [item for item in request.files.getlist("images") if item and item.filename]
    if not files:
        return jsonify({"error": "请先选择至少一张照片"}), 400
    if len(files) > 8:
        return jsonify({"error": "一次最多分析 8 张照片，以免占用过多内存"}), 400

    data_urls: list[str] = []
    exif_info = None
    try:
        with tempfile.TemporaryDirectory(prefix="luminaire-caption-") as temp_dir:
            temp_root = Path(temp_dir)
            for index, storage in enumerate(files):
                suffix = Path(storage.filename).suffix.lower() or ".jpg"
                temporary = temp_root / f"photo-{index}{suffix}"
                storage.save(temporary)
                if temporary.stat().st_size > 30 * 1024 * 1024:
                    return jsonify({"error": f"{storage.filename} 超过 30MB，请先缩小图片"}), 400
                if index == 0:
                    gps = extract_gps(temporary)
                    if gps:
                        exif_info = {
                            "time": gps.get("time"),
                            "latitude": gps.get("lat"),
                            "longitude": gps.get("lng"),
                        }
                data_urls.append(_image_data_url(temporary))
    except Exception:
        logger.exception("照片文案预处理失败")
        return jsonify({"error": "有照片无法读取，请确认格式没有损坏"}), 415

    tags = [item.strip() for item in request.form.get("tags", "").split(",") if item.strip()]
    summary = analyze_images(data_urls, request.form.get("prompt", ""), exif_info, tags)
    if not summary or summary.startswith("分析失败:"):
        return jsonify({"error": "图像模型暂时没有返回结果，请稍后重试"}), 502
    return jsonify({"summary": summary})


def _image_data_url(path: Path) -> str:
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)
        image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        if image.mode in {"RGBA", "LA"}:
            background = Image.new("RGB", image.size, "#f4efe5")
            background.paste(image, mask=image.getchannel("A"))
            image = background
        elif image.mode != "RGB":
            image = image.convert("RGB")
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=84, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"
