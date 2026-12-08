"use strict";

const api = "/api/pay/v1";
const ui = Object.fromEntries([
  "identity", "login", "membership", "message", "catalog", "checkout-empty", "checkout-details",
  "checkout-name", "checkout-amount", "checkout-state", "simulate", "orders-empty", "orders",
].map((id) => [id, document.getElementById(id)]));
const statuses = { CREATED: "已创建", PENDING: "待支付", PAID: "已支付", CLOSED: "已关闭" };
const dateTime = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
let hubOrigin;
let credential;
let sessionRequest;
let selected;
let pollTimer;
let paying = false;

function setMessage(text = "") {
  ui.message.textContent = text;
  ui.message.hidden = !text;
}

function formatPrice(item) {
  return new Intl.NumberFormat("zh-CN", { style: "currency", currency: item.currency }).format(item.amountMinor / 100);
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
        clearTimeout(pollTimer);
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

async function call(path, { method = "GET", data, authenticated = true } = {}) {
  const headers = {};
  if (authenticated) headers.Authorization = `Bearer ${await getToken()}`;
  if (data) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { method, headers, body: data ? JSON.stringify(data) : undefined });
  if (response.status === 409) throw new Error("订单已失效，请重新下单。");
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
    card.append(node("h3", product.name), node("p", product.vipDays ? `会员有效期 ${product.vipDays} 天` : "数字商品"));
    const footer = node("div", "", "product-footer");
    const button = node("button", "购买");
    button.setAttribute("aria-label", `购买${product.name}`);
    button.addEventListener("click", async () => {
      setMessage();
      button.disabled = true;
      try {
        showOrder(await call(`${api}/orders`, { method: "POST", data: { productId: product.id } }));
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

function showOrder(order) {
  clearTimeout(pollTimer);
  selected = order;
  ui["checkout-empty"].hidden = true;
  ui["checkout-details"].hidden = false;
  ui["checkout-name"].textContent = order.productName;
  ui["checkout-amount"].textContent = formatPrice(order);
  ui["checkout-state"].textContent = order.paymentForm
    ? `${statuses[order.status]} · ${dateTime.format(order.expiresAt * 1000)} 截止`
    : statuses[order.status];
  ui.simulate.hidden = order.status !== "PENDING" || !order.paymentForm;
  if (order.status !== "PENDING" && order.status !== "CREATED") return;
  pollOrder(order);
}

function pollOrder(order) {
  pollTimer = window.setTimeout(async () => {
    try {
      const next = await call(`${api}/orders/${order.id}`);
      if (selected !== order) return;
      showOrder(next);
      if (!next.paymentForm) await refreshAccount();
    } catch (error) {
      if (selected === order) {
        ui["checkout-state"].textContent = `${statuses[order.status]} · 正在重试更新`;
        pollOrder(order);
      }
    }
  }, 2000);
}

async function refreshAccount() {
  const [orders, rights] = await Promise.all([call(`${api}/orders`), call(`${api}/entitlements`)]);
  ui.membership.textContent = rights.vipUntil > Date.now() / 1000
    ? `模拟 VIP 有效期至 ${dateTime.format(rights.vipUntil * 1000)}` : "暂无有效的模拟 VIP";
  ui["orders-empty"].textContent = "暂无订单。";
  ui["orders-empty"].hidden = orders.length > 0;
  ui.orders.replaceChildren(...orders.map((order) => {
    const line = node("li");
    const description = node("div", order.productName);
    description.append(node("small", `${formatPrice(order)} · ${dateTime.format(order.createdAt * 1000)}`));
    const open = node("button", "查看");
    open.setAttribute("aria-label", `查看${order.productName}订单 ${order.id.slice(0, 8)}`);
    open.addEventListener("click", () => { setMessage(); showOrder(order); });
    line.append(description, node("span", statuses[order.status], "status"), open);
    return line;
  }));
}

ui.simulate.addEventListener("click", async () => {
  if (!selected?.paymentForm || paying) return;
  const { id, paymentForm } = selected;
  const action = `${api}/orders/${id}/simulate`;
  if (paymentForm.method !== "POST" || paymentForm.action !== action) {
    setMessage("支付表单不可用，请重新打开订单。");
    return;
  }
  paying = ui.simulate.disabled = true;
  setMessage();
  try {
    const updated = await call(action, { method: "POST" });
    if (selected?.id === id) showOrder(updated);
    await refreshAccount();
  } catch (error) {
    setMessage(error.message);
  } finally {
    paying = ui.simulate.disabled = false;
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
  if (hubOrigin && !credential) refreshAccount().then(() => setMessage()).catch(() => {});
});
initialize();
