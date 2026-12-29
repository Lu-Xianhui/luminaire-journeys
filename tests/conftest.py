"""pytest 全局 fixtures 和配置"""
import pytest
from app import create_app


@pytest.fixture
def app(tmp_path):
    """创建测试用的 Flask 应用实例"""
    application = create_app("testing")
    data_dir = tmp_path / "app-data"
    application.config.update({
        "TESTING": True,
        "DATA_DIR": data_dir,
        "LIBRARY_DIR": data_dir / "library",
        "THUMBNAIL_CACHE_DIR": data_dir / "thumbnail-cache",
        "ROUTE_CACHE_DIR": data_dir / "route-cache",
        "LIBRARY_STATE_FILE": data_dir / "library-state.json",
        "LLM_API_KEY": "",
        "DEEPSEEK_API_KEY": "",
        "AMAP_API_KEY": "",
        "ROUTING_PROVIDER": "auto",
    })
    (data_dir / "library").mkdir(parents=True)
    (data_dir / "thumbnail-cache").mkdir(parents=True)
    (data_dir / "route-cache").mkdir(parents=True)
    return application


@pytest.fixture
def client(app):
    """Flask 测试客户端"""
    return app.test_client()


@pytest.fixture
def runner(app):
    """Flask CLI 运行器"""
    return app.test_cli_runner()
