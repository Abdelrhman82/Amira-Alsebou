const money = new Intl.NumberFormat("ar-EG", {
  style: "currency",
  currency: "EGP",
  maximumFractionDigits: 0,
});
const number = new Intl.NumberFormat("ar-EG");
const palette = ["#9b3d4a", "#c49a3c", "#3d7a72", "#6e4c41", "#d27c54", "#4f6d8c"];
const charts = {};
let searchTimer;

const titles = {
  overview: ["نظرة عامة", "ملخص الإيرادات والتحصيل وحالة الفواتير"],
  insights: ["رؤى متقدمة", "أنماط الأسبوع، حجم الفاتورة، الخصم والإلغاء"],
  customers: ["العملاء", "القيمة، التكرار، المستحقات وجودة البيانات"],
  products: ["المنتجات", "الأصناف المباعة والهامش والكتالوج"],
  invoices: ["الفواتير", "بحث وتصفية لكل الفواتير"],
  payments: ["المدفوعات", "التحصيل اليومي وأكبر الإيصالات"],
};

Chart.defaults.font.family = "Cairo, sans-serif";
Chart.defaults.color = "#7a655d";

function qs(extra = {}) {
  const params = new URLSearchParams();
  const start = document.getElementById("startDate").value;
  const end = document.getElementById("endDate").value;
  if (start) params.set("start", start);
  if (end) params.set("end", end);
  Object.entries(extra).forEach(([k, v]) => {
    if (v) params.set(k, v);
  });
  const query = params.toString();
  return query ? `?${query}` : "";
}

async function getJson(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`فشل تحميل ${path}`);
  return res.json();
}

function upsertChart(id, config) {
  if (charts[id]) charts[id].destroy();
  const ctx = document.getElementById(id);
  if (!ctx) return;
  charts[id] = new Chart(ctx, config);
}

function kpis(target, items) {
  document.getElementById(target).innerHTML = items
    .map(
      ([label, value, hint]) => `
      <article class="kpi">
        <span>${label}</span>
        <strong>${value}</strong>
        <em>${hint || ""}</em>
      </article>`
    )
    .join("");
}

