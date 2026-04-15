import json
import re
import time
import argparse
import hashlib
import random
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict

import requests


# ── 常量 ──────────────────────────────────────────────────

XHS_HOST = "https://www.xiaohongshu.com"
XHS_API_COMMENT = "https://edith.xiaohongshu.com/api/sns/web/v2/comment/page"
XHS_API_COMMENT_SUB = "https://edith.xiaohongshu.com/api/sns/web/v2/comment/sub/page"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


# ── 工具函数 ──────────────────────────────────────────────


def _safe_print(*args, **kwargs):
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        text = " ".join(str(a) for a in args)
        sys.stdout.buffer.write(text.encode("utf-8", errors="replace") + b"\n")
        sys.stdout.flush()


def extract_note_id(url: str) -> str:
    """从小红书 URL 中提取笔记 ID。"""
    # 匹配 /explore/NOTE_ID 或 /search_result/NOTE_ID
    m = re.search(r"xiaohongshu\.com/(?:explore|search_result|discovery/item)/([0-9a-f]+)", url)
    if m:
        return m.group(1)
    # 匹配 /note/NOTE_ID
    m = re.search(r"xiaohongshu\.com/note/([0-9a-f]+)", url)
    if m:
        return m.group(1)
    # 直接匹配 24 位 hex 字符串
    m = re.search(r"([0-9a-f]{24})", url)
    if m:
        return m.group(1)
    raise ValueError(f"无法从 URL 提取笔记 ID: {url}")


def read_cookie(cookie_file: Path) -> str:
    if not cookie_file.exists():
        raise FileNotFoundError(f"Cookie 文件不存在: {cookie_file}")
    cookie_text = cookie_file.read_text(encoding="utf-8").strip()
    if not cookie_text:
        raise ValueError(f"Cookie 文件为空: {cookie_file}")
    return cookie_text


def build_session(cookie_text: str) -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "Origin": XHS_HOST,
            "Referer": XHS_HOST + "/",
        }
    )
    for part in cookie_text.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        session.cookies.set(name.strip(), value.strip(), domain=".xiaohongshu.com")
        session.cookies.set(name.strip(), value.strip(), domain=".edith.xiaohongshu.com")
    return session


def strip_html_tags(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    return re.sub(r"<[^>]+>", "", text).strip()


def request_with_retry(
    session: requests.Session,
    url: str,
    params: Dict,
    headers: Optional[Dict] = None,
    max_retries: int = 3,
    timeout: int = 15,
) -> Dict:
    last_error = None
    for attempt in range(max_retries):
        try:
            resp = session.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            data = resp.json()
            if data.get("success") is False or data.get("code") != 0:
                msg = data.get("msg") or data.get("message") or str(data)
                raise RuntimeError(f"API 错误: {msg}")
            return data
        except Exception as exc:
            last_error = exc
            backoff = min(2 ** attempt, 8) + random.uniform(0.3, 1.2)
            time.sleep(backoff)
    raise RuntimeError(f"请求失败: {url}, err={last_error}")


# ── 从页面 HTML 提取评论（无需 x-s 签名）────────────────


def fetch_comments_from_page(
    session: requests.Session,
    note_id: str,
) -> Tuple[List[Dict], str]:
    """通过访问笔记页面提取 __INITIAL_STATE__ 中的评论数据。

    这种方式不需要 x-s 签名，但可能只能获取第一页评论（约 10 条）。
    返回 (comments_list, note_title)。
    """
    url = f"{XHS_HOST}/explore/{note_id}"
    resp = session.get(url, timeout=20)
    html = resp.text

    # 提取 __INITIAL_STATE__
    m = re.search(r"window\.__INITIAL_STATE__\s*=\s*({.*?})\s*</script>", html, re.DOTALL)
    if not m:
        # 尝试其他格式
        m = re.search(r"__INITIAL_STATE__\s*=\s*({.*?})\s*(?:</script>|;)", html, re.DOTALL)
    if not m:
        return [], ""

    raw = m.group(1)
    # 替换 JS undefined 为 null
    raw = re.sub(r":\s*undefined\b", ": null", raw)

    try:
        state = json.loads(raw)
    except json.JSONDecodeError:
        return [], ""

    # 从 state 中提取笔记数据
    note_data = None
    # 尝试常见路径
    for path in [
        ["note", "noteDetailMap", note_id, "note"],
        ["note", "firstNoteData"],
    ]:
        obj = state
        for key in path:
            if isinstance(obj, dict):
                obj = obj.get(key)
            else:
                obj = None
                break
        if obj and isinstance(obj, dict):
            note_data = obj
            break

    if not note_data:
        return [], ""

    note_title = note_data.get("title", "") or note_data.get("desc", "")[:50]

    # 提取评论
    comments_raw = note_data.get("comments") or []
    if not comments_raw:
        # 尝试从其他字段获取
        comment_container = note_data.get("commentList") or []
        if comment_container:
            comments_raw = comment_container

    comments = []
    for item in comments_raw:
        if not isinstance(item, dict):
            continue
        user = item.get("user_info") or item.get("user") or {}
        content = item.get("content") or item.get("text") or ""
        comments.append(
            {
                "comment_id": str(item.get("id") or item.get("comment_id") or ""),
                "parent_comment_id": None,
                "created_at": _format_time(item.get("create_time") or item.get("ctime")),
                "like_count": item.get("like_count") or item.get("likeCount") or 0,
                "username": user.get("nickname") or user.get("name") or "未知用户",
                "user_id": user.get("userid") or user.get("user_id") or "",
                "text": strip_html_tags(content),
            }
        )

    return comments, note_title


def _format_time(ts) -> str:
    if not ts:
        return ""
    try:
        ts_int = int(ts)
        if ts_int > 1e12:
            ts_int = ts_int // 1000
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts_int))
    except (ValueError, OSError):
        return str(ts)


