---
status: accepted
---

# 媒体按登录与项目权限读取，浏览器靠只随媒体路径发送的媒体 Cookie 加载

ADR 0071 让静态媒体维持匿名可读，前提是「单管理员自托管，威胁模型不含未授权读取媒体的攻击者」。Spec #43 引入多个账号与按项目授权后，这个前提不再成立：只被授权项目 A 的成员，只要知道项目 B 的名称与文件路径，就能打开 B 的图片与视频。本决策取代 0071 的「静态媒体维持匿名可读」一节与「明确不采用 Cookie 认证」一条（Issue #52）。

**媒体端点自己认证，并按项目权限读取。** `GET /api/v1/files/{project}/{path}` 与 `GET /api/v1/global-assets/{type}/{filename}` 不挂 router 级登录依赖，改用端点自带的 `get_media_user`：带 `Authorization: Bearer` 就只认 Bearer（会话 JWT、API Key、内嵌 Agent 令牌），不回退到 Cookie；没带就读媒体 Cookie。项目媒体再按 `require_project_access` 的同一套规则（`access_of`）要求 `view`：内嵌 Agent 的令牌只看得到会话项目，API Key 按所属账号的授权。全局资产库对所有登录账号可见，全局媒体只要求登录；内嵌 Agent 的令牌碰不到资产库接口，全局媒体对它一律 404。`AUTH_ENABLED=false` 时两个端点照旧匿名可读。

**未登录 401，看不到的项目与文件不存在同形 404。** 没有凭据、凭据无效或账号已失效时返回 401。它在查找项目与文件之前返回，对任何路径都一样，不泄露项目或文件是否存在；401 还让前端与外部客户端知道该重新登录，比 404 好排查。登录了但看不到项目时返回与文件不存在逐字节相同的 404，而且先于路径越界检查：看不到的项目里，越界路径也是 404，403 只会出现在调用者看得到的项目里，不成为别人项目的存在性探针。

**媒体 Cookie 的形状。** 名称 `arcreel_media`，`HttpOnly`、`SameSite=Strict`，经 HTTPS 到达时加 `Secure`。是否 HTTPS 只看 `request.url.scheme`，不自己读客户端可伪造的 `X-Forwarded-Proto`：反向代理终止 TLS 时由 uvicorn 按 `FORWARDED_ALLOW_IPS` 只信任代理送来的头并改写 scheme，也可以设 `AUTH_COOKIE_SECURE=true` 一律加 `Secure`；`Path` 一个是 `/api/v1/files`，一个是 `/api/v1/global-assets`，两个媒体端点各下发一份同值 Cookie，其他接口的请求不会带上它。值是 `purpose=media` 的 JWT，带账号 id、令牌版本与会话 JWT 相同的到期时刻：

- 改密码、管理员停用或改角色会让令牌版本变化，Cookie 与会话 JWT 同时失效，不需要服务端记录黑名单。
- `verify_token` 拒收带 `purpose` 的令牌，Cookie 被窃取也当不了 Bearer；它只被两个媒体端点接受，两处都只有 GET，因此不存在 CSRF 面。测试把它发给其余全部操作，断言一律 401。
- 只给网页登录的会话 JWT 配 Cookie：API Key 与内嵌 Agent 读媒体直接带 Bearer，不下发 Cookie。

**Cookie 与前端会话同步。** 会话 JWT 仍存在 `localStorage`，没有 refresh token，有效期 7 天。Cookie 在三处下发：登录（`POST /auth/token`）、改密码（`POST /auth/password`，换上新令牌版本的 Cookie），以及 `POST /auth/media-session`。前端载入时若本地有令牌，先调用 `media-session` 补发 Cookie，再结束载入状态，首屏的图片与视频因此不会缺 Cookie。它覆盖升级前就已登录的会话和浏览器清掉 Cookie 的情况；令牌已被拒（401）时直接回登录页，网络错误或 5 秒超时则照常进入。主动登出调用公开的 `POST /auth/logout`，由服务端下发过期的同名 Cookie，脚本删不掉 HttpOnly Cookie。令牌被 401 拒绝时不用删：Cookie 与令牌同账号、同版本、同到期，已经一起失效。

**`<img>` / `<video>` 的 src 不改。** 所有媒体引用都是同源相对路径（`/api/v1/files/...`、`/api/v1/global-assets/...`），浏览器自动带上 Cookie；前端用 `fetch` 取媒体的地方默认 `credentials: "same-origin"`，同样会带。ADR 0071 已要求浏览器访问与后端同源，这仍是本方案的前提。

**缓存改为 private。** 带版本键的媒体响应从 `public, max-age=31536000, immutable` 改为 `private, max-age=31536000, immutable`，不让 CDN 等共享缓存把一位成员取到的媒体交给别人。浏览器本地缓存仍会保留：同一个浏览器里换成权限较少的账号登录后，已缓存的带版本键媒体可能直接从本地缓存显示，直到缓存被清掉。这是本机缓存，不经网络，我们接受。

## 明确不采用

- **把会话 JWT 本身放进 Cookie。** 实现更少，但 Cookie 与 Bearer 成了同一份凭据，任何误接受 Cookie 的端点都等于完整登录。独立的 `purpose=media` 令牌把可用范围限定在媒体读取。
- **`Path=/api/v1` 一个 Cookie 覆盖全部。** 写入请求也会带上它，是否被接受只靠每个依赖不读它来保证；按媒体路径限定后，写入端点根本收不到这个 Cookie。
- **签名媒体 URL（`?sig=`）。** 约五十处 `<img>` / `<video>` src 都要改成先换签名，复制链接与缓存键也随签名变化；凭证还会进入访问日志，正是 0071 要拿掉的形态。
- **未登录也回 404。** 只有一种状态码更「不透露」，但未登录时 401 本来就与路径无关，不泄露任何信息，反而让客户端无法区分「该登录」与「没有权限」。

## Consequences

- 词汇表新增「媒体 Cookie」，「浏览器原生请求」的成因改为媒体 Cookie 与下载 token。
- `docs/security/threat-model.md` 的公开路由、令牌影响与重审触发条件随之更新；部署文档不再说「媒体以网址公开读取，权限不等于媒体隔离」，并提醒不要为媒体路径开启共享缓存。
- 认证覆盖测试不再把媒体端点列为公开端点：匿名请求它们与其他受保护端点一样断言 401。
- 看不到的项目与缺文件的 404 内容逐字节相同，但耗时有细微差别：看不到的项目在权限检查后立即返回，存在的项目还要解析路径、查看文件。要靠这个差别探测项目是否存在，需要大量重复请求与稳定的网络计时，我们不为此加入人为延迟。
- 公开的 `POST /auth/logout` 能被其他网站跨站触发，后果只是删掉媒体 Cookie；会话令牌不受影响，下次载入页面时 `media-session` 会重新下发。
- 远程 MCP 工具返回的媒体地址（如成片的下载地址）需要客户端带 API Key 作 Bearer 读取，读取范围与 MCP 工具相同。
