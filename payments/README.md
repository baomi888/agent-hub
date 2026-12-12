# 知穗商城与模拟支付

目标地址 `https://pay.myzhisui.cn`。Spring Boot 和 Go 是同一服务的两种实现，使用同一套 HTTP 接口、PostgreSQL 迁移与静态商城页面。一个环境运行其中一版即可。首期商品是示例 VIP 月卡和练习资料包，目录价格由数据库提供。模拟付款发放商城内的模拟权益。

## 业务行为

- **身份**。浏览器在商城域调用 `POST https://myzhisui.cn/api/auth/pay-session`，携带 Agent Hub 自己的会话 Cookie。主站沿用现有登录校验，为该用户签发 120 秒的商城凭证，只允许配置的商城 Origin 读取响应。浏览器只在内存中保存该凭证，以 Bearer 请求商城。
- **下单**。用户和商品最多有一笔未结束订单。已有 `CREATED` 订单沿用商品和金额快照，重试生成表单。已有未过期的 `PENDING` 订单复用保存的表单。订单已支付、已关闭或不存在时，可以新建订单。金额使用人民币分。
- **确认与关单**。订单记录预支付时选择的渠道。签名回调和定时补查都提交标准收款结果，订单确认时核对渠道、订单号、金额、币种和有效期。到期后由渠道确认是否关单，有已受理的付款则先确认到账。模拟渠道把收款与关闭检查串行化，避免在到期时遗漏已受理的付款。
- **领域事件**。订单写入 `payment.succeeded` 后，商城权益处理器用事件中的商品权益快照发放购买记录及 VIP。支付状态、事件和本地权益仍在一个事务内提交，重复确认只生效一次。`pay.outbox` 保留持久事件，`LISTEN zhisui_payment_succeeded` 可以收到提交后的事件 ID。外部消费者可用事件 ID 去重，并从 outbox 补读漏掉的事件。

## 支付状态与超时

| 订单状态 | 含义 | 后续处理 |
| --- | --- | --- |
| `CREATED` 已创建 | 本地已保存订单及商品金额快照，预支付表单尚未保存 | 再次下单沿用同一订单号。若渠道已确认收款，可直接进入 `PAID` |
| `PENDING` 待支付 | 已保存预支付表单，商城仍在等待渠道确认 | 用户尚未付款、正在渠道付款，以及渠道已扣款但通知尚未送达，在商城均显示为待支付 |
| `PAID` 已支付 | 渠道的可信收款结果与订单匹配 | 发放权益并记录一次 `payment.succeeded`。重复确认返回同一结果 |
| `CLOSED` 已关闭 | 订单已到期，渠道确认该单不可再付款 | 用户可以重新下单 |

1. **页面查本地订单。** 打开待处理订单后，页面每隔 2 秒查询商城订单。请求失败时显示正在重试并继续查询。关页后服务端仍处理渠道通知和定时补查。
2. **服务端核对渠道结果。** 签名回调和定时补查都进入同一个确认逻辑，核对原渠道、订单号、金额、币种和渠道收款时间。相同结果重复送达只确认一次。支付状态、成功事件和本地权益在同一个数据库事务提交。
3. **到期先查再关。** 默认从创建订单起计时 15 分钟，服务端默认每 10 秒扫描一次到期补查任务。到期时，若渠道显示付款在有效期内已受理，即使通知晚到也确认 `PAID`。若渠道状态未知或查单超时，订单保持待处理并重试。只有渠道明确确认不可再支付，且本地已过期，订单才进入 `CLOSED`。同一用户和商品只保留一笔未结束订单。
4. **真实渠道的异常边界。** 当前模拟渠道会拒绝到期后继续付款。通用结算也会拒绝晚于或恰好等于截止时间的收款记录。已关单后发现渠道收款时进入异常核对。仍待支付、渠道却在截止后才收款属于另一类异常，接入真实渠道时需增加相应处置。

状态转换及补查任务见 [渠道边界迁移](db/002_channel_boundary.sql)。

## 取消支付

买家在待处理订单的详情里点击「取消支付」后，两个前端版本都会立即显示「取消处理中」并收起付款与取消操作。Java 和 Go 后端在原订单保存取消时间。取消请求超时或响应不可用时，浏览器先查同一笔订单，按商城实际记录继续显示处理进度或恢复可用操作。已有取消请求的订单再次下单时仍返回原订单，直到渠道确认关单。

后台按原支付渠道查单。渠道确认已收款后，沿用正常支付确认流程，订单显示「已支付」。渠道确认不可再付款后，订单进入 `CLOSED`，有效期内提交的取消显示「已取消」，到期关闭显示「已关闭」。渠道暂时无法确认时继续补查。重复取消返回同一订单，已支付订单可在原详情走退款流程。 [取消支付架构图](../docs/架构图_2026-12-09_知穗商城取消支付.md) · [取消支付迁移](db/005_cancel_payment.sql)