function doughnut(id, rows, valueKey = "count") {
  upsertChart(id, {
    type: "doughnut",
    data: {
      labels: rows.map((r) => r.label),
      datasets: [{ data: rows.map((r) => r[valueKey]), backgroundColor: palette, borderWidth: 0 }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", rtl: true } },
    },
  });
}

function badgeClass(key) {
  return (
    {
      PAID: "paid",
      PARTIAL: "partial",
      UNPAID: "unpaid",
      NEW: "new",
      CANCELLED: "cancelled",
      DELIVERED: "delivered",
    }[key] || "new"
  );
}

function currentPage() {
  const hash = (location.hash || "#overview").replace("#", "");
  return titles[hash] ? hash : "overview";
}

function showPage(name) {
  document.querySelectorAll(".page").forEach((el) => el.classList.toggle("active", el.id === `page-${name}`));
  document.querySelectorAll("#nav a").forEach((el) => el.classList.toggle("active", el.dataset.page === name));
  document.getElementById("pageTitle").textContent = titles[name][0];
  document.getElementById("pageSubtitle").textContent = titles[name][1];
}

async function loadOverview() {
  const query = qs();
  const [summary, trend, methods, status, products, customers, people, invoices, outstanding] =
    await Promise.all([
      getJson(`/api/summary${query}`),
      getJson(`/api/sales-trend${query}`),
      getJson(`/api/payments-by-method${query}`),
      getJson(`/api/invoice-status${query}`),
      getJson(`/api/top-products${query}`),
      getJson(`/api/top-customers${query}`),
      getJson(`/api/sales-by-person${query}`),
      getJson(`/api/recent-invoices${query}`),
      getJson("/api/outstanding"),
    ]);

  kpis("kpis", [
    ["إجمالي الإيرادات", money.format(summary.revenue), `${summary.invoices} فاتورة نشطة`],
    ["المحصّل", money.format(summary.paid), `نسبة التحصيل ${number.format(summary.collection_rate)}٪`],
    ["المتبقي", money.format(summary.outstanding), "مستحقات مفتوحة"],
    ["الخصومات", money.format(summary.discounts), `ربح تقديري ${money.format(summary.profit)}`],
    ["العملاء", number.format(summary.customers), `${number.format(summary.products)} منتج`],
    ["متوسط الفاتورة", money.format(summary.avg_invoice), `${summary.cancelled} فاتورة ملغاة`],
  ]);

  upsertChart("trendChart", {
    type: "line",
    data: {
      labels: trend.map((r) => r.label),
      datasets: [
        {
          label: "الإيراد",
          data: trend.map((r) => r.revenue),
          borderColor: "#9b3d4a",
          backgroundColor: "rgba(155, 61, 74, 0.12)",
          fill: true,
          tension: 0.35,
        },
        {
          label: "المحصّل",
          data: trend.map((r) => r.paid),
          borderColor: "#3d7a72",
          fill: true,
          tension: 0.35,
          backgroundColor: "rgba(61, 122, 114, 0.08)",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "top", rtl: true, labels: { boxWidth: 12 } } },
      scales: { y: { ticks: { callback: (v) => number.format(v) } } },
    },
  });

  upsertChart("methodChart", {
    type: "doughnut",
    data: {
      labels: methods.map((r) => r.method),
      datasets: [{ data: methods.map((r) => r.amount), backgroundColor: palette, borderWidth: 0 }],
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
  });
  document.getElementById("methodLegend").innerHTML = methods
    .map(
      (r, i) =>
        `<li><span style="color:${palette[i % palette.length]}">●</span> ${r.method}: ${money.format(r.amount)} (${number.format(r.count)})</li>`
    )
    .join("");

  doughnut("payStatusChart", status.payment_status);
  doughnut("invStatusChart", status.status);
  upsertChart("personChart", {
    type: "bar",
    data: {
      labels: people.map((r) => r.name),
      datasets: [{ label: "الإيراد", data: people.map((r) => r.revenue), backgroundColor: "#9b3d4a", borderRadius: 8 }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { x: { ticks: { callback: (v) => number.format(v) } } },
    },
  });

  document.getElementById("productsBody").innerHTML = products
    .map((r) => `<tr><td class="name">${r.name}</td><td>${number.format(r.quantity)}</td><td>${money.format(r.revenue)}</td></tr>`)
    .join("");
  document.getElementById("customersBody").innerHTML = customers
    .map(
      (r) =>
        `<tr><td class="name">${r.name}</td><td>${number.format(r.invoices)}</td><td>${money.format(r.revenue)}</td><td>${money.format(r.remaining)}</td></tr>`
    )
    .join("");
  document.getElementById("invoicesBody").innerHTML = invoices
    .map(
      (r) =>
        `<tr><td>${r.number}</td><td class="name">${r.customer}</td><td>${r.created_at}</td><td><span class="badge ${badgeClass(r.payment_key)}">${r.payment_status}</span></td><td>${money.format(r.total)}</td></tr>`
    )
    .join("");
  document.getElementById("outstandingBody").innerHTML = outstanding
    .map(
      (r) =>
        `<tr><td class="name">${r.customer}</td><td>${r.number}</td><td>${money.format(r.paid)}</td><td>${money.format(r.remaining)}</td></tr>`
    )
    .join("");
}

async function loadInsights() {
  const data = await getJson(`/api/insights${qs()}`);
  kpis("insightKpis", [
    ["عملاء متكررون", number.format(data.customers.returning), `${money.format(data.customers.returning_revenue)} إيراد`],
    ["عملاء لمرة واحدة", number.format(data.customers.new), `${money.format(data.customers.new_revenue)} إيراد`],
    ["تركيز أكبر 10", `${number.format(data.customers.top10_share)}٪`, "من إجمالي الإيراد"],
    ["متوسط أيام التحصيل", number.format(data.collection.avg_days), `الوسيط ${number.format(data.collection.median_days)} يوم`],
    ["تحصيل خلال يوم", `${number.format(data.collection.same_day_rate)}٪`, "من الإيصالات"],
    ["هامش تقديري", money.format(data.margin.estimated), `${data.margin.below_cost_lines} بند تحت التكلفة`],
  ]);
  document.getElementById("alerts").innerHTML = data.alerts.map((a) => `<div class="alert">${a}</div>`).join("");
  upsertChart("weekdayChart", {
    type: "bar",
    data: {
      labels: data.weekday.map((r) => r.label),
      datasets: [{ label: "الإيراد", data: data.weekday.map((r) => r.revenue), backgroundColor: "#9b3d4a", borderRadius: 8 }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { ticks: { callback: (v) => number.format(v) } } },
    },
  });
  upsertChart("sizeChart", {
    type: "bar",
    data: {
      labels: data.sizes.map((r) => r.label),
      datasets: [{ label: "عدد الفواتير", data: data.sizes.map((r) => r.count), backgroundColor: "#3d7a72", borderRadius: 8 }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
    },
  });
  document.getElementById("discountBody").innerHTML = (data.discounts.length ? data.discounts : [{ reason: "لا توجد خصومات", count: 0, amount: 0 }])
    .map((r) => `<tr><td class="name">${r.reason}</td><td>${number.format(r.count)}</td><td>${money.format(r.amount)}</td></tr>`)
    .join("");
  document.getElementById("cancelBody").innerHTML = (data.cancels.length ? data.cancels : [{ reason: "لا توجد إلغاءات", count: 0, amount: 0 }])
    .map((r) => `<tr><td class="name">${r.reason}</td><td>${number.format(r.count)}</td><td>${money.format(r.amount)}</td></tr>`)
    .join("");
}

async function loadCustomers() {
  const data = await getJson(`/api/customers-page${qs({ q: document.getElementById("customerSearch").value })}`);
  kpis("customerKpis", [
    ["إجمالي العملاء", number.format(data.rows.length), `${data.quality.archived} مؤرشف`],
    ["أسماء مكررة", number.format(data.quality.duplicate_names), "قد يحتاجون دمج"],
    ["بدون بريد", number.format(data.quality.missing_email), `${data.quality.invalid_email} بريد غير صالح`],
    ["بملاحظات", number.format(data.quality.with_notes), "جودة بيانات ومتابعة"],
  ]);
  document.getElementById("customerRows").innerHTML = data.rows
    .map(
      (r) => `
      <tr>
        <td class="name">${r.name}${r.duplicate_name ? ' <span class="badge partial">مكرر</span>' : ""}</td>
        <td>${r.phone || "—"}</td>
        <td>${number.format(r.invoices)}</td>
        <td>${money.format(r.revenue)}</td>
        <td>${money.format(r.remaining)}</td>
        <td>${r.last_order || "—"}${r.days_since != null ? ` (${number.format(r.days_since)} يوم)` : ""}</td>
        <td class="name">${r.notes || ""}</td>
      </tr>`
    )
    .join("");
}

async function loadProducts() {
  const data = await getJson(`/api/products-page${qs({ q: document.getElementById("productSearch").value })}`);
  kpis("productKpis", [
    ["الكتالوج", number.format(data.stats.catalog), "منتج مسجّل"],
    ["أسماء مباعة", number.format(data.stats.sold_names), "ظهرت في الفواتير"],
    ["لم تُبع", number.format(data.stats.never_sold), "من الكتالوج"],
    ["هامش سالب", number.format(data.stats.negative_margin), "صنف يحتاج مراجعة سعر"],
  ]);
  document.getElementById("productRows").innerHTML = data.rows
    .map(
      (r) =>
        `<tr><td class="name">${r.name}</td><td>${number.format(r.quantity)}</td><td>${money.format(r.revenue)}</td><td>${money.format(r.margin)}</td></tr>`
    )
    .join("");
  document.getElementById("lowMarginBody").innerHTML = (data.low_margin.length ? data.low_margin : [{ name: "لا توجد أصناف تحت التكلفة", margin: 0, revenue: 0 }])
    .map((r) => `<tr><td class="name">${r.name}</td><td>${money.format(r.margin)}</td><td>${money.format(r.revenue)}</td></tr>`)
    .join("");
  document.getElementById("catalogBody").innerHTML = data.catalog_sample
    .map(
      (r) =>
        `<tr><td>${r.sku}</td><td class="name">${r.name}</td><td>${money.format(r.sale_price)}</td><td>${money.format(r.cost_price)}</td></tr>`
    )
    .join("");
}

async function loadInvoices() {
  const rows = await getJson(
    `/api/invoices-page${qs({
      q: document.getElementById("invoiceSearch").value,
      payment_status: document.getElementById("payFilter").value,
      status: document.getElementById("statusFilter").value,
    })}`
  );
  document.getElementById("invoiceRows").innerHTML = rows
    .map(
      (r) => `
      <tr>
        <td>${r.number}</td>
        <td class="name">${r.customer}</td>
        <td>${r.created_at}</td>
        <td>${r.salesperson}</td>
        <td><span class="badge ${badgeClass(r.payment_key)}">${r.payment_status}</span></td>
        <td>${money.format(r.total)}</td>
        <td>${money.format(r.remaining)}</td>
      </tr>`
    )
    .join("");
}

async function loadPayments() {
  const data = await getJson(
    `/api/payments-page${qs({
      q: document.getElementById("paymentSearch").value,
      method: document.getElementById("methodFilter").value,
    })}`
  );
  upsertChart("payTrendChart", {
    type: "line",
    data: {
      labels: data.daily.map((r) => r.label),
      datasets: [
        {
          label: "التحصيل",
          data: data.daily.map((r) => r.amount),
          borderColor: "#3d7a72",
          backgroundColor: "rgba(61, 122, 114, 0.12)",
          fill: true,
          tension: 0.35,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { ticks: { callback: (v) => number.format(v) } } },
    },
  });
  document.getElementById("largestPayBody").innerHTML = data.largest
    .map(
      (r) =>
        `<tr><td>${r.receipt}</td><td class="name">${r.customer}</td><td>${r.method}</td><td>${money.format(r.amount)}</td></tr>`
    )
    .join("");
  document.getElementById("paymentRows").innerHTML = data.rows
    .map(
      (r) =>
        `<tr><td>${r.receipt}</td><td>${r.invoice}</td><td class="name">${r.customer}</td><td>${r.method}</td><td>${money.format(r.amount)}</td><td>${r.paid_at}</td></tr>`
    )
    .join("");
}

const loaders = {
  overview: loadOverview,
  insights: loadInsights,
  customers: loadCustomers,
  products: loadProducts,
  invoices: loadInvoices,
  payments: loadPayments,
};

async function loadCurrent() {
  const page = currentPage();
  showPage(page);
  await loaders[page]();
}

function debounceReload() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadCurrent, 280);
}

async function init() {
  const meta = await getJson("/api/meta");
  document.getElementById("startDate").min = meta.min_date;
  document.getElementById("startDate").max = meta.max_date;
  document.getElementById("endDate").min = meta.min_date;
  document.getElementById("endDate").max = meta.max_date;
  await loadCurrent();
}

document.getElementById("applyBtn").addEventListener("click", loadCurrent);
document.getElementById("resetBtn").addEventListener("click", () => {
  document.getElementById("startDate").value = "";
  document.getElementById("endDate").value = "";
  loadCurrent();
});
window.addEventListener("hashchange", loadCurrent);
["customerSearch", "productSearch", "invoiceSearch", "paymentSearch"].forEach((id) => {
  document.getElementById(id).addEventListener("input", debounceReload);
});
["payFilter", "statusFilter", "methodFilter"].forEach((id) => {
  document.getElementById(id).addEventListener("change", loadCurrent);
});

init().catch((err) => {
  document.getElementById("kpis").innerHTML = `<article class="kpi"><span>تعذر التحميل</span><strong>${err.message}</strong></article>`;
});
