"""Dify 小红书评论抓取节点

在 Dify 代码节点中使用。需要以下输入变量：
  - url (string): 小红书笔记 URL
  - cookie (string): 小红书登录 Cookie

两种运行模式（按优先级）：
  1. 直接 HTTP 模式：用 requests + Cookie 调用 XHS API（可能因 x-s 签名问题失败）
  2. Playwright 无头模式：自动计算 x-s 签名，稳定可靠（需安装 playwright）

输出变量: result (dict)
"""

import json
import re
import time
import random
import subprocess
import sys
import tempfile
import os


def main(url: str, cookie: str) -> dict:
    empty = {"result": "", "markdown": "", "json": {}, "text": "", "list": [], "count": 0, "error": ""}

    if not url:
        return {**empty, "error": "未传入 url 参数"}
    if not cookie:
        return {**empty, "error": "未传入 cookie 参数"}

    try:
        note_id = _extract_note_id(url)
    except Exception as e:
        return {**empty, "error": f"URL解析失败: {e}"}

    # 策略1: Playwright 无头模式（最可靠）
    try:
        result = _fetch_with_playwright(note_id, cookie, url)
        if result.get("count", 0) > 0:
            return result
    except Exception:
        pass

    # 策略2: 纯 HTTP 模式
    try:
        result = _fetch_with_http(note_id, cookie, url)
        if result.get("count", 0) > 0:
            return result
    except Exception:
        pass

    return {**empty, "error": "所有抓取策略均失败。请检查 Cookie 是否有效。"}


# ── Playwright 无头模式 ────────────────────────────────────


