/** InvenTrack browser application. Page rendering and actions are kept in named functions. */
import { apiRequest, getAuthToken, saveAuthSession, clearAuthSession, getAuthUser } from "./api.js";


const state = {
  products: [],
  invoices: [],
  lossCases: [],
  policies: { max_discount_percent: 10, gst_percent: 5 },
  cart: new Map(),
  activeLossFilter: "All",
  revenueChart: null,
};

const currency = (value) => `₹${Number(value || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const byId = (id) => document.getElementById(id);


function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[character]));
}

function showToast(message) {
  const toast = byId("toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => toast.classList.remove("show"), 2600);
}
function emptyMessage(title, description) {
  return `<div class="empty-state"><span>◌</span><h3>${escapeHtml(title)}</h3><p>${escapeHtml(description)}</p></div>`;
}


async function loadAppData() {
  const [products, invoices, cases, policies] = await Promise.all([
    apiRequest("/api/products"), apiRequest("/api/invoices"), apiRequest("/api/loss-cases"), apiRequest("/api/policies"),
  ]);
  state.products = products;
  state.invoices = invoices;
  state.lossCases = cases;
  state.policies = policies;
  renderAll();
}

function renderAll() {
  renderOverview();
  renderInventory();
  renderBillingProducts();
  renderInvoiceHistory();
  renderLossCases();
  renderPolicyForm();
  renderAuditLog();
  renderCart();
}

function navigateTo(pageName) {
  document.querySelectorAll(".page-section").forEach((section) => section.classList.remove("active"));
  const target = byId(`page-${pageName}`);
  if (!target) return;
  target.classList.add("active");
  document.querySelectorAll(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.page === pageName));
  const activeButton = document.querySelector(`.nav-item[data-page="${pageName}"]`);
  byId("page-name").textContent = activeButton ? activeButton.textContent.trim().replace(/\s+/g, " ") : pageName;
  byId("sidebar").classList.remove("open");
  if (pageName === "audit") renderAuditLog();
}
function bindNavigation() {
  document.body.addEventListener("click", (event) => {
    const pageButton = event.target.closest("[data-page]");
    if (pageButton) navigateTo(pageButton.dataset.page);
  });
  byId("mobile-menu").addEventListener("click", () => byId("sidebar").classList.toggle("open"));
}


async function renderOverview() {
  const data = await apiRequest("/api/summary");
  byId("metric-revenue").textContent = currency(data.revenue);
  byId("metric-invoices").textContent = data.invoice_count;
  byId("metric-impact").textContent = currency(data.potential_impact);
  byId("metric-low-stock").textContent = data.low_stock_count;
  byId("low-stock-nav").textContent = data.low_stock_count;
  byId("open-case-nav").textContent = data.open_cases;

  const attentionItems = [];
  if (data.open_cases) attentionItems.push({ icon: "◈", style: "", title: `${data.open_cases} loss case${data.open_cases > 1 ? "s" : ""} open for review`, subtitle: "Review case evidence and update its status." });
  if (data.low_stock_count) attentionItems.push({ icon: "▦", style: "blue", title: `${data.low_stock_count} product${data.low_stock_count > 1 ? "s" : ""} at low-stock level`, subtitle: "Check stock and consider replenishment." });
  byId("attention-list").innerHTML = attentionItems.length ? attentionItems.map((item) => `
    <div class="attention-item"><span class="attention-icon ${item.style}">${item.icon}</span><div><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.subtitle)}</small></div></div>`).join("") : emptyMessage("All caught up", "No items need attention right now.");

  byId("recent-invoices").innerHTML = data.recent_invoices.length ? data.recent_invoices.map((invoice) => `
    <tr><td class="invoice-name">${escapeHtml(invoice.invoice_number)}</td><td>${escapeHtml(invoice.created_at)}</td><td>${currency(invoice.total)}</td></tr>`).join("") : `<tr><td colspan="3">No invoices yet. Try Billing & POS.</td></tr>`;
  byId("stock-health").innerHTML = data.low_stock_products.length ? data.low_stock_products.slice(0, 5).map((product) => {
    const percent = Math.max(4, Math.min(100, product.stock / Math.max(1, product.reorder_level) * 100));
    return `<div class="stock-health-item"><div class="stock-info"><strong>${escapeHtml(product.name)}</strong><small>${product.stock} units left · reorder at ${product.reorder_level}</small><div class="stock-bar"><span style="width:${percent}%"></span></div></div><span class="status-pill status-low">Low</span></div>`;
  }).join("") : `<p class="metric-foot">No low-stock items detected.</p>`;
  renderRevenueChart(data.recent_invoices);
}
function renderRevenueChart(invoices) {
  const canvas = byId("revenue-chart");
  if (!canvas || typeof Chart === "undefined") return;
  const labels = invoices.length ? invoices.slice().reverse().map((invoice) => invoice.invoice_number.slice(-6)) : ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const amounts = invoices.length ? invoices.slice().reverse().map((invoice) => invoice.total) : [0, 0, 0, 0, 0, 0, 0];
  if (state.revenueChart) state.revenueChart.destroy();
  state.revenueChart = new Chart(canvas, {
    type: "line",
    data: { labels, datasets: [{ label: "Invoice total", data: amounts, borderColor: "#5d79e9", backgroundColor: "rgba(93,121,233,.12)", fill: true, tension: .35, pointRadius: 3, pointBackgroundColor: "#5d79e9" }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (context) => currency(context.raw) } } }, scales: { x: { grid: { display: false }, ticks: { color: "#9aa6b5", font: { size: 10 } } }, y: { beginAtZero: true, grid: { color: "#f0f2f6" }, ticks: { color: "#9aa6b5", font: { size: 10 }, callback: (value) => `₹${value}` } } } },
  });
}

function renderInventory(searchText = byId("product-search")?.value || "") {
  const filtered = state.products.filter((product) => `${product.name} ${product.sku} ${product.category}`.toLowerCase().includes(searchText.toLowerCase()));
  byId("products-table").innerHTML = filtered.length ? filtered.map((product) => {
    const low = product.stock <= product.reorder_level;
    return `<tr><td><strong class="invoice-name">${escapeHtml(product.name)}</strong></td><td>${escapeHtml(product.sku)}</td><td>${escapeHtml(product.category)}</td><td>${currency(product.cost_price)}</td><td>${currency(product.selling_price)}</td><td class="stock-cell">${product.stock}</td><td><span class="status-pill ${low ? "status-low" : "status-good"}">${low ? "Low stock" : "In stock"}</span></td><td><div class="row-actions"><button class="small-action" data-edit-product="${product.id}">Edit</button><button class="small-action delete" data-delete-product="${product.id}">Delete</button></div></td></tr>`;
  }).join("") : `<tr><td colspan="8">No products match your search.</td></tr>`;
}
function renderBillingProducts(searchText = byId("billing-search")?.value || "") {
  const filtered = state.products.filter((product) => product.stock > 0 && `${product.name} ${product.sku}`.toLowerCase().includes(searchText.toLowerCase()));
  byId("billing-product-list").innerHTML = filtered.map((product) => `
    <button class="pick-product" data-add-cart="${product.id}"><span><strong>${escapeHtml(product.name)}</strong><small>${product.stock} in stock · ${escapeHtml(product.sku)}</small></span><span class="pick-price">${currency(product.selling_price)} ＋</span></button>`).join("") || emptyMessage("No available products", "Products with available stock will appear here.");
}
function renderInvoiceHistory() {
  byId("invoice-history").innerHTML = state.invoices.length ? state.invoices.map((invoice) => `
    <tr><td class="invoice-name">${escapeHtml(invoice.invoice_number)}</td><td>${invoice.items?.reduce((total, item) => total + item.quantity, 0) || 0}</td><td>${currency(invoice.subtotal)}</td><td>${currency(invoice.discount)}</td><td>${currency(invoice.gst)}</td><td><strong>${currency(invoice.total)}</strong></td><td>${escapeHtml(invoice.created_at)}</td></tr>`).join("") : `<tr><td colspan="7">Invoices will appear after you generate a bill.</td></tr>`;
}

function renderCart() {
  const cartItems = [...state.cart.values()];
  const subtotal = cartItems.reduce((sum, item) => sum + item.product.selling_price * item.quantity, 0);
  const discountPercent = Number(byId("discount-input")?.value || 0);
  const discount = subtotal * discountPercent / 100;
  const gst = (subtotal - discount) * Number(state.policies.gst_percent || 0) / 100;
  const total = subtotal - discount + gst;
  byId("cart-count").textContent = `${cartItems.reduce((sum, item) => sum + item.quantity, 0)} item${cartItems.length === 1 ? "" : "s"}`;
  byId("cart-subtotal").textContent = currency(subtotal);
  byId("cart-discount").textContent = currency(discount);
  byId("cart-gst").textContent = currency(gst);
  byId("cart-total").textContent = currency(total);
  byId("cart-items").innerHTML = cartItems.length ? cartItems.map((item) => `
    <div class="cart-line"><div class="cart-line-main"><strong>${escapeHtml(item.product.name)}</strong><small>${currency(item.product.selling_price)} each</small></div><div class="quantity-control"><button data-cart-qty="${item.product.id}" data-delta="-1">−</button><span>${item.quantity}</span><button data-cart-qty="${item.product.id}" data-delta="1">+</button></div></div>`).join("") : `<p class="metric-foot">Add products to start an invoice.</p>`;
}

function renderLossCases(filter = state.activeLossFilter) {
  const open = state.lossCases.filter((item) => !["Dismissed", "Resolved"].includes(item.status));
  const potentialImpact = open.reduce((sum, item) => sum + item.potential_impact, 0);
  const bySeverity = open.filter((item) => item.severity === "High" || item.severity === "Critical").length;
  byId("case-summary").textContent = `${open.length} cases to review`;
  byId("loss-metrics").innerHTML = `<div class="loss-metric"><span>Open review cases</span><strong>${open.length}</strong></div><div class="loss-metric"><span>Estimated potential impact</span><strong>${currency(potentialImpact)}</strong></div><div class="loss-metric"><span>High-priority cases</span><strong>${bySeverity}</strong></div>`;
  const visible = filter === "All" ? state.lossCases : state.lossCases.filter((item) => item.status === filter);
  byId("loss-case-list").innerHTML = visible.length ? visible.map((item) => `
    <article class="loss-case"><div><div class="case-title-row"><strong>${escapeHtml(item.title)}</strong><span class="case-badge ${item.severity.toLowerCase()}">${escapeHtml(item.severity)}</span></div><div class="case-detail">${escapeHtml(item.details)}</div><div class="case-meta"><span class="case-badge">${escapeHtml(item.category)}</span><span class="case-badge">Case #${item.id}</span><span class="case-badge">${escapeHtml(item.created_at)}</span></div></div><div class="case-impact"><strong>${currency(item.potential_impact)}</strong><small>Potential impact · estimate</small><select aria-label="Update case status" data-case-status="${item.id}"><option ${item.status === "New" ? "selected" : ""}>New</option><option ${item.status === "Under Investigation" ? "selected" : ""}>Under Investigation</option><option ${item.status === "Approved" ? "selected" : ""}>Approved</option><option ${item.status === "Dismissed" ? "selected" : ""}>Dismissed</option><option ${item.status === "Resolved" ? "selected" : ""}>Resolved</option></select></div></article>`).join("") : emptyMessage("No cases here", "There are no cases for this filter.");
}
function renderPolicyForm() {
  byId("max-discount").value = state.policies.max_discount_percent;
  byId("gst-rate").value = state.policies.gst_percent;
}
async function renderAuditLog() {
  const logs = await apiRequest("/api/audit");
  byId("audit-table").innerHTML = logs.length ? logs.map((entry) => `<tr><td><strong>${escapeHtml(entry.action)}</strong></td><td>${escapeHtml(entry.details)}</td><td>${escapeHtml(entry.created_at)}</td></tr>`).join("") : `<tr><td colspan="3">No audit actions recorded yet.</td></tr>`;
}