# ── 通过 API 获取评论（需要 x-s 签名）────────────────────


def fetch_comments_via_api(
    session: requests.Session,
    note_id: str,
    max_pages: int = 20,
) -> Tuple[List[Dict], List[Dict]]:
    """通过小红书 Web API 获取评论。

    尝试直接调用 API；如果返回签名错误则回退到页面提取方式。
    返回 (main_comments, child_comments)。
    """
    main_comments: List[Dict] = []
    child_comments: List[Dict] = []
    cursor = ""

    for page in range(1, max_pages + 1):
        params = {
            "note_id": note_id,
            "cursor": cursor,
            "top_comment_id": "",
            "image_formats": "jpg,webp,avif",
        }

        try:
            # 先尝试不带签名直接请求
            payload = request_with_retry(session, XHS_API_COMMENT, params)
        except RuntimeError as exc:
            err_msg = str(exc)
            if "签名" in err_msg or "x-s" in err_msg.lower() or "unauthorized" in err_msg.lower():
                _safe_print(f"  API 需要签名认证，回退到页面提取方式")
                break
            _safe_print(f"  第 {page} 页请求失败: {exc}")
            break

        data = payload.get("data") or {}
        items = data.get("comments") or []
        if not items:
            break

        for item in items:
            user = item.get("user_info") or item.get("user") or {}
            comment_id = str(item.get("id") or "")
            parsed = {
                "comment_id": comment_id,
                "parent_comment_id": None,
                "created_at": _format_time(item.get("create_time")),
                "like_count": item.get("like_count") or 0,
                "username": user.get("nickname") or "未知用户",
                "user_id": user.get("userid") or "",
                "text": strip_html_tags(item.get("content") or ""),
            }
            main_comments.append(parsed)

            # 获取子评论
            sub_comment_count = item.get("sub_comment_count") or 0
            if sub_comment_count > 0:
                sub_comments = _fetch_sub_comments(session, note_id, comment_id)
                child_comments.extend(sub_comments)

        cursor = data.get("cursor") or ""
        has_more = data.get("has_more") is True or data.get("has_more") == "true"
        _safe_print(f"  第 {page} 页: {len(items)} 条评论")

        if not has_more or not cursor:
            break

        time.sleep(random.uniform(1.5, 3.5))

    return main_comments, child_comments