def _fetch_with_playwright(note_id: str, cookie: str, url: str) -> dict:
    """通过 Playwright 无头浏览器获取评论。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError("未安装 playwright")

    empty = {"result": "", "markdown": "", "json": {}, "text": "", "list": [], "count": 0, "error": ""}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        )
        page = context.new_page()

        # 设置 Cookie
        page.goto("https://www.xiaohongshu.com/", wait_until="domcontentloaded", timeout=20000)
        time.sleep(1)

        cookies = []
        for part in cookie.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            name, value = part.split("=", 1)
            cookies.append({
                "name": name.strip(),
                "value": value.strip(),
                "domain": ".xiaohongshu.com",
                "path": "/",
            })
        context.add_cookies(cookies)

        # 访问笔记页面
        note_url = f"https://www.xiaohongshu.com/explore/{note_id}"
        page.goto(note_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)

        # 获取标题
        note_title = ""
        try:
            note_title = page.evaluate("document.title") or ""
        except Exception:
            pass

        # 通过 fetch API 获取评论（浏览器上下文自动处理 x-s 签名）
        main_comments = []
        child_comments = []
        cursor = ""

        for _ in range(20):
            try:
                data = page.evaluate(
                    """async ([nid, cur]) => {
                        try {
                            var p = new URLSearchParams({
                                note_id: nid, cursor: cur,
                                top_comment_id: '', image_formats: 'jpg,webp,avif'
                            });
                            var r = await fetch('/api/sns/web/v2/comment/page?' + p.toString(), {
                                method: 'GET', credentials: 'include'
                            });
                            var ct = r.headers.get('content-type') || '';
                            if (ct.indexOf('json') < 0) {
                                var t = await r.text();
                                return {error: 'not json: ' + t.substring(0, 100)};
                            }
                            return await r.json();
                        } catch(e) { return {error: e.message}; }
                    }""",
                    [note_id, cursor],
                )
            except Exception:
                break

            if not isinstance(data, dict) or data.get("error"):
                break

            payload = data.get("data") or {}
            items = payload.get("comments") or []
            if not items:
                break

            for item in items:
                user = item.get("user_info") or item.get("user") or {}
                comment_id = str(item.get("id") or "")
                main_comments.append({
                    "comment_id": comment_id,
                    "parent_comment_id": None,
                    "created_at": _fmt_time(item.get("create_time")),
                    "like_count": item.get("like_count") or 0,
                    "username": user.get("nickname") or "未知用户",
                    "text": _strip(item.get("content") or ""),
                })

                sub_count = item.get("sub_comment_count") or 0
                if sub_count > 0:
                    child_comments.extend(_fetch_subs_pw(page, note_id, comment_id))

            cursor = payload.get("cursor") or ""
            has_more = payload.get("has_more") is True
            if not has_more or not cursor:
                break
            time.sleep(random.uniform(1.5, 3.0))

        browser.close()

    all_comments = _dedup(main_comments + child_comments)
    if not all_comments:
        return {**empty, "error": "未获取到评论"}

    meta = {
        "url": url, "note_id": note_id, "note_title": note_title,
        "main_comment_count": len(main_comments),
        "child_comment_count": len(child_comments),
        "total_unique_count": len(all_comments),
        "scraped_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    return _build_output(meta, all_comments)


def _fetch_subs_pw(page, note_id, root_id, max_pages=3):
    result = []
    cursor = ""
    for _ in range(max_pages):
        try:
            data = page.evaluate(
                """async ([nid, rid, cur]) => {
                    try {
                        var p = new URLSearchParams({
                            note_id: nid, root_comment_id: rid, cursor: cur,
                            image_formats: 'jpg,webp,avif'
                        });
                        var r = await fetch('/api/sns/web/v2/comment/sub/page?' + p.toString(), {
                            method: 'GET', credentials: 'include'
                        });
                        var ct = r.headers.get('content-type') || '';
                        if (ct.indexOf('json') < 0) { return {error: 'not json'}; }
                        return await r.json();
                    } catch(e) { return {error: e.message}; }
                }""",
                [note_id, root_id, cursor],
            )
        except Exception:
            break
        if not isinstance(data, dict) or data.get("error"):
            break
        payload = data.get("data") or {}
        items = payload.get("comments") or []
        if not items:
            break
        for item in items:
            user = item.get("user_info") or item.get("user") or {}
            result.append({
                "comment_id": str(item.get("id") or ""),
                "parent_comment_id": root_id,
                "created_at": _fmt_time(item.get("create_time")),
                "like_count": item.get("like_count") or 0,
                "username": user.get("nickname") or "未知用户",
                "text": _strip(item.get("content") or ""),
            })
        cursor = payload.get("cursor") or ""
        has_more = payload.get("has_more") is True
        if not has_more or not cursor:
            break
        time.sleep(random.uniform(0.5, 1.5))
    return result


# ── HTTP 模式 ──────────────────────────────────────────────


def _fetch_with_http(note_id: str, cookie: str, url: str) -> dict:
    """通过纯 HTTP 请求获取评论（不保证成功，依赖 x-s 签名）"""
    try:
        import requests
    except ImportError:
        raise RuntimeError("未安装 requests")

    empty = {"result": "", "markdown": "", "json": {}, "text": "", "list": [], "count": 0, "error": ""}
    session = _build_session(cookie)

    # 先访问首页
    try:
        session.get("https://www.xiaohongshu.com/", timeout=10)
    except Exception:
        pass

    # 尝试 API
    main_comments = []
    child_comments = []
    cursor = ""

    for _ in range(10):
        params = {"note_id": note_id, "cursor": cursor, "top_comment_id": "", "image_formats": "jpg,webp,avif"}
        try:
            resp = session.get(
                "https://edith.xiaohongshu.com/api/sns/web/v2/comment/page",
                params=params, timeout=15,
            )
            if resp.status_code != 200:
                break
            data = resp.json()
            if data.get("success") is False or data.get("code") != 0:
                break
        except Exception:
            break

        payload = data.get("data") or {}
        items = payload.get("comments") or []
        if not items:
            break

        for item in items:
            user = item.get("user_info") or item.get("user") or {}
            main_comments.append({
                "comment_id": str(item.get("id") or ""),
                "parent_comment_id": None,
                "created_at": _fmt_time(item.get("create_time")),
                "like_count": item.get("like_count") or 0,
                "username": user.get("nickname") or "未知用户",
                "text": _strip(item.get("content") or ""),
            })

        cursor = payload.get("cursor") or ""
        has_more = payload.get("has_more") is True
        if not has_more or not cursor:
            break
        time.sleep(random.uniform(1.5, 3.0))

    all_comments = _dedup(main_comments + child_comments)
    if not all_comments:
        return {**empty, "error": "HTTP 模式未获取到评论（可能需要 x-s 签名，建议使用 Playwright 模式）"}

    meta = {
        "url": url, "note_id": note_id, "note_title": "",
        "main_comment_count": len(main_comments),
        "child_comment_count": len(child_comments),
        "total_unique_count": len(all_comments),
        "scraped_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    return _build_output(meta, all_comments)


# ── 工具函数 ──────────────────────────────────────────────


def _extract_note_id(url):
    m = re.search(r"xiaohongshu\.com/(?:explore|search_result|discovery/item)/([0-9a-f]+)", url)
    if m:
        return m.group(1)
    m = re.search(r"xiaohongshu\.com/note/([0-9a-f]+)", url)
    if m:
        return m.group(1)
    m = re.search(r"([0-9a-f]{24})", url)
    if m:
        return m.group(1)
    raise ValueError(f"无法从 URL 提取笔记 ID: {url}")


def _build_session(cookie_text):
    import requests
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.xiaohongshu.com/",
        "Origin": "https://www.xiaohongshu.com",
    })
    for part in cookie_text.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        n, v = part.split("=", 1)
        s.cookies.set(n.strip(), v.strip(), domain=".xiaohongshu.com")
        s.cookies.set(n.strip(), v.strip(), domain=".edith.xiaohongshu.com")
    return s


def _strip(text):
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    return re.sub(r"<[^>]+>", "", text).strip()


def _fmt_time(ts):
    if not ts:
        return ""
    try:
        ts_int = int(ts)
        if ts_int > 1e12:
            ts_int = ts_int // 1000
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts_int))
    except (ValueError, OSError):
        return str(ts)


def _dedup(comments):
    seen, out = set(), []
    for c in comments:
        cid = c.get("comment_id")
        if cid and cid not in seen:
            seen.add(cid)
            out.append(c)
    return out


def _to_markdown(meta, comments):
    lines = [
        "# 小红书评论导出", "",
        f"- URL: {meta['url']}",
        f"- 笔记ID: {meta['note_id']}",
        f"- 笔记标题: {meta.get('note_title', '')}",
        f"- 一级评论数: {meta['main_comment_count']}",
        f"- 二级评论数: {meta['child_comment_count']}",
        f"- 去重后总数: {meta['total_unique_count']}",
        f"- 抓取时间: {meta['scraped_at']}", "",
        "## 评论明细", "",
    ]
    if not comments:
        lines.append("_无可用评论数据_")
        return "\n".join(lines)
    for i, c in enumerate(comments, 1):
        lines.append(f"### {i}. {c.get('username') or '未知用户'}")
        lines.append(f"- 时间: {c.get('created_at') or ''}")
        lines.append(f"- 点赞: {c.get('like_count')}")
        text = (c.get("text") or "").replace("\n", "  \n")
        lines.append(f"- 内容: {text}")
        lines.append("")
    return "\n".join(lines)


def _to_text(comments):
    lines = []
    for c in comments:
        name = c.get("username") or "未知用户"
        text = (c.get("text") or "").replace("\n", " ")
        prefix = "[回复] " if c.get("parent_comment_id") else ""
        lines.append(f"{prefix}{name}: {text}")
    return "\n".join(lines)


def _to_list(comments):
    result = []
    for c in comments:
        name = c.get("username") or "未知用户"
        text = (c.get("text") or "").replace("\n", " ")
        prefix = "[回复] " if c.get("parent_comment_id") else ""
        result.append(f"{prefix}{name}: {text}")
    return result


def _build_output(meta, comments):
    md = _to_markdown(meta, comments)
    txt = _to_text(comments)
    lst = _to_list(comments)
    return {
        "result": md,
        "markdown": md,
        "json": {"meta": meta, "comments": comments},
        "text": txt,
        "list": lst,
        "count": len(comments),
        "error": "",
    }
