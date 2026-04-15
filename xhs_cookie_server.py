"""小红书 Cookie 获取工具

使用方式：
  python xhs_cookie_server.py --local   # 本地模式（推荐）：启动 Flask 服务 + 无头浏览器，页面上展示二维码
  python xhs_cookie_server.py           # Web 服务模式（Docker）
"""

import argparse
import base64
import json
import re
import time
from datetime import datetime
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request as flask_request

app = Flask(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

COOKIE_TXT_PATH = Path("xhs_cookie.txt")

# ── Web 服务状态 ─────────────────────────────────────────

state = {
    "message": "未开始",
    "cookie_text": "",
    "cookie_saved_path": "",
    "updated_at": "",
    "qr_image": "",  # base64 data URI
    "login_url": "",
}


def set_state(**kwargs):
    for key, value in kwargs.items():
        state[key] = value
    state["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_cookie_txt(cookie_text: str):
    COOKIE_TXT_PATH.write_text(cookie_text, encoding="utf-8")


def cookiejar_to_text(cookie_jar) -> str:
    items = []
    for c in cookie_jar:
        if isinstance(c, dict):
            items.append(f"{c['name']}={c['value']}")
        else:
            items.append(f"{c.name}={c.value}")
    return "; ".join(items)


# ── Playwright 后台任务 ───────────────────────────────────

_browser_task = None  # 全局引用，防止重复启动


def _browser_worker():
    """后台线程：用 Playwright 无头浏览器加载小红书，截取二维码。"""
    global _browser_task
    try:
        from playwright.sync_api import sync_playwright as pw
    except ImportError:
        set_state(message="未安装 playwright，请运行: pip install playwright && playwright install chromium")
        _browser_task = None
        return

    try:
        with pw() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=USER_AGENT)
            page = context.new_page()

            set_state(message="正在加载小红书页面...")
            page.goto("https://www.xiaohongshu.com/", wait_until="domcontentloaded", timeout=30000)
            time.sleep(3)

            # 点击登录按钮
            try:
                login_btn = page.query_selector('text=登录') or page.query_selector('[class*=login]')
                if login_btn:
                    login_btn.click()
                    time.sleep(2)
            except Exception:
                pass

            # 尝试找到二维码元素并截图
            qr_found = False
            for sel in ['img[class*=qr]', 'img[class*=code]', '.qrcode img', 'canvas',
                        'div[class*=qrcode] img', '.login-container canvas',
                        'div[class*=login] canvas', 'div[class*=login] img']:
                try:
                    el = page.query_selector(sel)
                    if el and el.is_visible():
                        screenshot_bytes = el.screenshot(type="png")
                        qr_b64 = base64.b64encode(screenshot_bytes).decode()
                        qr_data_uri = f"data:image/png;base64,{qr_b64}"
                        set_state(qr_image=qr_data_uri, message="请用小红书 App 扫描上方二维码")
                        qr_found = True
                        break
                except Exception:
                    continue

            if not qr_found:
                # 兜底：截取整个页面中间区域（二维码通常在中间）
                try:
                    page.screenshot(path=None, type="png", clip={"x": 200, "y": 100, "width": 400, "height": 400})
                    # 截取登录弹窗区域
                    modal = page.query_selector('div[class*=modal], div[class*=dialog], div[class*=login-panel]')
                    if modal and modal.is_visible():
                        screenshot_bytes = modal.screenshot(type="png")
                    else:
                        screenshot_bytes = page.screenshot(type="png")
                    qr_b64 = base64.b64encode(screenshot_bytes).decode()
                    qr_data_uri = f"data:image/png;base64,{qr_b64}"
                    set_state(qr_image=qr_data_uri, message="请用小红书 App 扫描上方二维码（如未显示二维码，请刷新）")
                except Exception:
                    set_state(message="无法获取二维码，请尝试刷新或手动输入 Cookie")

            # 轮询检测登录状态
            for i in range(300):
                time.sleep(1)
                cookies = context.cookies()
                cookie_dict = {c["name"]: c["value"] for c in cookies}
                if "web_session" in cookie_dict and cookie_dict["web_session"]:
                    cookie_text = cookiejar_to_text(cookies)
                    save_cookie_txt(cookie_text)
                    set_state(
                        message=f"登录成功！Cookie 已保存到 {COOKIE_TXT_PATH.resolve()}",
                        cookie_text=cookie_text,
                        cookie_saved_path=str(COOKIE_TXT_PATH.resolve()),
                    )
                    break
            else:
                set_state(message="登录超时，请点击刷新二维码重试")

            browser.close()
    except Exception as e:
        set_state(message=f"浏览器错误: {e}")
    finally:
        _browser_task = None


# ── Flask 路由 ────────────────────────────────────────────


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/start")
def api_start():
    """启动 Playwright 后台任务获取二维码。"""
    global _browser_task
    if _browser_task and _browser_task.is_alive():
        return jsonify({"ok": True, "message": "浏览器已在运行中"})

    force = flask_request.args.get("force") == "1"

    # 如果已有有效 Cookie 且未强制重新获取，直接返回
    if not force and COOKIE_TXT_PATH.exists():
        existing = COOKIE_TXT_PATH.read_text(encoding="utf-8").strip()
        if existing:
            set_state(
                message=f"已有 Cookie，如需重新获取请点击重新获取二维码",
                cookie_text=existing,
                cookie_saved_path=str(COOKIE_TXT_PATH.resolve()),
            )
            return jsonify({"ok": True, "message": "已有 Cookie"})

    set_state(message="正在启动浏览器...", qr_image="", cookie_text="", cookie_saved_path="")

    import threading
    _browser_task = threading.Thread(target=_browser_worker, daemon=True)
    _browser_task.start()

    return jsonify({"ok": True, "message": "正在启动浏览器..."})


@app.post("/api/cookie/save")
def api_cookie_save():
    """手动保存 Cookie。"""
    data = flask_request.get_json(force=True)
    cookie_text = (data.get("cookie") or "").strip()
    if not cookie_text:
        return jsonify({"ok": False, "message": "Cookie 不能为空"}), 400
    save_cookie_txt(cookie_text)
    return jsonify({
        "ok": True,
        "message": f"Cookie 已保存到 {COOKIE_TXT_PATH.resolve()}",
        "path": str(COOKIE_TXT_PATH.resolve()),
    })


@app.get("/api/status")
def api_status():
    return jsonify(state)


# ── 主入口 ────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="小红书 Cookie 获取工具")
    parser.add_argument("--local", action="store_true", help="本地模式（启动 Web 服务并自动获取二维码）")
    parser.add_argument("--host", default="0.0.0.0", help="Web 服务监听地址 (默认: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000, help="Web 服务端口 (默认: 5000)")
    args = parser.parse_args()

    if args.local:
        # 本地模式：启动 Flask + 自动触发浏览器获取二维码
        import threading

        def _delayed_start():
            time.sleep(2)  # 等 Flask 启动完成
            # 如果已有有效 Cookie，不重新生成二维码
            if COOKIE_TXT_PATH.exists() and COOKIE_TXT_PATH.read_text(encoding="utf-8").strip():
                set_state(
                    message=f"已有 Cookie（{COOKIE_TXT_PATH.resolve()}），如需重新获取请点击刷新二维码",
                    cookie_text=COOKIE_TXT_PATH.read_text(encoding="utf-8").strip(),
                    cookie_saved_path=str(COOKIE_TXT_PATH.resolve()),
                )
                return
            _browser_worker()

        t = threading.Thread(target=_delayed_start, daemon=True)
        t.start()
        print(f"本地模式启动，请访问: http://127.0.0.1:{args.port}")
        print("页面将自动显示小红书登录二维码，请用 App 扫码。")
        print()

    print(f"Web 服务启动: http://127.0.0.1:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
