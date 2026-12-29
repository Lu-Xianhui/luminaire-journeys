"""
配置管理 — 从环境变量读取所有密钥和配置项
严禁在代码中硬编码 API Key
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 加载项目根目录的 .env 文件
_project_root = Path(__file__).parent.parent
_env_file = _project_root / ".env"
if _env_file.exists():
    load_dotenv(_env_file)


class Config:
    """基础配置"""
    SECRET_KEY: str = os.getenv("SECRET_KEY", "change-me-in-production")
    DEBUG: bool = False
    TESTING: bool = False

    # 腾讯混元 / OpenAI
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.hunyuan.cloud.tencent.com/v1")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "hunyuan-vision")

    # DeepSeek（智能分组分析）
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    # 高德地图（中国境内 POI 查询、地址反查）
    AMAP_API_KEY: str = os.getenv("AMAP_API_KEY", "")

    # 自动模式下，中国大陆优先高德；海外道路使用 OSRM，公交优先 Transitous（配置 Google Key 时缺班次自动补位）。
    ROUTING_PROVIDER: str = os.getenv("ROUTING_PROVIDER", "auto")
    TRANSITOUS_BASE_URL: str = os.getenv("TRANSITOUS_BASE_URL", "https://api.transitous.org")
    GOOGLE_MAPS_API_KEY: str = os.getenv("GOOGLE_MAPS_API_KEY", "")
    GOOGLE_ROUTES_BASE_URL: str = os.getenv("GOOGLE_ROUTES_BASE_URL", "https://routes.googleapis.com")
    OSRM_WALKING_BASE_URL: str = os.getenv(
        "OSRM_WALKING_BASE_URL",
        "https://routing.openstreetmap.de/routed-foot",
    )
    OSRM_CYCLING_BASE_URL: str = os.getenv(
        "OSRM_CYCLING_BASE_URL",
        "https://routing.openstreetmap.de/routed-bike",
    )
    OSRM_DRIVING_BASE_URL: str = os.getenv(
        "OSRM_DRIVING_BASE_URL",
        "https://routing.openstreetmap.de/routed-car",
    )

    # OpenCage（全球地址反查 fallback）
    OPENCAGE_API_KEY: str = os.getenv("OPENCAGE_API_KEY", "")

    # 上传限制
    MAX_CONTENT_LENGTH: int = 500 * 1024 * 1024  # 500MB

    # 图片处理
    THUMBNAIL_SIZE: tuple[int, int] = (400, 300)
    CACHE_DIR_NAME: str = ".cache"

    # 本地资料库。上传的照片、缩略图和“上次打开的文件夹”都留在本机，
    # 不依赖浏览器缓存，也不会随一次 Flask 会话结束而消失。
    DATA_DIR: Path = Path(os.getenv("LUMINAIRE_DATA_DIR") or _project_root / "user_data")
    LIBRARY_DIR: Path = DATA_DIR / "library"
    THUMBNAIL_CACHE_DIR: Path = DATA_DIR / "thumbnail_cache"
    ROUTE_CACHE_DIR: Path = DATA_DIR / "route_cache"
    LIBRARY_STATE_FILE: Path = DATA_DIR / "library_state.json"

    # 压缩包防护（避免误选超大压缩包时耗尽磁盘/内存）
    MAX_ZIP_FILES: int = 20_000
    MAX_ZIP_UNCOMPRESSED: int = 2 * 1024 * 1024 * 1024

    # 日志文件
    LOG_DIR: Path = _project_root / "logs"


class DevelopmentConfig(Config):
    """开发环境配置"""
    DEBUG: bool = True


class ProductionConfig(Config):
    """生产环境配置"""
    DEBUG: bool = False


class TestingConfig(Config):
    """测试环境配置"""
    TESTING: bool = True
    DEBUG: bool = True


def get_config(name: str | None = None) -> type[Config]:
    """根据名称或环境变量获取配置类"""
    config_map = {
        "development": DevelopmentConfig,
        "production": ProductionConfig,
        "testing": TestingConfig,
    }
    if name is None:
        name = os.getenv("FLASK_ENV", "production")
    return config_map.get(name, ProductionConfig)