function openProductModal(product = null) {
  byId("product-form").reset();
  byId("product-id").value = product?.id || "";
  byId("product-modal-title").textContent = product ? "Edit product" : "Add product";
  byId("product-category").value = product?.category || "General";
  byId("product-reorder").value = product?.reorder_level ?? 5;
  ["name", "sku", "supplier"].forEach((key) => byId(`product-${key}`).value = product?.[key] || "");
  byId("product-cost").value = product?.cost_price ?? "";
  byId("product-price").value = product?.selling_price ?? "";
  byId("product-stock").value = product?.stock ?? "";
  byId("product-modal").classList.remove("hidden");
}
function closeProductModal() { byId("product-modal").classList.add("hidden"); }
function bindProductActions() {
  byId("add-product-btn").addEventListener("click", () => openProductModal());
  byId("close-product-modal").addEventListener("click", closeProductModal);
  byId("cancel-product").addEventListener("click", closeProductModal);
  byId("product-modal").addEventListener("click", (event) => { if (event.target === byId("product-modal")) closeProductModal(); });
  byId("product-search").addEventListener("input", (event) => renderInventory(event.target.value));
  byId("product-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = byId("product-id").value;
    const productData = {
      name: byId("product-name").value.trim(), sku: byId("product-sku").value.trim(),
      category: byId("product-category").value.trim() || "General", supplier: byId("product-supplier").value.trim(),
      cost_price: Number(byId("product-cost").value), selling_price: Number(byId("product-price").value),
      stock: Number(byId("product-stock").value), reorder_level: Number(byId("product-reorder").value),
    };
    try {
      await apiRequest(id ? `/api/products/${id}` : "/api/products", { method: id ? "PUT" : "POST", body: JSON.stringify(productData) });
      closeProductModal(); await loadAppData(); showToast(id ? "Product updated." : "Product added.");
    } catch (error) { showToast(error.message); }
  });
  byId("products-table").addEventListener("click", async (event) => {
    const editButton = event.target.closest("[data-edit-product]");
    const deleteButton = event.target.closest("[data-delete-product]");
    if (editButton) openProductModal(state.products.find((item) => item.id === Number(editButton.dataset.editProduct)));
    if (deleteButton) {
      const id = Number(deleteButton.dataset.deleteProduct);
      const product = state.products.find((item) => item.id === id);
      if (!window.confirm(`Delete ${product?.name}?`)) return;
      try { await apiRequest(`/api/products/${id}`, { method: "DELETE" }); await loadAppData(); showToast("Product deleted."); }
      catch (error) { showToast(error.message); }
    }
  });
  byId("export-products").addEventListener("click", () => downloadCsv("products.csv", ["name", "sku", "category", "cost_price", "selling_price", "stock", "reorder_level", "supplier"], state.products));
}
function downloadCsv(filename, columns, rows) {
  const escapeCell = (value) => `"${String(value ?? "").replace(/"/g, '""')}"`;
  const csvText = [columns.join(","), ...rows.map((row) => columns.map((column) => escapeCell(row[column])).join(","))].join("\r\n");
  const blob = new Blob([csvText], { type: "text/csv;charset=utf-8" });
  const downloadUrl = URL.createObjectURL(blob);
  const link = document.createElement("a"); link.href = downloadUrl; link.download = filename; link.click(); URL.revokeObjectURL(downloadUrl);
}

