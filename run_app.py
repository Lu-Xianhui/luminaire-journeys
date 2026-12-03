"""Luminaire Journeys — 开发环境启动脚本"""
from app import create_app

app = create_app()

if __name__ == "__main__":
    app.logger.info("启动开发服务器 http://127.0.0.1:5000")
    app.run(debug=app.config["DEBUG"], use_reloader=False, host="127.0.0.1", port=5000)