## 模拟退款

Java 和 Go 两版均支持已支付模拟订单的全额退款。登录后可在「我的订单」查看自己的订单，进入详情申请退款并查看进度。购买记录保留原交易，已退款的购买附带 `refundedAt`。当前渠道只处理模拟资金。

1. **原订单关联独立退款单。** 退款单记录原订单、申请人、原渠道、实付金额与币种。退款单流转为 `REQUESTED`（已申请）→ `PROCESSING`（处理中）→ `SUCCEEDED`（已退款）或 `FAILED`（明确失败）。原订单保留 `PAID` 收款事实，页面按退款单显示进度。
2. **事务内校验和防重。** 创建退款单时锁定原订单。订单必须属于当前用户且已支付，退款金额固定为原实付金额。并发提交或重复申请返回同一退款单。本阶段一笔订单最多创建一笔退款单。
3. **异步提交并确认。** 定时任务按原渠道查询退款结果，查不到最终结果时以同一退款单号幂等提交。签名回调和主动补查共用确认逻辑，核对原渠道、退款单号、金额及币种。确认成功后写入一次 `refund.succeeded`。模拟渠道测试默认通过主动补查确认，模拟签名回调也可独立提交结果。
4. **按原订单处理权益。** 退款成功事件会标记对应购买，并回收该订单尚未使用的 VIP 时段。其后的连续续费保留各自的剩余时长，有空档的后续购买保留原生效时间。会员权益与模拟退款状态在一个数据库事务提交。迁移会从历史购买重建每笔 VIP 时段，不一致的账户会进入 `pay.vip_ledger_review`，核对后才可办理该账户的 VIP 退款。

