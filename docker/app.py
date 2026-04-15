"""Docker 版小红书 Cookie 获取服务

在 Docker 中运行，通过 Web 页面获取 Cookie。
注意：Docker 中默认无图形界面，需要手动粘贴 Cookie。
"""

import json
import re
import time
from datetime import datetime
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request as flask_request

app = Flask(__name__)

COOKIE_TXT_PATH = Path("/app/data/xhs_cookie.txt")

state = {
    "message": "未开始",
    "cookie_text": "",
    "cookie_saved_path": "",
    "updated_at": "",
}


def set_state(**kwargs):
    for key, value in kwargs.items():
        state[key] = value
    state["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_cookie_txt(cookie_text: str):
    COOKIE_TXT_PATH.parent.mkdir(parents=True, exist_ok=True)
    COOKIE_TXT_PATH.write_text(cookie_text, encoding="utf-8")


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/cookie/save")
def api_cookie_save():
    data = flask_request.get_json(force=True)
    cookie_text = (data.get("cookie") or "").strip()
    if not cookie_text:
        return jsonify({"ok": False, "message": "Cookie 不能为空"}), 400
    save_cookie_txt(cookie_text)
    set_state(
        message=f"Cookie 已保存到 {COOKIE_TXT_PATH.resolve()}",
        cookie_text=cookie_text,
        cookie_saved_path=str(COOKIE_TXT_PATH.resolve()),
    )
    return jsonify({
        "ok": True,
        "message": state["message"],
        "path": str(COOKIE_TXT_PATH.resolve()),
    })


@app.post("/api/start")
def api_start():
    set_state(message="Docker 环境不支持自动获取 Cookie，请使用手动输入方式。")
    return jsonify({"ok": False, "message": state["message"]})


@app.get("/api/status")
def api_status():
    return jsonify(state)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