def _fetch_sub_comments(
    session: requests.Session,
    note_id: str,
    root_comment_id: str,
    max_pages: int = 3,
) -> List[Dict]:
    result = []
    cursor = ""
    for _ in range(max_pages):
        params = {
            "note_id": note_id,
            "root_comment_id": root_comment_id,
            "cursor": cursor,
            "image_formats": "jpg,webp,avif",
        }
        try:
            payload = request_with_retry(session, XHS_API_COMMENT_SUB, params)
        except RuntimeError:
            break

        data = payload.get("data") or {}
        items = data.get("comments") or []
        if not items:
            break

        for item in items:
            user = item.get("user_info") or item.get("user") or {}
            result.append(
                {
                    "comment_id": str(item.get("id") or ""),
                    "parent_comment_id": root_comment_id,
                    "created_at": _format_time(item.get("create_time")),
                    "like_count": item.get("like_count") or 0,
                    "username": user.get("nickname") or "未知用户",
                    "user_id": user.get("userid") or "",
                    "text": strip_html_tags(item.get("content") or ""),
                }
            )

        cursor = data.get("cursor") or ""
        has_more = data.get("has_more") is True
        if not has_more or not cursor:
            break
        time.sleep(random.uniform(0.8, 1.8))

    return result


# ── 使用 Playwright 获取带签名的评论（主方案）────────────


