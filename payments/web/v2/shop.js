"use strict";

const links = [...document.querySelectorAll(".navigation [data-view]")];
const views = {
  products: document.getElementById("products-view"),
  orders: document.getElementById("orders-view"),
};
const workspace = document.querySelector(".workspace");
const checkout = document.getElementById("checkout");
const checkoutDialog = document.getElementById("checkout-dialog");
const checkoutHeader = checkout.querySelector(".checkout-header");
const checkoutTitle = document.getElementById("checkout-title");
const checkoutDetails = document.getElementById("checkout-details");
const checkoutMessage = document.getElementById("message");
const closeCheckout = document.getElementById("close-checkout");
const narrowLayout = window.matchMedia("(max-width: 910px)");
let checkoutTrigger;

function activeView() {
  return location.hash === "#orders-view" ? "orders" : "products";
}

function displayView(view, focusHeading = false) {
  for (const [name, panel] of Object.entries(views)) {
    panel.hidden = name !== view;
  }
  for (const link of links) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (focusHeading) views[view].querySelector("h2").focus();
}

displayView(activeView());
window.addEventListener("hashchange", () => {
  if (location.hash === "#checkout" || location.hash === "#main") return;
  displayView(activeView(), Boolean(location.hash));
});

function placeCheckout() {
  if (narrowLayout.matches) {
    if (checkoutDialog.open) checkoutDialog.close();
    workspace.append(checkout);
    closeCheckout.hidden = true;
  } else {
    checkoutDialog.append(checkout);
    closeCheckout.hidden = false;
  }
}

function presentCheckout(trigger) {
  if (checkoutDetails.hidden) return;
  if (narrowLayout.matches) {
    checkoutTitle.focus({ preventScroll: true });
    checkoutTitle.scrollIntoView({ block: "start" });
    return;
  }
  checkoutTrigger = trigger;
  checkoutHeader.after(checkoutMessage);
  checkoutDialog.showModal();
  checkoutTitle.focus({ preventScroll: true });
}

placeCheckout();
narrowLayout.addEventListener("change", placeCheckout);
closeCheckout.addEventListener("click", () => checkoutDialog.close());
document.getElementById("paid-orders-link").addEventListener("click", () => {
  if (!checkoutDialog.open) return;
  checkoutTrigger = null;
  checkoutDialog.close();
});
checkoutDialog.addEventListener("close", () => {
  workspace.before(checkoutMessage);
  const focusTarget = checkoutTrigger?.isConnected && !checkoutTrigger.disabled
    ? checkoutTrigger : views[activeView()].querySelector("h2");
  focusTarget.focus({ preventScroll: true });
  checkoutTrigger = null;
});

checkoutDetails.addEventListener("pay:checkout-open", (event) => presentCheckout(event.detail));
