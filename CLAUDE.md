# CLAUDE.md

This file provides guidance to Kscc (claudexxxxxx.ai/code) when working with code in this repository.

## Project Overview

GetRedNoteData — 小红书（Xiaohongshu / RedNote）笔记评论抓取工具。支持 CLI 抓取、Docker Web Cookie 获取、Dify 集成。

参考项目：`K:\lab\GetWeiboData\`、`K:\lab\GetTiebaPage\`、`K:\lab\bilicommentsGet\`

## Architecture

```
fetch_xhs_comments.py  ──  主抓取脚本（CLI），支持 Playwright 和 HTTP 两种模式
xhs_cookie_server.py   ──  Flask Cookie 获取服务（本地运行）
Dify/dify_node.py      ──  Dify 代码节点（自包含，支持 Playwright/HTTP 自动降级）
docker/                ──  Docker 部署的 Cookie 获取服务
```

**关键约束：**
- XHS 评论 API 需要登录 Cookie 才能访问（返回 -101 无权限）
- XHS Web API 需要 `x-s` 签名参数，由浏览器 JS 自动生成
- Playwright 无头模式可自动处理 x-s 签名（推荐方式）
- 纯 HTTP 模式（requests）可能因缺少 x-s 签名而失败

## Commands

```bash
# 安装依赖
pip install -r requirements.txt
playwright install chromium  # 首次使用需安装浏览器

# 启动 Cookie 获取服务
python xhs_cookie_server.py          # 本地，访问 http://127.0.0.1:5000
# 或
get-xhs-cookie.bat                   # Windows 一键启动

# 抓取评论
python fetch_xhs_comments.py --url "URL"                         # Playwright 模式
python fetch_xhs_comments.py --url "URL" --no-playwright         # HTTP 模式
python fetch_xhs_comments.py --url "URL" --no-headless           # 有头浏览器（调试用）

# Docker Cookie 服务
cd docker && docker build -t xhs-cookie-web . && docker run --rm -p 5000:5000 -v "$(pwd)/data:/app/data" xhs-cookie-web
```

## Code Patterns

- Cookie 文件格式：单行 Header 格式 `name1=value1; name2=value2; ...`，保存在 `xhs_cookie.txt`
- 评论数据结构：`{comment_id, parent_comment_id, created_at, like_count, username, user_id, text}`
- 输出格式：JSON (`xhs_comments.json`) + Markdown (`xhs_comments.md`)
- Dify 节点返回 dict：`{result, markdown, json, text, list, count, error}`

## Testing

需有效 Cookie 才能测试。测试 URL：
- `https://www.xiaohongshu.com/search_result/69daa05e000000001a026a3f` — 预期 ~25 条评论
- `https://www.xiaohongshu.com/explore/69509ad800000000220212d8` — 预期 ~68 条评论
