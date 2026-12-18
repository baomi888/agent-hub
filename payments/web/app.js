"use strict";

const api = "/api/pay/v1";
const ui = Object.fromEntries([
  "identity", "login", "membership", "message", "catalog", "checkout-empty", "checkout-details",
  "checkout-name", "checkout-amount", "checkout-state", "simulate", "cancel-payment", "request-refund", "orders-empty", "orders",
  "order-feedback", "feedback-form", "feedback-category", "feedback-message", "submit-feedback",
  "refresh-feedback", "feedback-status", "feedback-list",
  "return-to-hub", "paid-orders-link", "checkout-countdown", "payment-countdown",
].map((id) => [id, document.getElementById(id)]));
const statuses = { CREATED: "已创建", PENDING: "待支付", PAID: "已支付", CLOSED: "已关闭" };
const refundStatuses = { REQUESTED: "退款申请已提交", PROCESSING: "退款处理中", SUCCEEDED: "已退款", FAILED: "退款失败" };
const dateTime = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const orderActionTimeoutMs = 10000;
const paymentUnconfirmed = "付款结果暂未确认。请先查看原订单状态，再决定是否继续付款。";
const paymentConflicts = new Map([
  ["CANCELLATION_PENDING", "这笔订单正在取消，暂时无法付款。请查看原订单的处理进度。"],
  ["ORDER_CANCELLED", "这笔订单已取消。如需购买，请重新下单。"],
  ["ORDER_EXPIRED", "付款期限已结束，订单已关闭。如需购买，请重新下单。"],
  ["PAYMENT_WINDOW_ENDED", "付款期限已结束，订单结果正在确认。请查看原订单状态。"],
  ["PAYMENT_NOT_READY", "收银台暂未准备好，请重新打开这笔订单。"],
  ["ORDER_ALREADY_PAID", "这笔订单已支付，请查看原订单。"],
  ["PAYMENT_AMOUNT_MISMATCH", "收款金额与订单金额不一致。请在原订单提交付款反馈。"],
  ["PAYMENT_CURRENCY_MISMATCH", "收款币种与订单币种不一致。请在原订单提交付款反馈。"],
  ["PAYMENT_TIME_OUTSIDE_WINDOW", "渠道记录的收款时间已超出付款期限。请在原订单提交付款反馈。"],
  ["PAYMENT_EVIDENCE_CONFLICT", "收款凭证未能通过订单核对。请在原订单提交付款反馈。"],
]);
let hubOrigin;
let credential;
let sessionRequest;
let selected;
let pollTimer;
let countdownTimer;
let orderPollFailed = false;
let serverClock;
let accountTimer;
let paying = false;
const cancellationStates = new Map();
const cancellationAttempts = new Map();

function setMessage(text = "") {
  ui.message.textContent = text;
  ui.message.hidden = !text;
}

function formatPrice(item) {
  return new Intl.NumberFormat("zh-CN", { style: "currency", currency: item.currency }).format(item.amountMinor / 100);
}

function orderStatus(order) {
  if (cancellationPending(order)) return "取消处理中";
  if (order.paymentReview) return "付款结果核对中";
  if (order.refund) return refundStatuses[order.refund.status] || statuses[order.status];
  if (order.status === "CLOSED" && order.closeReason === "USER_CANCELLED") return "已取消";
  return statuses[order.status];
}

function cancellationPending(order) {
  return order.cancelRequestedAt != null && ["CREATED", "PENDING"].includes(order.status);
}

function currentCancellationState(order) {
  const known = cancellationStates.get(order.id);
  if (known && ["CREATED", "PENDING"].includes(order.status)
    && (!cancellationPending(order) || !cancellationPending(known))) return known;
  if (known || order.cancelRequestedAt != null) cancellationStates.set(order.id, order);
  return order;
}

