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

async function readRecords(path) {
  const response = await fetch(path);
  const result = await response.json();
  if (!response.ok) {
    throw new Error(result.detail || "تعذر تحميل بيانات النماذج");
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
      const built = buildPayload.data(formValues(form));
      await request(built.path || buildPayload.path, "POST", built.data || built);
      showNotice(successMessage);
      window.location.reload();
    } catch (error) {
      showNotice(error.message, true);
    } finally {
      button.disabled = false;
    }
  });
}

async function initialize() {
  try {
    const [routes, buses, cards, centers, drivers, centerEmployees] = await Promise.all([
      readRecords("/api/routes"),
      readRecords("/api/buses"),
      readRecords("/api/cards"),
      readRecords("/api/centers"),
      readRecords("/api/drivers"),
      readRecords("/api/center/employees"),
    ]);
    const routeSelect = document.querySelector('#bus-form select[name="route_id"]');
    routeSelect.replaceChildren(new Option("اختر مسارًا", ""));
    routes.forEach((route) => routeSelect.add(new Option(route.name, route.id)));

    const busSelect = document.querySelector('#trip-form select[name="bus_id"]');
    busSelect.replaceChildren(new Option("اختر حافلة", ""));
    buses.forEach((bus) => busSelect.add(new Option(bus.plate_number, bus.id)));

    const centerSelect = document.querySelector('#center-employee-form select[name="center_id"]');
    centerSelect.replaceChildren(new Option("اختر مركزاً", ""));
    centers.filter((center) => center.active).forEach((center) =>
      centerSelect.add(new Option(`${center.name} - ${center.code}`, center.id))
    );

    const driverSelect = document.querySelector('#driver-assignment-form select[name="driver_id"]');
    driverSelect.replaceChildren(new Option("اختر السائق", ""));
    drivers.filter((driver) => driver.active).forEach((driver) =>
      driverSelect.add(new Option(driver.full_name + " - " + driver.username, driver.id))
    );
    const assignmentBusSelect = document.querySelector('#driver-assignment-form select[name="bus_id"]');
    assignmentBusSelect.replaceChildren(new Option("اختر الحافلة", ""));
    buses.filter((bus) => bus.active).forEach((bus) =>
      assignmentBusSelect.add(new Option(bus.plate_number, bus.id))
    );

    const employeeHost = document.querySelector("#center-employee-status-list");
    const employeeTable = document.createElement("table");
    const employeeHead = document.createElement("tr");
    ["الموظف", "المركز", "اسم المستخدم", "الجهاز", "الحالة", "الإجراء"].forEach((label) => {
      const th = document.createElement("th"); th.textContent = label; employeeHead.append(th);
    });
    employeeTable.append(employeeHead);
    centerEmployees.forEach((employee) => {
      const tr = document.createElement("tr");
      [employee.full_name, employee.center_name, employee.username, employee.device_id,
       employee.active ? "فعال" : "موقوف"].forEach((value) => {
        const td = document.createElement("td"); td.textContent = value; tr.append(td);
      });
      const actionCell = document.createElement("td");
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.textContent = employee.active ? "إيقاف الحساب" : "إعادة تفعيل";
      toggle.addEventListener("click", async () => {
        toggle.disabled = true;
        try {
          await request(`/api/center/employees/${employee.id}/status?active=${!employee.active}`, "PATCH");
          showNotice(employee.active ? "تم إيقاف الموظف وإلغاء جلسة دخوله" : "تمت إعادة تفعيل الموظف");
          window.location.reload();
        } catch (error) {
          showNotice(error.message, true); toggle.disabled = false;
        }
      });
      actionCell.append(toggle); tr.append(actionCell); employeeTable.append(tr);
    });
    if (centerEmployees.length) employeeHost.replaceChildren(employeeTable);
    else { const empty = document.createElement("p"); empty.className = "empty"; empty.textContent = "لا يوجد موظفون مسجلون."; employeeHost.replaceChildren(empty); }

    const cardSelect = document.querySelector('#topup-form select[name="card_id"]');
    cardSelect.replaceChildren(new Option("اختر بطاقة", ""));
    const tripCardSelect = document.querySelector('#trip-form select[name="card_uid"]');
    tripCardSelect.replaceChildren(new Option("اختر بطاقة", ""));
    cards.forEach((card) => {
      const printed = card.card_number ? `رقم ${card.card_number}` : "دون رقم مطبوع";
      cardSelect.add(new Option(`${printed} - ${card.holder_name}`, card.id));
      tripCardSelect.add(new Option(`${printed} - ${card.holder_name}`, card.nfc_uid));
    });
  } catch (error) {
    showNotice(error.message, true);
  }
}

bindForm("#driver-form", {
  path: "/api/drivers",
  data: (values) => values,
}, "تم إنشاء حساب السائق. احفظ بيانات الدخول ومعرّف الجهاز لدى الإدارة بشكل آمن.");

const assignmentForm = document.querySelector("#driver-assignment-form");
assignmentForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = assignmentForm.querySelector("button");
  button.disabled = true;
  try {
    const values = formValues(assignmentForm);
    await request(`/api/drivers/${Number(values.driver_id)}/assignment`, "PUT", {
      bus_id: Number(values.bus_id),
    });
    showNotice("تم تخصيص الحافلة للسائق بنجاح");
    window.location.reload();
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    button.disabled = false;
  }
});

bindForm("#passenger-form", {
  path: "/api/passengers",
  data: (values) => values,
}, "تم إنشاء حساب الراكب وربطه بالبطاقة.");

bindForm("#center-form", {
  path: "/api/centers",
  data: (values) => values,
}, "تم إنشاء مركز الشحن.");

bindForm("#center-employee-form", {
  path: null,
  data: (values) => {
    const centerId = Number(values.center_id);
    return {
      path: `/api/centers/${centerId}/employees`,
      data: { ...values, center_id: centerId },
    };
  },
}, "تم إنشاء حساب موظف المركز.");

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
