# Dify 集成 - 小红书评论抓取节点

在 Dify 工作流中使用本项目的评论抓取功能。

## 使用方法

1. 在 Dify 工作流中添加一个 **代码执行** 节点
2. 将 `dify_node.py` 的全部内容粘贴到代码编辑器中
3. 添加两个输入变量：
   - `url`（string）：小红书笔记 URL
   - `cookie`（string）：小红书登录 Cookie（Header 格式）
4. 设置输出变量名为 `result`

## 输入参数

| 变量名 | 类型 | 说明 |
|--------|------|------|
| `url` | string | 小红书笔记 URL，例如 `https://www.xiaohongshu.com/explore/69509ad800000000220212d8` |
| `cookie` | string | 小红书 Cookie，格式：`web_session=xxx; a1=xxx; ...` |

## Cookie 获取

运行主项目的 Cookie 获取服务获取 Cookie：

```bash
# 本地
get-xhs-cookie.bat

# 或 Docker
cd docker && docker build -t xhs-cookie-web . && docker run --rm -p 5000:5000 -v "$(pwd)/data:/app/data" xhs-cookie-web
```

浏览器访问 http://localhost:5000 扫码或手动粘贴 Cookie。

## 运行模式

代码节点会按以下优先级自动选择运行模式：

1. **Playwright 无头模式**（推荐）：自动安装并使用 Chromium 无头浏览器，自动处理 x-s 签名。Dify 沙箱中需允许安装 playwright 包。
2. **HTTP 模式**（回退）：纯 requests 调用，不打开浏览器。可能因缺少 x-s 签名而失败。

### Dify 沙箱配置

如果 Dify 代码沙箱不允许安装 playwright，代码会自动回退到 HTTP 模式。建议：
- 在 Dify 的代码节点依赖中声明 `requests>=2.31.0`（必需）
- `playwright>=1.40.0` 可选（推荐，可大幅提高抓取成功率）

## 输出结构

```json
{
  "result": "# 小红书评论导出\n...",    // Markdown（主输出）
  "markdown": "# 小红书评论导出\n...",   // Markdown
  "json": {...},                         // 结构化字典，含 meta + comments
  "text": "用户名: 评论内容\n...",        // 纯文本
  "list": ["用户名: 评论内容", ...],      // 字符串数组
  "count": 68,                           // 评论总数
  "error": ""                            // 错误信息（成功时为空）
}
```