async function getToken() {
  if (credential?.expiresAt > Date.now() / 1000 + 10) return credential.token;
  if (!sessionRequest) {
    sessionRequest = (async () => {
      const result = await fetch(`${hubOrigin}/api/auth/pay-session`, { method: "POST", credentials: "include" });
      if (result.status === 401 || result.status === 403) {
        credential = null;
        ui.identity.textContent = "未登录";
        ui.login.hidden = false;
        ui.membership.textContent = "";
        ui.orders.replaceChildren();
        ui["orders-empty"].textContent = "登录后查看订单与付款状态。";
        ui["orders-empty"].hidden = false;
        selected = null;
        cancellationStates.clear();
        cancellationAttempts.clear();
        clearTimeout(pollTimer);
        clearTimeout(countdownTimer);
        clearTimeout(accountTimer);
        ui["checkout-details"].hidden = true;
        ui["checkout-empty"].hidden = false;
        throw new Error("请先登录知穗，再返回商城。");
      }
      if (!result.ok) throw new Error("登录服务暂不可用，请稍后重试。");
      credential = await result.json();
      ui.identity.textContent = "已登录";
      ui.login.hidden = true;
      return credential.token;
    })().finally(() => { sessionRequest = null; });
  }
  return sessionRequest;
}

async function call(path, { method = "GET", data, authenticated = true, timeoutMs } = {}) {
  const headers = {};
  if (authenticated) headers.Authorization = `Bearer ${await getToken()}`;
  if (data) headers["Content-Type"] = "application/json";
  const signal = timeoutMs === undefined ? undefined : AbortSignal.timeout(timeoutMs);
  const response = await fetch(path, { method, headers, signal, body: data ? JSON.stringify(data) : undefined });
  const serverDate = Date.parse(response.headers.get("Date"));
  if (Number.isFinite(serverDate)) {
    const sample = performance.now();
    const estimate = serverClock ? serverClock.time + sample - serverClock.sample : serverDate;
    serverClock = { time: Math.max(serverDate, estimate), sample };
  }
  if (path.endsWith("/simulate")) {
    if (response.status === 409) {
      const conflict = await response.json().catch(() => null);
      throw new Error(paymentConflicts.get(conflict?.code) ?? paymentUnconfirmed);
    }
    if (response.status === 408 || response.status >= 500) throw new Error(paymentUnconfirmed);
  }
  if (response.status === 409) throw new Error(path.endsWith("/refunds")
    ? "该订单当前不可退款，请刷新后查看订单状态。" : "订单已失效，请重新下单。");
  if (response.status === 404) throw new Error("商品或订单不可用，请刷新后重试。");
  if (!response.ok) throw new Error("商城服务暂不可用，请稍后重试。");
  return response.json();
}

function node(tag, text, css) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (css) element.className = css;
  return element;
}

function showProducts(products) {
  for (const product of products) {
    const card = node("article", "", product.vipDays ? "product vip" : "product");
    const description = product.chatUses > 0 ? `${product.chatUses} 次对话 · 长期有效`
      : product.vipDays ? `每日 120 次对话 · ${product.vipDays} 天有效` : "数字商品";
    card.append(node("h3", product.name), node("p", description));
    if (product.chatUses > 0 || product.vipDays) {
      const support = node("a", "我的订单与售后", "product-support");
      support.href = document.getElementById("orders-view") ? "#orders-view" : "#history-title";
      card.append(support);
    }
    const footer = node("div", "", "product-footer");
    const button = node("button", "购买");
    button.setAttribute("aria-label", `购买${product.name}`);
    button.addEventListener("click", async () => {
      setMessage();
      button.disabled = true;
      try {
        openOrder(await call(`${api}/orders`, { method: "POST", data: { productId: product.id } }), button);
        await refreshAccount();
      } catch (error) {
        setMessage(error.message);
      } finally {
        button.disabled = false;
      }
    });
    footer.append(node("strong", formatPrice(product), "amount"), button);
    card.append(footer);
    ui.catalog.append(card);
  }
  if (products.length === 0) ui.catalog.append(node("p", "暂无在售商品。"));
}

function openOrder(order, trigger) {
  showOrder(order);
  ui["checkout-details"].dispatchEvent(new CustomEvent("pay:checkout-open", { detail: trigger }));
}