def fetch_comments_with_playwright(
    note_id: str,
    cookie_text: str,
    max_pages: int = 20,
    headless: bool = True,
) -> Tuple[List[Dict], List[Dict], str]:
    """使用 Playwright 浏览器获取评论（支持 x-s 签名）。

    返回 (main_comments, child_comments, note_title)。
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError("需要安装 playwright: pip install playwright && playwright install chromium")

    main_comments = []
    child_comments = []
    note_title = ""

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(user_agent=USER_AGENT)
        page = context.new_page()

        # 先访问小红书首页设置 Cookie
        page.goto(XHS_HOST, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        # 设置 Cookie
        cookies = []
        for part in cookie_text.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            name, value = part.split("=", 1)
            cookies.append(
                {
                    "name": name.strip(),
                    "value": value.strip(),
                    "domain": ".xiaohongshu.com",
                    "path": "/",
                }
            )
        context.add_cookies(cookies)

        # 访问笔记页面
        note_url = f"{XHS_HOST}/explore/{note_id}"
        page.goto(note_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)

        # 尝试从页面提取标题
        try:
            title_el = page.query_selector("#detail-title") or page.query_selector(".title")
            if title_el:
                note_title = title_el.inner_text()
        except Exception:
            pass

        # 尝试通过 API 获取评论（使用浏览器上下文中的签名函数）
        cursor = ""
        for page_num in range(1, max_pages + 1):
            try:
                comments_data = page.evaluate(
                    """async ([noteId, cursor]) => {
                        try {
                            var params = new URLSearchParams({
                                note_id: noteId,
                                cursor: cursor,
                                top_comment_id: '',
                                image_formats: 'jpg,webp,avif'
                            });
                            var url = '/api/sns/web/v2/comment/page?' + params.toString();
                            var resp = await fetch(url, {
                                method: 'GET',
                                credentials: 'include'
                            });
                            var ct = resp.headers.get('content-type') || '';
                            if (ct.indexOf('json') < 0) {
                                var text = await resp.text();
                                return { error: 'not json: ' + text.substring(0, 100) };
                            }
                            return await resp.json();
                        } catch(e) {
                            return { error: e.message };
                        }
                    }""",
                    [note_id, cursor],
                )
            except Exception as exc:
                _safe_print(f"  Playwright 评论请求失败: {exc}")
                break

            if not isinstance(comments_data, dict) or comments_data.get("error"):
                _safe_print(f"  API 返回错误: {comments_data}")
                break

            data = comments_data.get("data") or {}
            items = data.get("comments") or []
            if not items:
                break

            for item in items:
                user = item.get("user_info") or item.get("user") or {}
                comment_id = str(item.get("id") or "")
                parsed = {
                    "comment_id": comment_id,
                    "parent_comment_id": None,
                    "created_at": _format_time(item.get("create_time")),
                    "like_count": item.get("like_count") or 0,
                    "username": user.get("nickname") or "未知用户",
                    "user_id": user.get("userid") or "",
                    "text": strip_html_tags(item.get("content") or ""),
                }
                main_comments.append(parsed)

                sub_count = item.get("sub_comment_count") or 0
                if sub_count > 0:
                    sub_comments = _fetch_sub_comments_playwright(page, note_id, comment_id)
                    child_comments.extend(sub_comments)

            cursor = data.get("cursor") or ""
            has_more = data.get("has_more") is True
            _safe_print(f"  第 {page_num} 页: {len(items)} 条评论")

            if not has_more or not cursor:
                break

            time.sleep(random.uniform(1.5, 3.0))

        browser.close()

    return main_comments, child_comments, note_title


def _fetch_sub_comments_playwright(page, note_id: str, root_comment_id: str, max_pages: int = 3) -> List[Dict]:
    result = []
    cursor = ""
    for _ in range(max_pages):
        try:
            data = page.evaluate(
                """async ([noteId, rootId, cursor]) => {
                    try {
                        var params = new URLSearchParams({
                            note_id: noteId,
                            root_comment_id: rootId,
                            cursor: cursor,
                            image_formats: 'jpg,webp,avif'
                        });
                        var url = '/api/sns/web/v2/comment/sub/page?' + params.toString();
                        var resp = await fetch(url, { method: 'GET', credentials: 'include' });
                        var ct = resp.headers.get('content-type') || '';
                        if (ct.indexOf('json') < 0) { return { error: 'not json' }; }
                        return await resp.json();
                    } catch(e) {
                        return { error: e.message };
                    }
                }""",
                [note_id, root_comment_id, cursor],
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
            result.append(
                {
                    "comment_id": str(item.get("id") or ""),
                    "parent_comment_id": root_comment_id,
                    "created_at": _format_time(item.get("create_time")),
                    "like_count": item.get("like_count") or 0,
                    "username": user.get("nickname") or "未知用户",
                    "user_id": user.get("userid") or "",
                    "text": strip_html_tags(item.get("content") or ""),
                }
            )

        cursor = payload.get("cursor") or ""
        has_more = payload.get("has_more") is True
        if not has_more or not cursor:
            break
        time.sleep(random.uniform(0.5, 1.5))

    return result


# ── 去重与格式化 ──────────────────────────────────────────


def deduplicate_comments(comments: List[Dict]) -> List[Dict]:
    seen = set()
    result = []
    for item in comments:
        cid = item.get("comment_id")
        if not cid or cid in seen:
            continue
        seen.add(cid)
        result.append(item)
    return result


def comments_to_markdown(meta: Dict, comments: List[Dict]) -> str:
    lines = [
        "# 小红书评论导出",
        "",
        f"- URL: {meta.get('url', '')}",
        f"- 笔记ID: {meta.get('note_id', '')}",
        f"- 笔记标题: {meta.get('note_title', '')}",
        f"- 一级评论数: {meta.get('main_comment_count', 0)}",
        f"- 二级评论数: {meta.get('child_comment_count', 0)}",
        f"- 去重后总数: {meta.get('total_unique_count', 0)}",
        f"- 抓取时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 评论明细",
        "",
    ]
    if not comments:
        lines.append("_无可用评论数据_")
        return "\n".join(lines)

    for idx, item in enumerate(comments, start=1):
        lines.append(f"### {idx}. {item.get('username') or '未知用户'}")
        lines.append(f"- 评论ID: `{item.get('comment_id')}`")
        parent_id = item.get("parent_comment_id")
        if parent_id:
            lines.append(f"- 父评论ID: `{parent_id}`")
        lines.append(f"- 时间: {item.get('created_at') or ''}")
        lines.append(f"- 点赞: {item.get('like_count')}")
        text = (item.get("text") or "").replace("\n", "  \n")
        lines.append(f"- 内容: {text}")
        lines.append("")
    return "\n".join(lines)


# ── 主入口 ────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="使用本地小红书 Cookie 抓取小红书评论")
    parser.add_argument("--url", required=True, help="小红书笔记 URL")
    parser.add_argument("--cookie-file", default="xhs_cookie.txt", help="Cookie 文件路径 (默认: xhs_cookie.txt)")
    parser.add_argument("--max-pages", type=int, default=20, help="最大抓取页数 (默认: 20)")
    parser.add_argument("--output", default="xhs_comments.json", help="JSON 输出路径")
    parser.add_argument("--output-md", default="xhs_comments.md", help="Markdown 输出路径")
    parser.add_argument("--no-playwright", action="store_true", help="不使用 Playwright，仅用 requests + Cookie")
    parser.add_argument("--headless", action="store_true", default=True, help="Playwright 无头模式 (默认)")
    parser.add_argument("--no-headless", action="store_true", help="Playwright 显示浏览器窗口")
    args = parser.parse_args()

    cookie_text = read_cookie(Path(args.cookie_file))
    note_id = extract_note_id(args.url)
    _safe_print(f"笔记 ID: {note_id}")

    use_playwright = not args.no_playwright
    headless = args.headless and not args.no_headless

    main_comments: List[Dict] = []
    child_comments: List[Dict] = []
    note_title = ""

    if use_playwright:
        _safe_print("使用 Playwright 模式获取评论...")
        try:
            main_comments, child_comments, note_title = fetch_comments_with_playwright(
                note_id, cookie_text, max_pages=args.max_pages, headless=headless
            )
        except RuntimeError as exc:
            _safe_print(f"Playwright 不可用: {exc}")
            _safe_print("回退到 requests 模式...")
            use_playwright = False

    if not use_playwright:
        _safe_print("使用 requests + Cookie 模式获取评论...")
        session = build_session(cookie_text)

        # 先尝试 API 方式
        main_comments, child_comments = fetch_comments_via_api(session, note_id, args.max_pages)

        # 如果 API 结果不够，尝试页面提取
        total = len(main_comments) + len(child_comments)
        if total < 10:
            _safe_print("API 结果不足，尝试从页面 HTML 提取...")
            page_comments, page_title = fetch_comments_from_page(session, note_id)
            if page_comments:
                note_title = note_title or page_title
                existing_ids = {c["comment_id"] for c in main_comments}
                for c in page_comments:
                    if c["comment_id"] not in existing_ids:
                        main_comments.append(c)

    all_comments = deduplicate_comments(main_comments + child_comments)

    # 输出结果
    _safe_print(f"\n{'='*60}")
    _safe_print(f"抓取结果: 一级 {len(main_comments)} 条, 二级 {len(child_comments)} 条, 去重后 {len(all_comments)} 条")
    _safe_print(f"{'='*60}")

    for idx, item in enumerate(all_comments, start=1):
        username = item.get("username") or "未知用户"
        parent = item.get("parent_comment_id")
        prefix = "  └─ 回复" if parent else ""
        _safe_print(f"[{idx}] {prefix}{username} | {item.get('created_at', '')} | 赞{item.get('like_count', 0)}")
        _safe_print(f"    {item.get('text', '')}")
        _safe_print()

    output_data = {
        "url": args.url,
        "note_id": note_id,
        "note_title": note_title,
        "main_comment_count": len(main_comments),
        "child_comment_count": len(child_comments),
        "total_unique_count": len(all_comments),
        "comments": all_comments,
    }

    Path(args.output).write_text(
        json.dumps(output_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    md_text = comments_to_markdown(output_data, all_comments)
    Path(args.output_md).write_text(md_text, encoding="utf-8")

    _safe_print(
        f"{'='*60}\n"
        f"抓取完成，"
        f"一级 {len(main_comments)} 条，二级 {len(child_comments)} 条，去重后 {len(all_comments)} 条，\n"
        f"已写入: {args.output} / {args.output_md}"
    )


if __name__ == "__main__":
    main()
