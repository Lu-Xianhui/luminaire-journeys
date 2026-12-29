"""
Luminaire Journeys — 旅行日志应用
Application Factory with structured logging
"""
import logging
import logging.handlers
import re
import sys
from pathlib import Path
from urllib.parse import unquote

from flask import Flask, abort, redirect, request, url_for

from app.config import get_config


_LEGACY_STATIC_MAP_PATH_RE = re.compile(
    r"^/static/map_output/map_(?P<session>[A-Za-z0-9_-]{1,120})\.html$"
)


def setup_logging(app: Flask) -> None:
    """配置结构化日志系统，替换所有裸 print() 调用。

    日志同时输出到：
    1. 控制台（stdout）— 开发时实时查看
    2. 文件（logs/app.log）— 持久化保留，滚动覆盖
    """
    log_level = logging.DEBUG if app.config.get("DEBUG", False) else logging.INFO

    # 根 logger 配置
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # 清除已有的 handlers（避免重复添加）
    root_logger.handlers.clear()

    # 格式化器：时间戳 + 模块名 + 级别 + 消息
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 控制台 handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    # 文件 handler — 日志轮转（保留最近 5MB）
    log_dir = Path(app.root_path).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    # 读取一批 HEIC 时，第三方库的逐标签 DEBUG 会为每张照片输出数百行，
    # 淹没真正有用的导入进度与错误。应用自身仍保留 DEBUG，解码库只记告警。
    for noisy_library in ("exifread", "PIL", "pillow_heif", "urllib3"):
        logging.getLogger(noisy_library).setLevel(logging.WARNING)

    app.logger.info("日志系统初始化完成")


def create_app(config_name: str | None = None) -> Flask:
    """Flask 应用工厂

    Args:
        config_name: 配置名称 (development, production, testing)，默认从环境变量读取

    Returns:
        配置完成的 Flask 应用实例
    """
    app = Flask(
        __name__,
        static_folder=str(Path(__file__).parent / "static"),
        template_folder=str(Path(__file__).parent / "templates"),
    )

    # 加载配置
    config = get_config(config_name)
    app.config.from_object(config)

    # 结构化日志
    setup_logging(app)

    # 确保运行时目录存在
    _ensure_directories(app)

    # 注册蓝图
    _register_blueprints(app)
    _guard_legacy_static_maps(app)

    # 注册多语言上下文与切换接口
    from app.services.i18n import init_i18n
    init_i18n(app)

    app.logger.info("Luminaire Journeys 应用初始化完成")
    return app


def _ensure_directories(app: Flask) -> None:
    """确保所有运行时需要的目录存在"""
    from pathlib import Path

    base = Path(app.root_path)
    dirs = [
        base / "static" / "share_mapout",
        base / "static" / "uploads",
        base / "static" / ".cache",
        base.parent / "user_data" / "legacy_map_archive",
        base.parent / "uploads",
        Path(app.config["DATA_DIR"]),
        Path(app.config["LIBRARY_DIR"]),
        Path(app.config["THUMBNAIL_CACHE_DIR"]),
        Path(app.config["ROUTE_CACHE_DIR"]),
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
    app.logger.debug("运行时目录检查完成")


def _register_blueprints(app: Flask) -> None:
    """注册所有 Flask 蓝图"""
    from app.routes.main import main_bp
    from app.routes.journal import journal_bp
    from app.routes.caption import caption_bp
    from app.routes.recommend import recommend_bp
    from app.routes.admin import admin_bp
    from app.routes.scrapbook import scrapbook_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(journal_bp, url_prefix="/journal")
    app.register_blueprint(caption_bp, url_prefix="/caption")
    app.register_blueprint(recommend_bp, url_prefix="/recommend")
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(scrapbook_bp, url_prefix="/scrapbook")
    app.logger.info("蓝图注册完成")


def _guard_legacy_static_maps(app: Flask) -> None:
    """把规范旧链接接回迁移页，并拒绝一切静态路径变体。

    旧文件已移出 ``static``。这里仍保留规范链接的兼容跳转，但不会让
    双斜杠、点段、编码斜杠、Windows 尾点/空格或 ADS 等别名落入 Flask
    的静态文件处理器。在 Windows 上，仅依赖文件系统的路径规范化会让
    这些别名重新命中同一个 HTML，因此必须在路由前按原始请求目标拦截。
    """

    @app.before_request
    def redirect_legacy_static_map():
        raw_target = request.environ.get("RAW_URI") or request.environ.get("REQUEST_URI")
        raw_path = str(raw_target).split("?", 1)[0] if raw_target else request.path

        # 只有完全规范、未编码的旧 URL 才跳转。查询字符串不影响兼容跳转。
        match = _LEGACY_STATIC_MAP_PATH_RE.fullmatch(raw_path)
        if match is not None:
            return redirect(url_for("journal.map_view", session_id=match.group("session")))

        if not _looks_like_legacy_static_map_request(raw_path, request.path):
            return None
        abort(404)


def _looks_like_legacy_static_map_request(*paths: str) -> bool:
    """保守识别指向旧 ``static/map_output`` 区域的非规范别名。"""

    for original in paths:
        candidate = str(original)
        # 两轮解码也覆盖常见的双重编码路径；每轮都检查，避免解码失败时
        # 反而放过原始的 map_output 字样。
        for _ in range(3):
            normalised = candidate.replace("\\", "/").casefold()
            if "/static" in normalised and "map_output" in normalised:
                return True
            decoded = unquote(candidate)
            if decoded == candidate:
                break
            candidate = decoded
    return False