function paymentTimeLeft(order) {
  const now = serverClock ? serverClock.time + performance.now() - serverClock.sample : Date.now();
  return Math.max(0, order.expiresAt * 1000 - now);
}

function formatCountdown(seconds) {
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);
  const parts = hours > 0 ? [hours, minutes % 60, seconds % 60] : [minutes, seconds % 60];
  return parts.map((part) => String(part).padStart(2, "0")).join(":");
}

function renderCheckoutPayment(order) {
  clearTimeout(countdownTimer);
  const waitingForCancellation = cancellationAttempts.has(order.id) && order.canCancelPayment;
  const hasForm = !waitingForCancellation && order.status === "PENDING" && Boolean(order.paymentForm);
  const remaining = hasForm ? paymentTimeLeft(order) : 0;
  const timedOut = hasForm && remaining === 0;
  const seconds = Math.ceil(remaining / 1000);
  ui["checkout-countdown"].hidden = !hasForm;
  ui["checkout-countdown"].classList.toggle("is-urgent", hasForm && seconds <= 60);
  if (hasForm) ui["payment-countdown"].textContent = formatCountdown(seconds);
  ui.simulate.hidden = !hasForm || timedOut;
  ui["cancel-payment"].hidden = !order.canCancelPayment || waitingForCancellation || timedOut;
  syncPaymentButtons();

  let status = waitingForCancellation ? "取消处理中" : orderStatus(order);
  if (timedOut) status = "付款时间已到，正在确认结果";
  else if (hasForm) status += ` · ${dateTime.format(order.expiresAt * 1000)} 截止`;
  if (orderPollFailed) status += " · 正在重试更新";
  if (ui["checkout-state"].textContent !== status) ui["checkout-state"].textContent = status;

  if (remaining > 0) {
    countdownTimer = window.setTimeout(() => renderCheckoutPayment(order), remaining % 1000 || 1000);
  }
}

function showOrder(order) {
  order = currentCancellationState(order);
  clearTimeout(pollTimer);
  orderPollFailed = false;
  if (selected?.id === order.id && (order.status === "PAID" || order.status === "CLOSED" || order.paymentReview)
      && ui.message.textContent === paymentUnconfirmed) {
    setMessage();
  }
  if (selected?.id !== order.id) {
    ui["order-feedback"].open = false;
    ui["feedback-form"].reset();
    ui["feedback-list"].replaceChildren();
    ui["feedback-status"].textContent = "";
  }
  selected = order;
  ui["checkout-empty"].hidden = true;
  ui["checkout-details"].hidden = false;
  ui["checkout-name"].textContent = order.productName;
  ui["checkout-amount"].textContent = formatPrice(order);
  renderCheckoutPayment(order);
  ui["paid-orders-link"].hidden = order.status !== "PAID";
  ui["request-refund"].hidden = !order.canRequestRefund;
  if (cancellationAttempts.get(order.id) !== "submitting"
      && (order.paymentReview || ["PENDING", "CREATED"].includes(order.status)
        || ["REQUESTED", "PROCESSING"].includes(order.refund?.status))) {
    pollOrder(order);
  }
}

function pollOrder(order) {
  pollTimer = window.setTimeout(async () => {
    const checkingCancellation = cancellationAttempts.get(order.id) === "checking";
    try {
      const next = await call(`${api}/orders/${order.id}`, {
        timeoutMs: checkingCancellation ? orderActionTimeoutMs : undefined,
      });
      if (selected !== order) return;
      if (checkingCancellation) showCancellationResult(next);
      else showOrder(next);
      if (checkingCancellation || next.status !== order.status || next.cancelRequestedAt !== order.cancelRequestedAt
        || next.paymentReview !== order.paymentReview || next.refund?.status !== order.refund?.status) await refreshAccount();
    } catch (error) {
      if (selected === order) {
        orderPollFailed = true;
        renderCheckoutPayment(order);
        pollOrder(order);
      }
    }
  }, 2000);
}

