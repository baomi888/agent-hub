# 知穗商城与模拟支付

目标地址 `https://pay.myzhisui.cn`。Spring Boot 和 Go 是同一服务的两种实现，使用同一套 HTTP 接口、PostgreSQL 迁移与静态商城页面。一个环境运行其中一版即可。首期商品是示例 VIP 月卡和练习资料包，目录价格由数据库提供。模拟付款发放商城内的模拟权益。

## 业务行为

- **身份**。浏览器在商城域调用 `POST https://myzhisui.cn/api/auth/pay-session`，携带 Agent Hub 自己的会话 Cookie。主站沿用现有登录校验，为该用户签发 120 秒的商城凭证，只允许配置的商城 Origin 读取响应。浏览器只在内存中保存该凭证，以 Bearer 请求商城。
- **下单**。用户和商品最多有一笔未结束订单。已有 `CREATED` 订单沿用商品和金额快照，重试生成表单。已有未过期的 `PENDING` 订单复用保存的表单。订单已支付、已关闭或不存在时，可以新建订单。金额使用人民币分。
- **确认与关单**。订单记录预支付时选择的渠道。签名回调和定时补查都提交标准收款结果，订单确认时核对渠道、订单号、金额、币种和有效期。到期后由渠道确认是否关单，有已受理的付款则先确认到账。模拟渠道把收款与关闭检查串行化，避免在到期时遗漏已受理的付款。
- **领域事件**。订单写入 `payment.succeeded` 后，商城权益处理器用事件中的商品权益快照发放购买记录及 VIP。支付状态、事件和本地权益仍在一个事务内提交，重复确认只生效一次。`pay.outbox` 保留持久事件，`LISTEN zhisui_payment_succeeded` 可以收到提交后的事件 ID。外部消费者可用事件 ID 去重，并从 outbox 补读漏掉的事件。

## 接入新渠道

Java 的 `PaymentChannel` 和 Go 的 `paymentChannel` 把渠道差异限制在预支付与查单关单两项操作。新增适配器后，在 Go 启动入口注册渠道，或让 Spring 注入有唯一渠道 ID 的适配器。新订单用 `PAY_DEFAULT_CHANNEL` 选择渠道，已有订单继续按记录的渠道处理。切换默认值时，需保留仍有未结订单的渠道适配器。

渠道创建预支付时以商户订单号作为幂等键，并使用订单快照中的有效期。到期时只有渠道明确确认该商户订单已不可付款，订单才能关闭。渠道应保证这一结果在并发或重试预支付时仍有效。确认已收款时可直接恢复表单尚未保存的订单。渠道调用应设置超时，补查任务带有短租约，使调用失败后仍能继续处理其他订单。渠道回调端点负责验签和转成标准收款结果，订单流程负责幂等确认。新渠道的收银台表现可由页面按渠道增加对应渲染方式。

## 本地运行和域名配置

1. 创建独立 PostgreSQL 16+ 数据库和应用账号，按顺序执行 `psql -v ON_ERROR_STOP=1 -f payments/db/001_store.sql -f payments/db/002_channel_boundary.sql`。从首版升级时，先停止首版支付进程，再单独执行 `002_channel_boundary.sql` 并启动新版。迁移会将旧订单标记为 `mock`，保留其支付状态、购买记录及权益。应用数据库账号需要访问 `pay` schema、函数和表。
2. 为支付进程设置 `PAY_ENABLE_MOCK=true`，并分别设置至少 32 字节的 `PAY_IDENTITY_SECRET` 与 `PAY_CALLBACK_SECRET`。两者须不同。仅将 `PAY_IDENTITY_SECRET` 同步到 Agent Hub 后端，并设置 `PAY_PUBLIC_ORIGIN=https://pay.myzhisui.cn`。
3. 配置数据库连接。运行服务后，通过 `GET /healthz` 检查连接与数据库迁移。
4. 在主站发布商城凭证端点。`pay.myzhisui.cn` 当前指向 NATAPP，使用现有隧道时需要核对隧道连接、HTTPS 配置和本地转发目标。若使用直接面向公网的 Nginx，可按实际入口配置 DNS、TLS 和 [Nginx 示例](pay.myzhisui.cn.nginx.conf.example)。