真实渠道可通过独立的 `RefundChannel` / `refundChannel` 适配器接入，需要按渠道规范处理受理但未到账、退款异常和部分退款。 [微信支付退款开发指引](https://pay.wechatpay.cn/doc/v3/merchant/4013071031)

## 关单后发现收款

渠道已收款和商城已关单都要留痕。已验签的回调、原渠道查单和可信账单导入统一调用 `pay.record_payment_evidence`。已关单的收款按原渠道和渠道交易号去重，保存商户订单号、金额、币种、渠道收款时间、首次发现时间和来源。导入账单时同时保存账单引用。同一笔已收款凭证可以同时拥有回调、查单、账单三种来源。异常凭证和 `payment.closed_order_paid` 告警事件在同一事务落库，签名回调在提交后返回 `204`。

### 什么时候补发，什么时候退款

| 已核实的情况 | 处置 |
| --- | --- |
| 用户申请了取消、渠道收款时间已到或超过付款截止，或者有一笔同商品的新订单仍在处理或已付款 | 运营确认后原路全额退款。原订单保留关单记录，由独立退款单跟踪结果 |
| 商城因超时关单，渠道在截止前已收款，没有用户取消请求、同商品的替代订单或既有发货和退款记录 | 运营可以补发。沿用原商品快照和原付款时间。会员从补发时开始计时，有效会员在现有期限后续接 |
| 金额、币种、渠道交易号或收款时间的证据冲突 | 进入人工核对。确认前挂起补发和退款 |

运营执行处置前应核对原渠道的收款与退款记录，确认交易尚未通过其他入口退款。数据库记录处置人、时间、原因，锁住同一订单以防并发选择补发和退款。补发后按原订单发布一次支付成功事件。退款沿用现有渠道后台任务和同一笔退款单号，渠道确认成功后才显示「已退款」。渠道明确报退款失败时，保留原退款单和告警供运营向渠道核对。

### 告警与对账

- 告警存入 `pay.outbox`，事件包括 `payment.closed_order_paid`、`payment.evidence_conflict`、`payment.closed_order_refund_failed`。数据库提交后也通过 `LISTEN zhisui_closed_order_paid` 通知事件 ID。监控进程重启后可查询 outbox 中遗漏的告警。应用日志记录它首次发现的异常收款。
- 两个版本都定时比对模拟渠道的 `pay.mock_receipts` 和本地已关单订单。线上接入微信支付后，使用其交易账单补齐漏通知，按商户号、双方订单号、金额和币种核对。账单适配器验明商户与账单完整性后提交已确认的收款凭证，`BILL` 来源必须带账单日期与可追溯的文件引用。账单缺失、导入失败、无法匹配和金额冲突需要进入运营对账清单。微信回调、账单下载和实付退款适配器需要独立接入。 [微信支付回调和查单指引](https://pay.wechatpay.cn/doc/v3/merchant/4012075249) · [微信交易账单字段](https://pay.wechatpay.cn/doc/v3/merchant/4013071246) · [微信退款开发指引](https://pay.wechatpay.cn/doc/v3/merchant/4013071031)
- 运营用具备权限的数据库账号查看队列和执行处置。生产使用独立的数据库迁移所有者与运行账号。应用账号授予凭证入库（包括 `pay.record_payment_evidence` 和 `pay.payment_evidence_outcome`）和模拟对账权限，并按应用查询授予异常表的读取权限。只给运营角色授予处置函数的执行权限。两个商城前端共享「付款结果核对中」和退款进度，买家只看自己的订单。

```sql
SELECT id, order_id, channel, amount_minor, currency, paid_at, first_seen_at, review_status
FROM pay.closed_payment_review_queue
ORDER BY first_seen_at, id LIMIT 100;

-- 每笔先核对渠道流水，再为它选择一种处置。
SELECT pay.resolve_closed_payment(:'case_id'::uuid, 'REFUND', '已核对原交易和退款记录，按原路退款');
-- 符合补发条件时可用 FULFILL，并填写核对结论。
```


## 订单异常反馈

买家在订单详情选择付款状态、退款进度、权益或其他问题，填写 1–500 字说明并提交。历史反馈显示待处理、已处理和处理结果。同一订单同类问题已有待处理记录时，重复提交沿用这条记录。订单和反馈只对订单所属买家开放读取。

运营通过内部数据库账号在 `pay.order_feedback` 查看待处理反馈。使用具备相应权限的账号执行 `pay.resolve_order_feedback(反馈单 UUID, 给买家的处理说明)` 后，买家刷新处理记录即可看到回复。关闭操作记录数据库账号和处理时间。反馈的处理过程独立于订单金额、支付状态和退款状态。

在 `psql` 中列出待处理反馈，然后用指定的反馈单 ID 和用户可见说明关闭反馈。

```sql
SELECT id, order_id, category, message FROM pay.order_feedback
WHERE status = 'OPEN' ORDER BY created_at, id LIMIT 100;

SELECT pay.resolve_order_feedback(:'ticket_id'::uuid, :'resolution');
```

## 接入新渠道

Java 的 `PaymentChannel` 和 Go 的 `paymentChannel` 把渠道差异限制在预支付与查单关单两项操作。新增适配器后，在 Go 启动入口注册渠道，或让 Spring 注入有唯一渠道 ID 的适配器。新订单用 `PAY_DEFAULT_CHANNEL` 选择渠道，已有订单继续按记录的渠道处理。切换默认值时，需保留仍有未结订单的渠道适配器。

渠道创建预支付时以商户订单号作为幂等键，并使用订单快照中的有效期。到期时只有渠道明确确认该商户订单已不可付款，订单才能关闭。渠道应保证这一结果在并发或重试预支付时仍有效。确认已收款时可直接恢复表单尚未保存的订单。渠道调用应设置超时，补查任务带有短租约，使调用失败后仍能继续处理其他订单。渠道回调端点负责验签和转成标准收款结果，订单流程负责幂等确认。新渠道的收银台表现可由页面按渠道增加对应渲染方式。

## 本地运行和域名配置

1. 创建独立 PostgreSQL 16+ 数据库和应用账号，按 `001_store.sql` 至 `008_payment_conflict_reasons.sql` 的顺序逐个用 `psql -v ON_ERROR_STOP=1 -f <迁移文件>` 执行 `payments/db` 下的八个编号迁移。从已有版本升级时，先停止支付进程，只执行尚未应用的迁移，再启动新版。取消支付迁移为旧关单补记到期原因。应用数据库账号需要访问 `pay` schema、函数和表。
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

## 商城前端版本

| 版本 | 本地入口 | 页面路径 |
| --- | --- | --- |
| 经典版 | [打开经典版](http://127.0.0.1:8090/) | `/` |
| Agent Hub 风格版 | [打开新版](http://127.0.0.1:8090/v2/shop.html) | `/v2/shop.html` |

Java 和 Go 都提供这两个页面。新版使用独立的 HTML、样式和导航脚本，两版共用 `web/app.js` 和 `/api/pay/v1`，因此同一个账号可在两个页面查看同一批订单和权益。

新版的电脑端收银台在购买商品或打开订单时居中弹出。手机端在页面内显示收银台。

两版收银台都按订单的 `expiresAt` 显示付款倒计时。刷新页面或重新打开同一订单时继续使用原截止时间。归零后收起付款操作，页面继续查询商城订单，显示后台确认的支付或关单结果。

## 对话重置卡

每张重置卡售价 ¥1，支付确认后发放 100 次对话服务，剩余次数不会过期。普通用户每天 60 次，VIP 每天总共 120 次，已用的免费次数计入 VIP 的 120 次。当日额度用完后自动从重置卡扣次。未使用的整张卡可以按原订单申请全额退款，退款处理中暂停使用该卡。

部署时为 Agent Hub 配置指向商城 PostgreSQL 的 `PAY_QUOTA_DSN`，使用专用数据库角色。迁移默认关闭该商品。验证 Agent Hub 可读取和扣除测试次数后，再启用商品。

```sql
GRANT USAGE ON SCHEMA pay TO agent_hub_quota;
GRANT EXECUTE ON FUNCTION pay.chat_entitlements(text), pay.consume_chat_credit(text) TO agent_hub_quota;
UPDATE pay.products SET active = true WHERE id = 'chat-reset-100';
```

本地演示可使用模拟支付库。上线实付前需配置真实渠道和独立的生产数据库，确保模拟付款的数据不发放生产对话额度。前端可用 `NEXT_PUBLIC_PAY_STORE_URL` 覆盖商城地址。

## API

以下路径均相对 `/api/pay/v1`。返回的时间戳为 Unix 秒，订单列表和购买记录分别返回最近 50 笔。

| 请求 | 功能 |
| --- | --- |
| `GET /config` | 返回主站登录地址 origin |
| `GET /products` | 查看商品 |
| `POST /orders` | 使用 `{"productId":"vip-30d"}` 下单或续用未支付订单 |
| `GET /orders`、`GET /orders/{id}` | 查看自己的订单 |
| `POST /orders/{id}/cancel` | 申请取消自己订单的支付。请求无正文，返回当前订单及 `cancelRequestedAt`、`closeReason`、`canCancelPayment` |
| `POST /orders/{id}/simulate` | 模拟自己订单的支付，支持 `?notify=false` 复现漏通知 |
| `GET /entitlements` | 查看模拟 VIP 到期时间和购买记录 |
| `POST /channels/mock/notify` | 模拟渠道通知，JSON 包含 `orderId`、`amountMinor`、`currency` |
| `POST /orders/{id}/refunds` | 申请该订单全额退款。请求无正文，返回新建或已有退款单 |
| `GET /refunds/{id}` | 查看自己的退款单，返回 `id`、`orderId`、`amountMinor`、`currency`、`status`、`requestedAt`、`completedAt` |
| `POST /channels/mock/refund-notify` | 模拟退款通知，JSON 包含 `refundId`、`amountMinor`、`currency` |
| `GET /orders/{id}/feedback` | 查看自己的订单最近 20 条异常反馈 |
| `POST /orders/{id}/feedback` | 提交异常反馈，JSON 包含 `category` (`PAYMENT_STATUS`、`REFUND_STATUS`、`ENTITLEMENT`、`OTHER`) 和 `message` |

模拟回调的 `X-Pay-Signature` 为 `HMAC-SHA256(原始请求体, PAY_CALLBACK_SECRET)` 的小写十六进制签名。成功处理和已确认的重复回调都返回 `204`。符合异常处理条件的收款在凭证与告警入库后也返回 `204`。订单响应中的 `paymentReview` 表示已发现待核对的收款。

模拟付款接口的 `409` 可带原因字段 `code`。两版页面据此显示取消进度、付款期限、收银台状态和收款凭证差异。请求超时或响应丢失时，页面提示先查看原订单状态。

## 验收

用测试库和测试密钥启动任一版本。服务设置 `PAY_ORDER_TTL_SECONDS=5` 和 `PAY_CHECK_SECONDS=1`，在仓库根目录运行 `python payments/contract_test.py -v`。契约测试默认连接 `http://127.0.0.1:8090`，通过 `PAY_TEST_URL` 可覆盖。测试进程的 `PAY_IDENTITY_SECRET` 和 `PAY_CALLBACK_SECRET` 必须与测试服务一致。测试默认值可在 [契约测试](contract_test.py) 中查看。

在测试库执行 `psql -v ON_ERROR_STOP=1 -f payments/db/test_channel_boundary.sql`，可验证非模拟渠道的收款确认、跨渠道拒绝、重复确认和需要渠道确认的超时关单。测试事务末尾回滚。

在测试库执行 `psql -v ON_ERROR_STOP=1 -f payments/db/test_closed_payments.sql`，可验证异常收款凭证的去重、账单发现、补发与退款互斥、截止时间和退款失败告警。测试事务末尾回滚。

真实支付渠道和部分退款属于后续交付。当前数据库记录与商品价格用于模拟环境。
