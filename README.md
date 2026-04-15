# GetRedNoteData - 小红书评论抓取工具

小红书（RedNote / Xiaohongshu）笔记评论抓取工具，支持 CLI 抓取、Docker Web Cookie 获取、Dify 集成。

## 项目结构

```
GetRedNoteData/
├── fetch_xhs_comments.py   # 主抓取脚本（CLI）
├── xhs_cookie_server.py    # Cookie 获取工具（本地弹窗/Web 服务）
├── templates/index.html    # Web UI 页面
├── requirements.txt        # Python 依赖
├── fetch-comments.bat      # Windows 一键抓取评论
├── get-xhs-cookie.bat      # Windows 一键获取 Cookie
├── Dify/
│   ├── dify_node.py        # Dify 代码节点（直接粘贴使用）
│   ├── requirements.txt    # Dify 依赖
│   └── README.md           # Dify 使用说明
└── docker/
    ├── app.py              # Docker 版 Flask 服务（手动粘贴 Cookie）
    ├── Dockerfile
    ├── requirements.txt
    └── templates/
        └── index.html
```

## 快速开始

### 1. 获取 Cookie

**方式一：Windows bat 启动（推荐）**

```
get-xhs-cookie.bat
```
会弹出浏览器窗口，用小红书 App 扫码登录，Cookie 自动保存到 `xhs_cookie.txt`。

**方式二：命令行**

```bash
pip install -r requirements.txt
playwright install chromium

# 本地窗口模式（弹出浏览器，扫码登录）
python xhs_cookie_server.py --local

# Web 服务模式（手动粘贴 Cookie）
python xhs_cookie_server.py --port 5000
```

**方式三：Docker 部署（手动粘贴 Cookie）**

```bash
cd docker
docker build -t xhs-cookie-web .
docker run --rm -p 5000:5000 -v "$(pwd)/data:/app/data" xhs-cookie-web
```
浏览器访问 http://localhost:5000，手动粘贴 Cookie。

**方式四：手动获取**

1. 浏览器登录小红书网页版（www.xiaohongshu.com）
2. 按 F12 → Network → 复制 Cookie Header 值
3. 保存到 `xhs_cookie.txt`

### 2. 抓取评论

**Windows bat 启动：**

```
fetch-comments.bat
```
按提示输入小红书笔记 URL。

**命令行：**

```bash
# 使用 Playwright 模式（推荐，自动处理 x-s 签名）
python fetch_xhs_comments.py --url "https://www.xiaohongshu.com/explore/69509ad800000000220212d8"

# 不使用 Playwright（纯 requests + Cookie，可能获取较少评论）
python fetch_xhs_comments.py --url "..." --no-playwright
```

**命令行参数：**

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--url` | （必填） | 小红书笔记 URL |
| `--cookie-file` | `xhs_cookie.txt` | Cookie 文件路径 |
| `--max-pages` | `20` | 最大抓取页数 |
| `--output` | `xhs_comments.json` | JSON 输出路径 |
| `--output-md` | `xhs_comments.md` | Markdown 输出路径 |
| `--no-playwright` | - | 不使用 Playwright |
| `--no-headless` | - | Playwright 显示浏览器窗口 |

### 3. Dify 集成

详见 [Dify/README.md](Dify/README.md)。

## 输出格式

### JSON（`xhs_comments.json`）

```json
{
  "url": "https://www.xiaohongshu.com/...",
  "note_id": "69509ad800000000220212d8",
  "note_title": "笔记标题",
  "main_comment_count": 50,
  "child_comment_count": 18,
  "total_unique_count": 68,
  "comments": [
    {
      "comment_id": "xxx",
      "parent_comment_id": null,
      "created_at": "2026-04-15 12:00:00",
      "like_count": 10,
      "username": "用户昵称",
      "user_id": "xxx",
      "text": "评论内容"
    }
  ]
}
```

### Markdown（`xhs_comments.md`）

包含元信息头 + 按序号排列的评论明细。

## 依赖

- Python 3.10+
- Flask（Cookie Web 服务）
- requests（HTTP 请求）
- playwright（推荐，用于评论抓取和 Cookie 获取；安装：`pip install playwright && playwright install chromium`）

## 测试 URL

以下 URL 用于验证抓取功能（需有效 Cookie）：

```
https://www.xiaohongshu.com/search_result/69daa05e000000001a026a3f?xsec_token=AB_PDgFrwkiBD84OHTCIaZj-OacWh4zfIcdiGom7D4zYY=&xsec_source=pc_search
# 预期：~25 条评论

https://www.xiaohongshu.com/explore/69509ad800000000220212d8?xsec_token=AB8Sbl3jJOKJasETv3CyRy98IJD7zLyDZa_H0Y6dix_rU=&xsec_source=pc_user
# 预期：~68 条评论
```

## 工作原理

1. **Cookie 获取**：Playwright 弹出浏览器窗口，用户扫码登录后自动提取 Cookie
2. **评论抓取**：
   - Playwright 模式：启动无头 Chromium，注入 Cookie，在浏览器上下文中调用 XHS API（自动处理 x-s 签名）
   - HTTP 模式：用 requests + Cookie 直接调用 API（可能因缺少 x-s 签名失败）
3. **数据处理**：去重 → 格式化 → 输出 JSON + Markdown
4. **Dify 集成**：代码节点同理，支持 Playwright 和 HTTP 两种模式自动降级