function bindBillingActions() {
  byId("billing-search").addEventListener("input", (event) => renderBillingProducts(event.target.value));
  byId("billing-product-list").addEventListener("click", (event) => {
    const button = event.target.closest("[data-add-cart]"); if (!button) return;
    const product = state.products.find((item) => item.id === Number(button.dataset.addCart)); if (!product) return;
    const existing = state.cart.get(product.id);
    if ((existing?.quantity || 0) >= product.stock) return showToast("Cart quantity cannot exceed available stock.");
    state.cart.set(product.id, { product, quantity: (existing?.quantity || 0) + 1 }); renderCart();
  });
  byId("cart-items").addEventListener("click", (event) => {
    const button = event.target.closest("[data-cart-qty]"); if (!button) return;
    const id = Number(button.dataset.cartQty); const delta = Number(button.dataset.delta);
    const item = state.cart.get(id); if (!item) return;
    const next = item.quantity + delta;
    if (next <= 0) state.cart.delete(id);
    else if (next > item.product.stock) showToast("Cart quantity cannot exceed available stock.");
    else state.cart.set(id, { ...item, quantity: next });
    renderCart();
  });
  byId("discount-input").addEventListener("input", renderCart);
  byId("clear-cart").addEventListener("click", () => { state.cart.clear(); renderCart(); });
  byId("generate-invoice").addEventListener("click", async () => {
    if (!state.cart.size) return showToast("Add at least one product first.");
    const discount = Number(byId("discount-input").value || 0);
    if (discount > state.policies.max_discount_percent) showToast("Discount is above the policy limit. Invoice will be flagged in audit log.");
    try {
      const invoice = await apiRequest("/api/invoices", { method: "POST", body: JSON.stringify({ items: [...state.cart.values()].map((item) => ({ product_id: item.product.id, quantity: item.quantity })), discount_percent: discount }) });
      state.cart.clear(); byId("discount-input").value = 0; await loadAppData(); showToast(`Invoice generated: ${invoice.invoice_number}`);
    } catch (error) { showToast(error.message); }
  });
  byId("export-invoices").addEventListener("click", () => window.location.href = "/api/reports/invoices.csv");
  byId("import-products").addEventListener("click", () => byId("products-csv-file").click());
  byId("products-csv-file").addEventListener("change", async (event) => {
    const file = event.target.files?.[0]; if (!file) return;
    const form = new FormData(); form.append("file", file);
    try {
      const response = await fetch("/api/products/import-csv", { method: "POST", headers: getAuthToken() ? { Authorization: `Bearer ${getAuthToken()}` } : {}, body: form });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail || "CSV import failed");
      await loadAppData(); showToast(`${result.message}${result.duplicate_skus?.length ? ` ${result.duplicate_skus.length} duplicate SKU(s) skipped.` : ""}`);
    } catch (error) { showToast(error.message); }
    finally { event.target.value = ""; }
  });
}
function bindLossActions() {
  document.querySelectorAll(".filter-tab").forEach((button) => button.addEventListener("click", () => {
    state.activeLossFilter = button.dataset.filter;
    document.querySelectorAll(".filter-tab").forEach((tab) => tab.classList.toggle("selected", tab === button));
    renderLossCases(state.activeLossFilter);
  }));
  byId("loss-case-list").addEventListener("change", async (event) => {
    const select = event.target.closest("[data-case-status]"); if (!select) return;
    try { await apiRequest(`/api/loss-cases/${select.dataset.caseStatus}`, { method: "PATCH", body: JSON.stringify({ status: select.value }) }); await loadAppData(); showToast("Case status updated."); }
    catch (error) { showToast(error.message); }
  });
}
function bindAnalysis() {
  byId("load-profit-report")?.addEventListener("click", async () => {
    const target = byId("profit-report-result"); target.textContent = "Loading…";
    try { const data = await apiRequest("/api/analytics/profit"); target.innerHTML = `<p><strong>Gross sales:</strong> ${currency(data.gross_sales)}<br><strong>Cost of goods:</strong> ${currency(data.cost_of_goods)}<br><strong>Gross profit:</strong> ${currency(data.gross_profit)}<br><small>${escapeHtml(data.note)}</small></p>`; }
    catch (error) { target.textContent = error.message; }
  });
  byId("run-analysis").addEventListener("click", async () => {
    const button = byId("run-analysis"); button.disabled = true; button.textContent = "Analyzing…";
    try {
      const result = await apiRequest("/api/ml/analyze", { method: "POST" });
      const anomalies = result.results.filter((row) => row.is_anomaly);
      if (!result.results.length) { byId("ml-results").innerHTML = `<div class="notice-box">${escapeHtml(result.message || "No transactions are available for analysis.")}</div>`; showToast(result.message || "No data to analyze."); return; }
      byId("ml-results").innerHTML = `<div class="notice-box">Dataset: ${escapeHtml(result.mode)} · A flagged record is only a review signal, not proof of wrongdoing.</div>` + result.results.map((row) => `
        <article class="ml-result"><div><strong>${escapeHtml(row.transaction)} · ${row.is_anomaly ? "Flagged for review" : "No anomaly flagged"}</strong><small>Amount ${currency(row.amount)} · ${row.item_count} item(s) · Discount ${row.discount_percent}%<br>${escapeHtml(row.note)}</small></div><div class="score">${row.is_anomaly ? "Review" : "Normal"}<br><small>Score ${row.anomaly_score}</small></div></article>`).join("");
      showToast(`Analysis finished. ${anomalies.length} transaction(s) flagged for review.`);
    } catch (error) { showToast(error.message); }
    finally { button.disabled = false; button.textContent = "▶ Analyze recorded invoices"; }
  });
}
function bindAssistant() {
  const form = byId("assistant-form");
  const questionInput = byId("assistant-question");
  document.querySelectorAll("[data-question]").forEach((button) => button.addEventListener("click", () => { questionInput.value = button.dataset.question; form.requestSubmit(); }));
  form.addEventListener("submit", async (event) => {
    event.preventDefault(); const question = questionInput.value.trim(); if (!question) return;
    addChatMessage(question, "user"); questionInput.value = "";
    try { const result = await apiRequest("/api/assistant", { method: "POST", body: JSON.stringify({ question }) }); addChatMessage(result.answer, "bot"); }
    catch (error) { addChatMessage(`I couldn't load that response: ${error.message}`, "bot"); }
  });
}
function addChatMessage(message, role) {
  const container = byId("chat-messages");
  const item = document.createElement("div"); item.className = `chat-message ${role}`;
  const avatar = document.createElement("span"); avatar.className = "chat-badge"; avatar.textContent = role === "bot" ? "I" : "SM";
  const bubble = document.createElement("div"); bubble.className = "chat-bubble"; bubble.textContent = message;
  item.append(avatar, bubble); container.append(item); container.scrollTop = container.scrollHeight;
}
function bindPolicies() {
  byId("policy-form").addEventListener("submit", async (event) => {
    event.preventDefault(); const policy = { max_discount_percent: Number(byId("max-discount").value), gst_percent: Number(byId("gst-rate").value) };
    try { await apiRequest("/api/policies", { method: "PUT", body: JSON.stringify(policy) }); state.policies = policy; renderCart(); showToast("Policies saved."); }
    catch (error) { showToast(error.message); }
  });
}
function bindAll() {
  const accountButton=document.querySelector(".top-avatar");
  if(accountButton){accountButton.title="Sign out";accountButton.textContent="↪";accountButton.addEventListener("click",()=>{if(confirm("Sign out of InvenTrack?")){sessionStorage.removeItem("inventrack_token");sessionStorage.removeItem("inventrack_user");location.reload();}});}
  bindNavigation(); bindProductActions(); bindBillingActions(); bindLossActions(); bindAnalysis(); bindAssistant(); bindPolicies();
}
async function start() {
  const account=getAuthUser();
  if(account){const profile=document.querySelector(".profile-row");if(profile){const strong=profile.querySelector("strong");const small=profile.querySelector("small");if(strong)strong.textContent=account.store_name;if(small)small.textContent=account.email;}const demo=document.querySelector(".demo-pill");if(demo)demo.textContent="PRIVATE WORKSPACE";}
  bindAll();
  try { await loadAppData(); }
  catch (error) { const page=document.querySelector(".page-content"); if(page) page.innerHTML = `<div class="panel"><h2>Could not load InvenTrack</h2><p>${escapeHtml(error.message)}</p><p>Ensure the FastAPI server is running, then refresh this page.</p></div>`; }
}
function renderAuthScreen(){
  document.body.innerHTML = `<main class="auth-shell"><section class="auth-card"><div class="brand-mark">IT</div><p class="eyebrow">INVENTORY • BILLING • INSIGHTS</p><h1>Welcome to InvenTrack</h1><p class="muted">Sign in to your store workspace or create a new account.</p><div class="auth-tabs"><button id="loginTab" class="active" type="button">Sign in</button><button id="registerTab" type="button">Create account</button></div><form id="authForm"><label class="store-field">Store name <input name="store_name" maxlength="120" placeholder="Your store name" /></label><label>Email <input name="email" type="email" required autocomplete="email" /></label><label>Password <input name="password" type="password" minlength="8" required autocomplete="current-password" /></label><button class="primary-btn" type="submit">Sign in</button><p id="authError" class="auth-error"></p></form><small>Every account has a separate store database. Passwords are securely hashed.</small></section></main>`;
  let mode="login"; const form=document.getElementById("authForm");
  const setMode=(next)=>{mode=next;form.querySelector(".store-field").style.display=mode==="register"?"grid":"none";form.elements.store_name.required=mode==="register";form.querySelector("button[type=submit]").textContent=mode==="register"?"Create store account":"Sign in";document.getElementById("loginTab").classList.toggle("active",mode==="login");document.getElementById("registerTab").classList.toggle("active",mode==="register");form.elements.password.autocomplete=mode==="register"?"new-password":"current-password";};
  document.getElementById("loginTab").onclick=()=>setMode("login");document.getElementById("registerTab").onclick=()=>setMode("register");setMode("login");
  form.onsubmit=async(e)=>{e.preventDefault();const button=form.querySelector("button[type=submit]");button.disabled=true;document.getElementById("authError").textContent="";const data=Object.fromEntries(new FormData(form));try{const result=await apiRequest(`/api/auth/${mode}`,{method:"POST",body:JSON.stringify(data)});saveAuthSession(result);location.reload();}catch(err){document.getElementById("authError").textContent=err.message;}finally{button.disabled=false;}};
}
if(!getAuthToken()) renderAuthScreen(); else start();