async function refreshAccount() {
  clearTimeout(accountTimer);
  let orders;
  let rights;
  try {
    [orders, rights] = await Promise.all([call(`${api}/orders`), call(`${api}/entitlements`)]);
  } catch (error) {
    if (credential) scheduleAccountRefresh();
    throw error;
  }
  orders = orders.map(currentCancellationState);
  if (orders.some((order) => order.paymentReview || cancellationPending(order)
      || ["REQUESTED", "PROCESSING"].includes(order.refund?.status))) {
    scheduleAccountRefresh();
  }
  const membership = rights.vipUntil > Date.now() / 1000
    ? `模拟 VIP 有效期至 ${dateTime.format(rights.vipUntil * 1000)}` : "暂无有效的模拟 VIP";
  ui.membership.textContent = rights.chatCreditRemaining > 0
    ? `${membership} · 重置卡剩余 ${rights.chatCreditRemaining} 次` : membership;
  ui["orders-empty"].textContent = "暂无订单。";
  ui["orders-empty"].hidden = orders.length > 0;
  ui.orders.replaceChildren(...orders.map((order) => {
    const line = node("li");
    const description = node("div", order.productName);
    description.append(node("small", `${formatPrice(order)} · ${dateTime.format(order.createdAt * 1000)}`));
    const open = node("button", "查看");
    open.setAttribute("aria-label", `查看${order.productName}订单 ${order.id.slice(0, 8)}`);
    open.addEventListener("click", () => { setMessage(); openOrder(order, open); });
    line.append(description, node("span", orderStatus(order), "status"), open);
    return line;
  }));
}

function scheduleAccountRefresh() {
  clearTimeout(accountTimer);
  accountTimer = window.setTimeout(() => refreshAccount().catch(() => {}), 2000);
}

async function loadFeedback(orderId) {
  try {
    const items = await call(`${api}/orders/${orderId}/feedback`);
    if (selected?.id !== orderId) return;
    const labels = Object.fromEntries([...ui["feedback-category"].options].map((option) => [option.value, option.textContent]));
    ui["feedback-list"].replaceChildren(...items.map((item) => {
      const line = node("li");
      line.append(node("strong", `${labels[item.category]} · ${item.status === "RESOLVED" ? "已处理" : "待处理"}`));
      line.append(node("p", item.message));
      if (item.resolution) line.append(node("p", `处理结果 · ${item.resolution}`));
      return line;
    }));
    if (items.length === 0) ui["feedback-list"].append(node("li", "暂无反馈。"));
  } catch (error) {
    if (selected?.id === orderId) ui["feedback-status"].textContent = error.message;
  }
}

ui["order-feedback"].addEventListener("toggle", () => {
  if (selected && ui["order-feedback"].open) loadFeedback(selected.id);
});

ui["refresh-feedback"].addEventListener("click", () => {
  if (selected) {
    ui["feedback-status"].textContent = "";
    loadFeedback(selected.id);
  }
});

ui["feedback-form"].addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selected) return;
  const { id } = selected;
  const message = ui["feedback-message"].value.trim();
  const category = ui["feedback-category"].value;
  if (!message) {
    ui["feedback-status"].textContent = "请填写问题说明。";
    return;
  }
  ui["submit-feedback"].disabled = true;
  ui["feedback-status"].textContent = "";
  try {
    const ticket = await call(`${api}/orders/${id}/feedback`, { method: "POST", data: { category, message } });
    if (selected?.id === id) {
      ui["feedback-form"].reset();
      ui["feedback-status"].textContent = ticket.message === message ? "反馈已受理。" : "同类反馈已存在，请查看处理记录。";
      await loadFeedback(id);
    }
  } catch (error) {
    if (selected?.id === id) ui["feedback-status"].textContent = error.message;
  } finally {
    ui["submit-feedback"].disabled = false;
  }
});

