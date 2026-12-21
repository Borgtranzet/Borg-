const notice = document.querySelector("#notice");

function showNotice(message, isError = false) {
  notice.textContent = message;
  notice.classList.toggle("error", isError);
}

async function request(path, method, data) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(result.detail || "تعذر إتمام الطلب");
  }
  return result;
}

function formValues(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function bindForm(id, buildPayload, successMessage) {
  const form = document.querySelector(id);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      await request(buildPayload.path, "POST", buildPayload.data(formValues(form)));
      showNotice(successMessage);
      window.location.reload();
    } catch (error) {
      showNotice(error.message, true);
    } finally {
      button.disabled = false;
    }
  });
}

async function loadOptions(path, selector, getLabel, emptyLabel) {
  const select = document.querySelector(selector);
  const response = await fetch(path);
  if (!response.ok) throw new Error("تعذر تحميل بيانات النماذج");
  const records = await response.json();
  select.replaceChildren(new Option(emptyLabel, ""));
  for (const record of records) {
    select.add(new Option(getLabel(record), record.id));
  }
}

async function initialize() {
  try {
    const [routes, buses, cards] = await Promise.all([
      fetch("/api/routes").then((response) => response.json()),
      fetch("/api/buses").then((response) => response.json()),
      fetch("/api/cards").then((response) => response.json()),
    ]);
    const routeSelect = document.querySelector('#bus-form select[name="route_id"]');
    routeSelect.replaceChildren(new Option("اختر مسارًا", ""));
    routes.forEach((route) => routeSelect.add(new Option(route.name, route.id)));

    const busSelect = document.querySelector('#trip-form select[name="bus_id"]');
    busSelect.replaceChildren(new Option("اختر حافلة", ""));
    buses.forEach((bus) => busSelect.add(new Option(bus.plate_number, bus.id)));

    const cardSelect = document.querySelector('#topup-form select[name="card_id"]');
    cardSelect.replaceChildren(new Option("اختر بطاقة", ""));
    const tripCardSelect = document.querySelector('#trip-form select[name="card_uid"]');
    tripCardSelect.replaceChildren(new Option("اختر بطاقة", ""));
    cards.forEach((card) => {
      cardSelect.add(new Option(`${card.holder_name} - ${card.nfc_uid}`, card.id));
      tripCardSelect.add(new Option(`${card.holder_name} - ${card.nfc_uid}`, card.nfc_uid));
    });
  } catch (error) {
    showNotice(error.message, true);
  }
}

bindForm("#route-form", {
  path: "/api/routes",
  data: (values) => ({ ...values, fare: Number(values.fare) }),
}, "تمت إضافة المسار.");
bindForm("#bus-form", {
  path: "/api/buses",
  data: (values) => ({ ...values, route_id: Number(values.route_id) }),
}, "تمت إضافة الحافلة.");
bindForm("#card-form", {
  path: "/api/cards",
  data: (values) => values,
}, "تم إصدار البطاقة.");
bindForm("#topup-form", {
  path: null,
  data: (values) => ({ amount: Number(values.amount) }),
}, "تم شحن البطاقة.");
document.querySelector("#topup-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const values = formValues(form);
    await request(`/api/cards/${values.card_id}/topup`, "POST", { amount: Number(values.amount) });
    showNotice("تم شحن البطاقة.");
    window.location.reload();
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    button.disabled = false;
  }
});
bindForm("#trip-form", {
  path: "/api/trips",
  data: (values) => ({ ...values, bus_id: Number(values.bus_id) }),
}, "تم تسجيل الرحلة وخصم الأجرة.");

initialize();