| 变量 | 默认值 |
| --- | --- |
| `PAY_DB_HOST`、`PAY_DB_PORT` | `127.0.0.1`、`5432` |
| `PAY_DB_NAME`、`PAY_DB_USER` | `zhisui_pay`、`zhisui_pay` |
| `PAY_DB_PASSWORD` | 由部署环境注入 |
| `PAY_DB_SSLMODE` | `require`，本地临时无 TLS 库可用 `disable` |
| `PAY_BIND`、`PAY_PORT` | `127.0.0.1`、`8090` |
| `PAY_HUB_ORIGIN` | `https://myzhisui.cn` |
| `PAY_DEFAULT_CHANNEL` | `mock`，须已启用对应适配器 |
| `PAY_ORDER_TTL_SECONDS`、`PAY_CHECK_SECONDS` | `900`、`10` |
| `PAY_WEB_ROOT` | Go 的 `../web`，从 `payments/go` 启动时生效 |

从仓库根目录构建 Java 版，需要 Java 17+ 和 Maven。

```sh
mvn -f payments/java/pom.xml package
java -jar payments/java/target/payment-store-0.1.0.jar
```

运行 Go 版，需要 Go 1.23+。

```sh
cd payments/go
go build -o payment-store .
./payment-store
```

浏览器联调时，主站与商城建议通过 HTTPS 同站子域代理访问，也可统一使用 `localhost` 或统一使用 `127.0.0.1` 的不同端口。主站的 `PAY_PUBLIC_ORIGIN` 应与浏览器商城地址完全一致，商城的 `PAY_HUB_ORIGIN` 应与浏览器主站地址一致。

## API

以下路径均相对 `/api/pay/v1`。返回的时间戳为 Unix 秒，订单列表和购买记录分别返回最近 50 笔。

| 请求 | 功能 |
| --- | --- |
| `GET /config` | 返回主站登录地址 origin |
| `GET /products` | 查看商品 |
| `POST /orders` | 使用 `{"productId":"vip-30d"}` 下单或续用未支付订单 |
| `GET /orders`、`GET /orders/{id}` | 查看自己的订单 |
| `POST /orders/{id}/simulate` | 模拟自己订单的支付，支持 `?notify=false` 复现漏通知 |
| `GET /entitlements` | 查看模拟 VIP 到期时间和购买记录 |
| `POST /channels/mock/notify` | 模拟渠道通知，JSON 包含 `orderId`、`amountMinor`、`currency` |

模拟回调的 `X-Pay-Signature` 为 `HMAC-SHA256(原始请求体, PAY_CALLBACK_SECRET)` 的小写十六进制签名。成功处理和已确认的重复回调都返回 `204`。

## 验收

用测试库和测试密钥启动任一版本。服务设置 `PAY_ORDER_TTL_SECONDS=5` 和 `PAY_CHECK_SECONDS=1`，在仓库根目录运行 `python payments/contract_test.py -v`。契约测试默认连接 `http://127.0.0.1:8090`，通过 `PAY_TEST_URL` 可覆盖。测试进程的 `PAY_IDENTITY_SECRET` 和 `PAY_CALLBACK_SECRET` 必须与测试服务一致。测试默认值可在 [契约测试](contract_test.py) 中查看。

在测试库执行 `psql -v ON_ERROR_STOP=1 -f payments/db/test_channel_boundary.sql`，可验证非模拟渠道的收款确认、跨渠道拒绝、重复确认和需要渠道确认的超时关单。测试事务末尾回滚。

真实支付渠道、退款和主站会员权益属于后续交付。当前数据库记录与商品价格仅用于模拟环境。