ui.simulate.addEventListener("click", async () => {
  if (!selected?.paymentForm || paying || cancellationAttempts.has(selected.id)) return;
  if (paymentTimeLeft(selected) === 0) {
    renderCheckoutPayment(selected);
    return;
  }
  const { id, paymentForm } = selected;
  const action = `${api}/orders/${id}/simulate`;
  if (paymentForm.method !== "POST" || paymentForm.action !== action) {
    setMessage(paymentConflicts.get("PAYMENT_NOT_READY"));
    return;
  }
  paying = true;
  syncPaymentButtons();
  setMessage();
  try {
    const updated = await call(action, { method: "POST", timeoutMs: orderActionTimeoutMs });
    if (selected?.id === id) showOrder(updated);
    await refreshAccount().catch(() => {});
  } catch (error) {
    if (selected?.id === id && selected.status !== "PAID") {
      const uncertain = error instanceof TypeError || error instanceof SyntaxError
        || error.name === "TimeoutError" || error.name === "AbortError";
      setMessage(uncertain ? paymentUnconfirmed : error.message);
    }
  } finally {
    paying = false;
    syncPaymentButtons();
  }
});

function syncPaymentButtons() {
  const busy = paying || cancellationAttempts.has(selected?.id);
  ui.simulate.disabled = busy;
  ui["cancel-payment"].disabled = busy;
}

function showCancellationResult(updated) {
  const { id } = updated;
  cancellationAttempts.delete(id);
  if (updated.cancelRequestedAt != null || updated.status === "PAID" || updated.status === "CLOSED") {
    if (!cancellationStates.has(id)) cancellationStates.set(id, updated);
    updated = currentCancellationState(updated);
  }
  if (selected?.id !== id) return;
  showOrder(updated);
  if (selected.status === "PAID") setMessage("这笔订单已支付，可在订单详情查看退款选项。");
  else if (selected.canCancelPayment) setMessage("商城暂未确认取消请求，可以再次尝试取消。");
  else setMessage();
}

ui["cancel-payment"].addEventListener("click", async () => {
  if (!selected?.canCancelPayment || paying || cancellationAttempts.has(selected.id)) return;
  const { id } = selected;
  const orderPath = `${api}/orders/${id}`;
  cancellationAttempts.set(id, "submitting");
  setMessage();
  showOrder({ ...selected });

  let updated;
  try {
    updated = await call(`${orderPath}/cancel`, { method: "POST", timeoutMs: orderActionTimeoutMs });
  } catch {
    if (!cancellationAttempts.has(id)) return;
    try {
      updated = await call(orderPath, { timeoutMs: orderActionTimeoutMs });
    } catch {
      if (!cancellationAttempts.has(id)) return;
      cancellationAttempts.set(id, "checking");
      if (selected?.id === id) {
        orderPollFailed = true;
        renderCheckoutPayment(selected);
        pollOrder(selected);
      }
      return;
    }
  }
  if (!cancellationAttempts.has(id)) return;
  showCancellationResult(updated);
  await refreshAccount().catch(() => {});
});

ui["request-refund"].addEventListener("click", async () => {
  if (!selected?.canRequestRefund) return;
  const { id } = selected;
  const orderPath = `${api}/orders/${id}`;
  ui["request-refund"].disabled = true;
  setMessage();
  try {
    const refund = await call(`${orderPath}/refunds`, { method: "POST" });
    if (selected?.id === id) showOrder({ ...selected, canRequestRefund: false, refund });
    await refreshAccount();
  } catch (error) {
    setMessage(error.message);
  } finally {
    ui["request-refund"].disabled = false;
  }
});

async function initialize() {
  try {
    const [config, products] = await Promise.all([
      call(`${api}/config`, { authenticated: false }),
      call(`${api}/products`, { authenticated: false }),
    ]);
    hubOrigin = config.hubOrigin;
    ui.login.href = `${hubOrigin}/login`;
    if (hubOrigin !== location.origin) ui["return-to-hub"].href = `${hubOrigin}/`;
    showProducts(products);
    await refreshAccount();
  } catch (error) {
    ui.identity.textContent = hubOrigin && !ui.login.hidden ? "未登录" : "登录暂不可用";
    if (ui.login.hidden) setMessage(error.message);
  } finally {
    ui.catalog.setAttribute("aria-busy", "false");
  }
}

window.addEventListener("focus", () => {
  if (selected) renderCheckoutPayment(selected);
  if (hubOrigin && !credential) refreshAccount().then(() => setMessage()).catch(() => {});
});
initialize();
