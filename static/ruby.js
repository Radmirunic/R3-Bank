"use strict";
const $ = (s) => document.querySelector(s),
  root = $("#root"),
  pop = $("#pop"),
  LS = localStorage,
  SS = sessionStorage;
let lang = LS.rubyLang || "ru",
  dark = LS.rubyDark === "1",
  easy = LS.rubyEasy === "1",
  folded = LS.rubyFold === "1",
  token = SS.rubyToken || "",
  manager = SS.rubyManager || "",
  u,
  admin,
  page = location.hash.slice(1) || "home",
  masked = false,
  pending,
  loginData,
  timer;
const t = (ru, en, kk) => ({ ru, en, kk })[lang],
  esc = (v) =>
    String(v ?? "").replace(/[<>&"']/g, (c) => "&#" + c.charCodeAt(0) + ";"),
  money = (v) =>
    Number(v || 0).toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " ₸",
  date = (v) =>
    new Date(v).toLocaleString(
      lang === "kk" ? "kk-KZ" : lang === "en" ? "en-GB" : "ru-RU",
      {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Almaty",
      },
    ),
  nameOf = (k) => people[k] || k,
  initials = (k) =>
    nameOf(k)
      .split(" ")
      .slice(0, 2)
      .map((s) => s[0])
      .join("")
      .toUpperCase(),
  paths = {
    club: "M3 9H21V13H3ZM5 13V21H19V13M12 9V21M12 9C3 9 5 0 9 4L12 9C21 9 19 0 15 4Z",
    home: "M3 10L12 3L21 10V21H15V14H9V21H3Z",
    send: "M5 19L19 5M6 5H19V18",
    get: "M19 5L5 19M5 6V19H18",
    plus: "M12 4V20M4 12H20",
    pay: "M5 3H19V21L15 18L12 21L9 18L5 21ZM9 8H15M9 12H14",
    save: "M3 8H20V20H3ZM3 8L17 3V8M21 12H15V16H21Z",
    shield: "M12 2L21 6V11Q21 18 12 22Q3 18 3 11V6ZM8 12L11 15L16 9",
    chart: "M4 20V12M12 20V4M20 20V8",
    history: "M3 12A9 9 0 1 0 6 5L3 8M3 3V8H8M12 7V12L16 14",
    menu: "M3 6H21M3 12H21M3 18H21",
    close: "M5 5L19 19M19 5L5 19",
    sun: "M12 7A5 5 0 1 0 12.01 7M12 2V4M12 20V22M2 12H4M20 12H22M5 5L6 6M18 18L19 19M5 19L6 18M18 6L19 5",
    moon: "M20 15A9 9 0 0 1 9 3A9 9 0 1 0 20 15Z",
    bell: "M4 17H20L18 13V9A6 6 0 1 0 6 9V13ZM10 20Q12 23 14 20",
    exit: "M10 3H4V21H10M9 12H22M17 7L22 12L17 17",
    user: "M12 3A4 4 0 1 0 12.01 3M4 21V19Q4 14 12 14Q20 14 20 19V21Z",
    card: "M2 5H22V19H2ZM2 10H22M6 15H10",
    eye: "M2 12Q12 -2 22 12Q12 26 2 12ZM12 9A3 3 0 1 0 12.01 9",
    next: "M9 5L16 12L9 19",
    code: "M7 6L2 12L7 18M17 6L22 12L17 18M14 3L10 21",
    bank: "M2 8L12 2L22 8ZM5 11V18M12 11V18M19 11V18M2 21H22",
  };
const icon = (k) =>
    '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    paths[k] +
    '"/></svg>',
  ico = (k) => '<i class="ico">' + icon(k) + "</i>",
  btn = (id, label, cl = "", title = "") =>
    '<button type="button" class="' +
    cl +
    '" data-do="' +
    esc(id) +
    '" ' +
    (title
      ? 'title="' + esc(title) + '" aria-label="' + esc(title) + '"'
      : "") +
    ">" +
    label +
    "</button>",
  bar = (a, b = "") => '<div class="bar">' + a + b + "</div>",
  box = (a, b = "", side = "") =>
    '<section class="box">' +
    (a ? bar("<h2>" + a + "</h2>", side) : "") +
    b +
    "</section>",
  stack = (...a) => '<div class="stack">' + a.join("") + "</div>",
  grid = (a, b) => '<div class="grid">' + a + b + "</div>",
  line = (i, s, m = "", r = "", id = "") => {
    let body =
      (i ? ico(i) : "") +
      '<div class="grow"><b>' +
      s +
      "</b><small>" +
      m +
      "</small></div>" +
      r;
    return id ? btn(id, body, "line") : '<div class="line">' + body + "</div>";
  },
  input = (k, l, type = "text", hint = "", extra = "") =>
    "<label>" +
    l +
    '<input name="' +
    k +
    '" type="' +
    type +
    '" placeholder="' +
    esc(hint) +
    '" ' +
    extra +
    " required></label>",
  select = (k, l, options) =>
    "<label>" +
    l +
    '<select name="' +
    k +
    '">' +
    Object.entries(options)
      .map(([a, b]) => '<option value="' + esc(a) + '">' + esc(b) + "</option>")
      .join("") +
    "</select></label>",
  form = (id, fields, label) =>
    '<form data-form="' +
    id +
    '">' +
    fields +
    '<button class="primary">' +
    label +
    '</button><small class="warn" role="alert"></small></form>',
  brand = '<div class="brand">R³ <span>BANK</span></div>',
  waves =
    '<svg class="waves" viewBox="0 0 500 280" preserveAspectRatio="none">' +
    Array.from(
      { length: 49 },
      (_, i) =>
        '<path d="M' +
        (95 + i * 5) +
        " 340 C" +
        (430 + i * 4) +
        " 190 " +
        (160 + i * 6) +
        " 40 " +
        (480 + i * 4) +
        ' -45"/>',
    ).join("") +
    "</svg>";
function labels() {
  return {
    home: t("Главная", "Overview", "Басты бет"),
    send: t("Переводы", "Transfers", "Аударымдар"),
    pay: t("Платежи", "Payments", "Төлемдер"),
    save: t("Накопления", "Savings", "Жинақтар"),
    history: t("История", "History", "Тарих"),
    chart: t("Аналитика", "Analytics", "Талдау"),
    club: "R³ Club",
    shield: "R³ Shield",
    user: t("Профиль", "Profile", "Профиль"),
    bell: t("Уведомления", "Notifications", "Хабарламалар"),
    manager: t("Управление", "Management", "Басқару"),

    plus: t("Пополнить", "Top up", "Толтыру"),
    card: t("Карта", "Card", "Карта"),
  };
}
const next = () => t("Продолжить", "Continue", "Жалғастыру"),
  confirmText = () => t("Подтвердить", "Confirm", "Растау"),
  empty = () =>
    '<p class="mut">' +
    t("Пока нет записей", "No records yet", "Әзірге жазба жоқ") +
    "</p>",
  pin = () =>
    input(
      "pin",
      "PIN",
      "password",
      "••••",
      'inputmode="numeric" maxlength="4" pattern="[0-9]{4}"',
    ),
  amount = () =>
    input(
      "amount",
      t("Сумма", "Amount", "Сома") + " · ₸",
      "number",
      "0",
      'min="1" max="10000000" step=".01"',
    ),
  tools = () =>
    '<div class="tools"><select aria-label="Язык / Language / Тіл" id="lang">' +
    ["ru", "kk", "en"]
      .map(
        (l, i) =>
          '<option value="' +
          l +
          '" ' +
          (l === lang ? "selected" : "") +
          ">" +
          ["RU", "ҚАЗ", "EN"][i] +
          "</option>",
      )
      .join("") +
    "</select>" +
    btn(
      "dark",
      icon(dark ? "sun" : "moon"),
      "",
      t("Тема", "Theme", "Тақырып"),
    ) +
    btn("easy", easy ? "✓ Easy" : "R³ Easy", easy ? "on" : "") +
    (u && page !== "manager"
      ? btn(
          "go:bell",
          icon("bell") + (u.unread_notifications ? " •" : ""),
          "",
          labels().bell,
        )
      : "") +
    "</div>";
function notify(s) {
  let n = $("#toast");
  n.textContent = s;
  n.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => (n.hidden = true), 5200);
}
function modal(title, body) {
  pop.innerHTML =
    bar("<h2>" + title + "</h2>", btn("close", icon("close"), "", "Close")) +
    body +
    '<small id="err" class="warn"></small>';
  if (!pop.open) pop.showModal();
}
async function api(path, data) {
  let res = await fetch("/api/" + path, {
    method: data ? "POST" : "GET",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(["manager", "manager/logout"].includes(path)
        ? { "X-Manager": manager }
        : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (res.redirected && res.url.endsWith("/join")) {
    location.replace("/join");
    throw Error("R3 LIVE");
  }
  let r = await res.json();
  if (r.join) {
    location.replace("/join");
    throw r;
  }
  if (!res.ok) {
    if (path === "manager") (SS.removeItem("rubyManager"), (manager = ""));
    if (path === "me" && [401, 422].includes(res.status)) {
      logout();
    }
    throw r;
  }
  return r;
}
function logout() {
  if (manager) api("manager/logout", {}).catch(() => {});
  loginData = null;
  pending = null;
  token = "";
  u = null;
  manager = "";
  admin = null;
  SS.removeItem("rubyToken");
  SS.removeItem("rubyManager");
  page = "home";
  location.hash = "";
  pop.close();
  render();
}
function auth(sign = false) {
  let l = labels(),
    login = t("Войти", "Sign in", "Кіру"),
    reg = t("Регистрация", "Register", "Тіркелу");
  root.innerHTML =
    '<div class="top bar">' +
    brand +
    tools() +
    '</div><div class="login">' +
    stack(
      '<div class="card">' +
        waves +
        bar(brand, '<div class="tier">RUBY EDITION</div>') +
        "<h1>" +
        t("Банк вашей мечты", "The bank of your dreams", "Арманыңыздағы банк") +
        "</h1><small>ALMATY &nbsp; / &nbsp; KAZAKHSTAN</small></div>",
      '<div class="intro mut">' +
        t(
          "Учебный банк. Используйте только вымышленные данные.",
          "Demo bank. Use fictional data only.",
          "Оқу банкі. Тек ойдан шығарылған деректерді пайдаланыңыз.",
        ) +
        "</div>",
    ) +
    stack(
      box(
        sign ? reg : login,
        form(
          sign ? "register" : "login",
          input("username", t("Логин", "Username", "Логин"), "text", "rasul") +
            (sign
              ? input(
                  "phone",
                  t("Телефон", "Phone", "Телефон"),
                  "tel",
                  "+7 700 000 00 00",
                ) + input("email", "Email", "email")
              : "") +
            input(
              "password",
              t("Пароль", "Password", "Құпиясөз"),
              "password",
              "••••••••",
              'minlength="8"',
            ),
          sign ? reg : login,
        ),
        btn(sign ? "login" : "register", sign ? login : reg, "link"),
      ),
      box(
        t("Демосчета", "Demo accounts", "Демо шоттар"),
        Object.entries(people)
          .map(([k, v]) =>
            btn(
              "demo:" + k,
              '<span class="avatar">' +
                initials(k) +
                '</span><div class="grow">' +
                v +
                "<small>@" +
                k +
                "</small></div>" +
                icon("next"),
              "line",
            ),
          )
          .join("") + "<small>DemoR3@123 · PIN 1234</small>",
      ),
      bar(btn("go:manager", icon("shield") + l.manager, "link")),
    ) +
    "</div>";
}
function shell(body) {
  let l = labels(),
    keys = easy
      ? ["home", "send", "card", "pay", "club", "history", "shield", "user"]
      : [
          "home",
          "send",
          "pay",
          "club",
          "save",
          "history",
          "chart",
          "shield",
          "user",
        ];
  root.innerHTML =
    '<div class="shade" data-do="menu"></div><aside>' +
    bar(brand, btn("menu", icon("close"), "phone", "Close")) +
    keys
      .map((k) =>
        btn(
          "go:" + k,
          icon(k) + "<span>" + l[k] + "</span>",
          "nav " +
            (page === k ||
            (k === "history" && ["transfers", "payments"].includes(page))
              ? "active"
              : ""),
          l[k],
        ),
      )
      .join("") +
    '<div class="bottom">' +
    btn(
      "go:manager",
      icon("bank") + "<span>" + l.manager + "</span>",
      "nav",
      l.manager,
    ) +
    btn(
      "exit",
      icon("exit") + "<span>" + t("Выйти", "Sign out", "Шығу") + "</span>",
      "nav",
      "Exit",
    ) +
    '</div></aside><main><div class="wrap"><header class="bar"><div class="row">' +
    btn("menu", icon("menu"), "", "Menu") +
    "<h2>" +
    (["transfers", "payments"].includes(page)
      ? historyTitle(page)
      : l[page] || "R³") +
    "</h2></div>" +
    tools() +
    '</header><div class="enter">' +
    body +
    "</div></div></main>";
}
function card() {
  return (
    '<div class="card">' +
    waves +
    bar(
      brand,
      '<span class="tier">' +
        (u.card.frozen
          ? t("ЗАМОРОЖЕНА", "FROZEN", "БҰҒАТТАЛДЫ")
          : "RUBY • DEMO") +
        "</span>",
    ) +
    "<div><small>" +
    t("Баланс карты", "Card balance", "Карта балансы") +
    '</small><div class="row"><b>' +
    (masked ? "••••• ₸" : money(u.wallet_balance)) +
    "</b>" +
    btn("mask", icon("eye"), "", "Balance") +
    "</div></div>" +
    bar(
      '<span class="name">' + esc(u.display) + "</span>",
      btn("go:card", '<span class="num">•• ' + (u.last4 || "9012") + "</span>"),
    ) +
    "</div>"
  );
}
const status = (s) =>
  ({
    BLOCKED: t("Заблокировано", "Blocked", "Бұғатталды"),
    REVERSED: t("Возврат", "Reversed", "Қайтарылды"),
    COMPLETED: t("Выполнено", "Completed", "Орындалды"),
    pending: t("На проверке", "Pending review", "Тексерілуде"),
    approved: t(
      "Одобрено · повторите перевод",
      "Approved · repeat transfer",
      "Мақұлданды · қайта жіберіңіз",
    ),
    declined: t("Отклонено", "Declined", "Қабылданбады"),
  })[s] || esc(s);
const historyTitle = (k) =>
  k === "transfers"
    ? t("История переводов", "Transfer history", "Аударымдар тарихы")
    : t("История платежей", "Payment history", "Төлемдер тарихы");
function historyButton(k) {
  return line("history", historyTitle(k), "", icon("next"), "go:" + k);
}
function historyPath() {
  return ["history", "transfers", "payments"].includes(page)
    ? "me?history=all"
    : "me";
}
function ledger(limit = Infinity, filter = "history") {
  return (
    u.history
      .slice(0, limit)
      .map((v, i) => {
        if (
          filter === "transfers" &&
          !["INTERNAL", "INTERBANK"].includes(v.channel)
        )
          return "";
        if (filter === "payments" && !["BILL", "MERCHANT"].includes(v.channel))
          return "";
        let inc = v.type === "CREDIT",
          ok = v.status === "COMPLETED";
        return line(
          inc ? "get" : "send",
          esc(nameOf(v.counterparty)),
          date(v.timestamp) + " · " + status(v.status),
          '<b class="' +
            (ok ? (inc ? "plus" : "") : "mut") +
            '">' +
            (ok ? (inc ? "+" : "−") : "") +
            money(v.amount + (!inc ? v.fee : 0)) +
            "</b>",
          "tx:" + i,
        );
      })
      .join("") || empty()
  );
}
function chart() {
  let v = u.history.filter(
      (x) =>
        x.type === "DEBIT" && x.status === "COMPLETED" && x.channel !== "VAULT",
    ),
    g = {},
    sum = 0,
    colors = ["#99173e", "#cf9665", "#846c9b", "#568783", "#a8a1ab"];
  for (let x of v) {
    let k = x.category || "Other";
    g[k] = (g[k] || 0) + x.amount + x.fee;
    sum += x.amount + x.fee;
  }
  let groups = Object.entries(g).sort((a, b) => b[1] - a[1]),
    p = 0,
    stops = groups.map(([k, n], i) => {
      let a = p;
      p += (n * 100) / sum;
      return colors[i % 5] + " " + a + "% " + p + "%";
    }),
    cat = {
      Shopping: t("Покупки", "Shopping", "Сауда"),
      Food: t("Еда", "Food", "Тамақ"),
      Travel: t("Поездки", "Travel", "Саяхат"),
      Transfer: labels().send,
      Bills: labels().pay,
    };
  return box(
    t("Расходы", "Expenses", "Шығындар"),
    '<div class="row"><div class="ring" style="background:conic-gradient(' +
      (stops.join(",") || "var(--line),var(--line)") +
      ')"><div><b>' +
      v.length +
      "</b><small>" +
      t("операций", "operations", "операция") +
      '</small></div></div><div class="grow"><h2>' +
      money(sum) +
      "</h2>" +
      groups
        .map(([k, n], i) =>
          bar(
            '<small><b style="color:' +
              colors[i % 5] +
              '">●</b> ' +
              (cat[k] || esc(k)) +
              "</small>",
            "<small>" + Math.round((n * 100) / sum) + "%</small>",
          ),
        )
        .join("") +
      "</div></div>",
    btn("go:chart", icon("next"), "link", "Analytics"),
  );
}
const itemName = (k) =>
  ({
    train: t(
      "Билет Алматы → Астана",
      "Almaty → Astana ticket",
      "Алматы → Астана билеті",
    ),
    basket: t("Продуктовая корзина", "Groceries", "Азық-түлік себеті"),
    lunch: t("Студенческий обед", "Student lunch", "Студенттік түскі ас"),
    meal: t("Семейный ужин", "Family dinner", "Отбасылық кешкі ас"),
  })[k];
const cashback = () => t("Кешбэк", "Cashback", "Кешбэк"),
  saveLabel = () => t("Ваша выгода", "You save", "Үнеміңіз");
function breakdown(o, bonus = 0) {
  const cost = o.net - o.cashback - bonus;
  return stack(
    line(
      "club",
      itemName(o.key),
      esc(o.merchant),
      "<s>" + money(o.base) + "</s>",
    ),
    bar(
      t("Скидка", "Discount", "Жеңілдік") + " " + o.discount + "%",
      "−" + money(o.saved / 100),
    ),
    bar(t("Списание", "Charge", "Төлем"), "<b>" + money(o.net / 100) + "</b>"),
    bar(
      cashback() + " " + o.rate + "%",
      '<b class="plus">+' + money(o.cashback / 100) + "</b>",
    ),
    ...(bonus
      ? [bar("R³ Friends", '<b class="plus">+' + money(bonus / 100) + "</b>")]
      : []),
    bar(
      t("Итого с возвратом", "Net cost", "Кешбэктен кейін"),
      "<h2>" + money(cost / 100) + "</h2>",
    ),
  );
}
function clubView() {
  const c = u.club;
  return grid(
    stack(
      '<div class="card">' +
        waves +
        bar(brand, "R³ CLUB") +
        "<div><small>" +
        saveLabel() +
        " · " +
        t(
          "скидки и кешбэк",
          "discounts and cashback",
          "жеңілдіктер мен кешбэк",
        ) +
        "</small><b>" +
        money(c.saving) +
        "</b></div><small>" +
        t(
          "Остаток лимита кешбэка на месяц",
          "Monthly cashback remaining",
          "Айлық кешбэк қалдығы",
        ) +
        " · " +
        money(c.left) +
        "</small></div>",
      box(
        t("Предложения", "Offers", "Ұсыныстар"),
        c.offers
          .map((o) =>
            line(
              o.key === "train" ? "send" : "club",
              itemName(o.key),
              esc(o.merchant) +
                " · −" +
                o.discount +
                "% · " +
                cashback() +
                " " +
                o.rate +
                "%",
              "<div><b>" +
                money(o.net / 100) +
                '</b><small class="plus">+' +
                money(o.cashback / 100) +
                "</small></div>",
              "offer:" + o.key,
            ),
          )
          .join("") +
          "<small>" +
          t(
            "Учебные покупки. Реальных билетов и заказов нет.",
            "Demo only. No actual orders or tickets.",
            "Демо. Нақты тапсырыс пен билет жоқ.",
          ) +
          "</small>",
      ),
    ),
    stack(
      box(
        "R³ Friends",
        stack(
          "<p>" +
            t(
              "Друг вводит ваш код до первой покупки в клубе. За первую покупку от 5 000 ₸ после скидки вы оба получите по 500 ₸.",
              "A friend enters your code before their first Club purchase. You both get 500 ₸ after their first purchase of at least 5,000 ₸ after discount.",
              "Досыңыз алғашқы сатып алудан бұрын кодыңызды енгізеді. Жеңілдіктен кейінгі алғашқы 5 000 ₸ немесе одан жоғары төлем үшін екеуіңіз де 500 ₸ аласыздар.",
            ) +
            "</p>",
          bar(
            t("Ваш код", "Your code", "Кодыңыз"),
            '<h2 class="red">' + esc(c.code) + "</h2>",
          ),
          bar(
            t("Друзей с покупкой", "Qualified friends", "Сатып алған достар"),
            "<b>" + c.referrals + "</b>",
          ),
          bar(
            t("Всего бонусов", "Total bonuses", "Жалпы бонус"),
            '<b class="plus">' + money(c.earned) + "</b>",
          ),
          c.eligible
            ? form(
                "invite",
                input(
                  "code",
                  t("Код друга", "Friend’s code", "Дос коды"),
                  "text",
                  "R3-00001",
                ),
                t("Применить", "Apply", "Қолдану"),
              )
            : c.sponsor
              ? "<small>✓ " + esc(c.sponsor) + "</small>"
              : "",
          "<small>" +
            t(
              "При отмене покупки кешбэк и бонусы возвращаются банку.",
              "Refunds also reverse cashback and bonuses.",
              "Төлем қайтарылғанда кешбэк пен бонустар банкке қайтарылады.",
            ) +
            "</small>",
        ),
      ),
    ),
  );
}

function accountLabel(k) {
  return {
    active: t("Счёт активен", "Active account", "Шот белсенді"),
    blocked: t("Счёт заблокирован", "Account blocked", "Шот бұғатталған"),
    arrest: t(
      "На счёт наложен арест",
      "Account under seizure",
      "Шотқа тыйым салынды",
    ),
    review: t("Счёт на проверке", "Account under review", "Шот тексерілуде"),
  }[k];
}
function accountBanner() {
  const k = u.account_status;
  if (k === "active") return "";
  const detail = t(
    "Платежи и переводы временно недоступны. Баланс и история доступны для просмотра.",
    "Payments and transfers are paused. You can still view your balance and history.",
    "Төлемдер мен аударымдар уақытша қолжетімсіз. Баланс пен тарихты көре аласыз.",
  );
  return (
    '<section class="restriction ' +
    k +
    '" role="status">' +
    ico(k === "review" ? "history" : "shield") +
    '<div class="grow"><h3>' +
    accountLabel(k) +
    "</h3><small>" +
    detail +
    "</small></div>" +
    btn("go:history", labels().history + icon("next"), "link") +
    "</section>"
  );
}
function home() {
  let l = labels(),
    actions =
      '<div class="actions">' +
      ["send", "plus", "pay", "card"]
        .map((k) => btn("go:" + k, ico(k) + l[k]))
        .join("") +
      "</div>",
    hist = box(
      l.history,
      ledger(5),
      btn("go:history", t("Все", "All", "Барлығы") + icon("next"), "link"),
    ),
    quick = box(
      t("Быстрый перевод", "Quick transfer", "Жылдам аударым"),
      Object.keys(people)
        .filter((k) => k !== u.username)
        .map((k) =>
          btn(
            "quick:" + k,
            '<span class="avatar">' +
              initials(k) +
              '</span><div class="grow">' +
              people[k] +
              "<small>@" +
              k +
              "</small></div>" +
              icon("send"),
            "line",
          ),
        )
        .join(""),
    ),
    shield = box(
      "",
      line(
        "shield",
        "R³ Shield",
        u.reviews.length
          ? status(u.reviews[0].status)
          : t(
              "Контроль переводов",
              "Transfer monitoring",
              "Аударымдарды бақылау",
            ),
        icon("next"),
        "go:shield",
      ),
    );
  return stack(
    bar(
      "<div><small>R³ BANK &nbsp; / &nbsp; DEMO</small><h1>" +
        esc(u.display) +
        "</h1></div>",
      btn(
        "go:user",
        '<span class="avatar">' + esc(initials(u.username)) + "</span>",
        "link",
      ),
    ),
    ...[accountBanner()].filter(Boolean),
    ...(u.family || []).map(familyCard),
    grid(
      stack(card(), actions, easy ? "" : hist),
      stack(
        quick,
        box(
          "",
          line(
            "club",
            "R³ Club",
            cashback() + " 3–6% · " + saveLabel() + " " + money(u.club.saving),
            icon("next"),
            "go:club",
          ),
        ),
        easy ? hist : chart(),
        shield,
      ),
    ),
  );
}
let alerts = [],
  preset = "",
  external = false;
function reason(f) {
  let rules = [
    ["первый", "New recipient", "Жаңа алушы"],
    ["крупная", "Large transfer", "Ірі аударым"],
    ["списывается", "Near-total withdrawal", "Баланс түгелге жуық жұмсалады"],
    ["за пределы", "External bank", "Басқа банк"],
    ["ночная", "Repeated night transfers", "Түнгі аударымдар"],
    ["перевода за", "Frequent transfers", "Жиі аударымдар"],
    ["обычной", "Unusual amount", "Әдеттен тыс сома"],
    ["поступления", "Rapid withdrawal", "Жылдам шығару"],
    ["стоп-листе", "Stop list", "Тоқтату тізімі"],
    ["жалоба", "Reported account", "Шағым түскен шот"],
    ["игрового", "Gaming service", "Ойын қызметі"],
  ];
  let a = rules.find((x) => f.includes(x[0]));
  return !a || lang === "ru"
    ? f
    : t(f, a[1], a[2]) + " " + (f.match(/\(\+\d+\)/)?.[0] || "");
}
function shieldPage() {
  let l = labels();
  return stack(
    box(
      "R³ Shield",
      line(
        "shield",
        t("Дневной лимит", "Daily limit", "Күндік лимит"),
        money(u.card.daily_limit),
        icon("next"),
        "go:card",
      ) +
        (u.until
          ? line(
              "card",
              "PIN · " + date(u.until),
              t(
                "После паузы откройте карту и подтвердите PIN",
                "After timeout open Card and verify PIN",
                "Үзілістен кейін картада PIN растаңыз",
              ),
              icon("next"),
              "go:card",
            )
          : "") +
        u.reviews
          .map((r) =>
            line(
              "history",
              status(r.status),
              esc(r.target) + " · " + money(r.amount) + " · " + date(r.until),
            ),
          )
          .join(""),
    ),
    box(
      l.bell,
      alerts
        .slice(0, 6)
        .map((a) => line("bell", esc(a.title), esc(a.message)))
        .join("") || empty(),
    ),
  );
}
function managerInbox() {
  const unread = admin.alerts.filter((v) => !v.seen);
  const title = t(
    "Подозрительная активность",
    "Suspicious activity",
    "Күдікті әрекеттер",
  );
  return box(
    title + ' <span class="pill">' + admin.unread + "</span>",
    '<div class="feed" aria-live="polite">' +
      (admin.alerts
        .map((a) => {
          const detail = esc(a.reason.split("; ").map(reason).join(" · "));
          const state = a.kind === "HOLD" ? status("pending") : status(a.kind);
          return (
            '<article class="notice ' +
            (a.seen ? "" : "new") +
            '">' +
            bar(
              "<b>" + esc(nameOf(a.name)) + " · @" + esc(a.name) + "</b>",
              '<b class="red">' + a.score + " / 100</b>",
            ) +
            bar(
              "<span>" + esc(a.name) + " → " + esc(a.target) + "</span>",
              "<b>" + money(a.amount) + "</b>",
            ) +
            "<small>" +
            detail +
            "</small><small>" +
            state +
            " · " +
            date(a.at) +
            " · " +
            esc(a.ref) +
            "</small>" +
            (a.seen
              ? ""
              : btn(
                  "seen:" + a.id,
                  t("Прочитано", "Mark read", "Оқылды"),
                  "link",
                )) +
            "</article>"
          );
        })
        .join("") || empty()) +
      "</div>",
    unread.length
      ? btn(
          "seen:all",
          t(
            "Прочитать все на экране",
            "Mark displayed as read",
            "Көрсетілгендерді оқу",
          ),
          "link",
        )
      : "",
  );
}
function managerPage() {
  let l = labels(),
    refresh = btn(
      "go:manager",
      "↻ " + t("Обновить", "Refresh", "Жаңарту"),
      "link",
    );
  if (!manager || !admin)
    return box(
      "R³ Admin",
      form(
        "manager",
        input(
          "key",
          t("Ключ из терминала", "Key from terminal", "Терминалдағы кілт") +
            " · R3 ADMIN",
          "password",
        ),
        next(),
      ) + btn("go:home", "‹ " + l.home, "link"),
    );
  let options = {
    clear: t("Без отметки", "Clear", "Белгісіз"),
    report: t("Жалоба", "Reported", "Шағым"),
    gaming: t("Игровой сервис", "Gaming", "Ойын қызметі"),
    deny: t("Стоп-лист", "Stop list", "Тоқтату тізімі"),
  };
  return stack(
    bar(
      refresh,
      '<a class="link" href="/patterns">Design Patterns ↗</a>',
      btn("endadmin", t("Выйти из панели", "Leave admin", "Басқарудан шығу")),
    ),
    box(
      "",
      line(
        "bank",
        t("Общий резерв банка", "Bank reserve", "Банктің ортақ резерві"),
        t(
          "Выберите клиента ниже для распределения средств",
          "Select an account below to manage funds",
          "Қаражат бөлу үшін клиентті таңдаңыз",
        ),
        '<b class="red reserve">' + money(admin.reserve) + "</b>",
      ),
    ),
    managerInbox(),
    box(
      t("Заявки · 15 минут", "Reviews · 15 min", "Өтінімдер · 15 минут"),
      admin.reviews
        .filter((r) => r.status === "pending")
        .map((r) =>
          stack(
            line(
              "shield",
              esc(r.name + " → " + r.target) + " · " + money(r.amount),
              esc(r.details.split(" · ").map(reason).join(" · ")) +
                " · " +
                date(r.until),
              "<b>" + r.score + "/100</b>",
            ),
            bar(
              btn(
                "approved:" + r.id,
                t("Одобрить", "Approve", "Мақұлдау"),
                "primary",
              ),
              btn("declined:" + r.id, t("Отклонить", "Reject", "Бас тарту")),
            ),
            "<hr>",
          ),
        )
        .join("") || empty(),
    ),
    grid(
      box(
        t("Счета · демо", "Demo accounts", "Демо шоттар"),
        admin.users
          .map((v) =>
            line(
              "user",
              esc(nameOf(v.name)),
              money(v.balance) +
                " · " +
                accountLabel(v.account_status) +
                (v.paused ? " · PIN ⏱" : "") +
                " · " +
                options[v.watch],
              icon("next"),
              "account:" + v.id,
            ),
          )
          .join(""),
      ),
      stack(
        box(
          l.history,
          admin.tx
            .slice(0, 15)
            .map((v) =>
              line(
                "",
                esc(v.name + " → " + v.target),
                status(v.status) +
                  " · " +
                  (v.score || 0) +
                  "/100 " +
                  esc((v.flags || "").split("; ").map(reason).join(" · ")),
                "<b>" + money(v.amount) + "</b>",
              ),
            )
            .join(""),
        ),
        box(
          t("Журнал", "Audit", "Журнал"),
          admin.events
            .slice(0, 15)
            .map((v) =>
              line(
                "",
                esc(v.name + " · " + v.event),
                date(v.time) + " · " + esc(v.detail),
              ),
            )
            .join(""),
        ),
      ),
    ),
  );
}
function content() {
  let l = labels(),
    target = t("Логин или +7", "Username or +7", "Логин немесе +7"),
    cards = stack(
      card(),
      box(
        "",
        bar(
          btn("reveal", t("Реквизиты", "Details", "Деректер")),
          btn(
            "freeze",
            u.card.frozen
              ? t("Разморозить", "Unfreeze", "Бұғаттан шығару")
              : t("Заморозить", "Freeze", "Бұғаттау"),
          ),
        ),
      ),
    );
  switch (page) {
    case "club":
      return clubView();
    case "send":
      return grid(
        box(
          l.send,
          form(
            external ? "external" : "send",
            (external
              ? select("bank", t("Банк", "Bank", "Банк"), {
                  ALATAU: "Alatau Demo",
                  STEPPE: "Steppe Demo",
                }) +
                input("iban", "IBAN", "text", "KZ12 3456 7890 1234 5678") +
                input("holder", t("Получатель", "Recipient", "Алушы")) +
                select("speed", t("Тариф", "Speed", "Тариф"), {
                  standard: "0.3% · min 50 ₸",
                  instant: "1% · min 150 ₸",
                })
              : input(
                  "to",
                  target,
                  "text",
                  "radmir",
                  'value="' + esc(preset) + '"',
                )) + amount(),
            next(),
          ),
          btn(
            "external",
            external
              ? "R³ Bank"
              : t("В другой банк", "Other bank", "Басқа банк"),
            "link",
          ),
        ),
        stack(
          box(
            "",
            line("card", l.card, money(u.wallet_balance)) +
              historyButton("transfers"),
            Object.keys(people)
              .filter((k) => k !== u.username)
              .map((k) =>
                line("user", people[k], "@" + k, icon("send"), "quick:" + k),
              )
              .join(""),
          ),

          u.reviews.length ? shieldPage() : "",
        ),
      );
    case "pay":
      return box(
        l.pay,
        form(
          "bill",
          select("category", t("Услуга", "Service", "Қызмет"), {
            mobile: t("Связь", "Mobile", "Байланыс"),
            electricity: t("Электричество", "Electricity", "Электр қуаты"),
            broadband: "Internet",
            fastag: t("Платные дороги", "Tolls", "Ақылы жолдар"),
          }) +
            input(
              "consumer_id",
              t("Лицевой счёт", "Account number", "Дербес шот"),
            ),
          next(),
        ) +
          historyButton("payments") +
          historyButton("transfers"),
      );
    case "card":
      return grid(
        cards,
        box(
          "R³ Shield",
          form(
            "limit",
            input(
              "limit",
              t("Дневной лимит", "Daily limit", "Күндік лимит") + " ₸",
              "number",
              "",
              'min="5000" max="10000000" value="' + u.card.daily_limit + '"',
            ),
            confirmText(),
          ) +
            onlineSettings() +
            line(
              "shield",
              "PIN · 3 → 10 min",
              t(
                "Ещё одна ошибка после паузы — блокировка счёта",
                "One more error after timeout locks the account",
                "Үзілістен кейінгі қате шотты бұғаттайды",
              ),
            ),
        ),
      );
    case "plus":
      return box(
        l.plus,
        form(
          "deposit",
          line("bank", esc(u.card.primary_bank), money(u.bank_balance)) +
            amount(),
          confirmText(),
        ),
      );
    case "save":
      return stack(
        ...u.vaults.map((v) =>
          box(
            esc(v.name),
            bar(money(v.balance), money(v.target)) +
              '<div class="track"><i style="width:' +
              v.progress_pct +
              '%"></i></div>' +
              bar(
                btn("deposit:" + v.id, l.plus),
                btn("withdraw:" + v.id, t("Снять", "Withdraw", "Шешу")),
              ),
          ),
        ),
        u.vaults.length ? "" : empty(),
      );
    case "transfers":
    case "payments":
    case "history":
      return box(
        page === "history" ? l.history : historyTitle(page),
        '<div class="history-tabs">' +
          ["history", "transfers", "payments"]
            .map((k) =>
              btn(
                "go:" + k,
                k === "history"
                  ? t("Все", "All", "Барлығы")
                  : k === "transfers"
                    ? l.send
                    : l.pay,
                page === k ? "primary" : "link",
              ),
            )
            .join("") +
          "</div>" +
          ledger(Infinity, page),
        page === "history"
          ? ""
          : btn(
              page === "transfers" ? "go:send" : "go:pay",
              t("Назад", "Back", "Артқа"),
              "link",
            ),
      );
    case "chart":
      return grid(
        chart(),
        box(
          t("Итоги", "Summary", "Қорытынды"),
          line(
            "get",
            t("Поступления", "Incoming", "Кіріс"),
            money(u.stats.in),
          ) +
            line(
              "send",
              t("Расходы", "Expenses", "Шығындар"),
              money(u.stats.out),
            ) +
            line("save", l.save, money(u.vaults_total)),
        ),
      );
    case "shield":
      return shieldPage();
    case "bell":
      return box(
        l.bell,
        alerts
          .map((a) =>
            line(
              "bell",
              esc(a.title),
              date(a.timestamp) + " · " + esc(a.message),
            ),
          )
          .join("") || empty(),
        btn("read", "✓ " + t("Прочитано", "Read", "Оқылды"), "link"),
      );
    case "user":
      return box(
        l.user,
        line("user", esc(u.display), esc(u.email) + " · " + esc(u.phone)) +
          line("card", l.card, "", icon("next"), "go:card") +
          btn("exit", icon("exit") + t("Выйти", "Sign out", "Шығу"), "link"),
      );
    default:
      return home();
  }
}
function render() {
  document.documentElement.lang = lang;
  document.body.className = [
    dark ? "dark" : "",
    folded ? "fold" : "",
    easy ? "easy" : "",
  ].join(" ");
  if (page === "manager") {
    if (u) shell(managerPage());
    else
      root.innerHTML =
        bar(brand, tools()).replace('class="bar"', 'class="top bar"') +
        '<div class="wrap" style="padding:15px">' +
        managerPage() +
        "</div>";
    return;
  }
  if (!u && liveMode && !token) return location.replace("/join");
  if (!u) return auth(page === "register");
  if (
    u.account_status !== "active" &&
    ["plus", "pay", "send", "card", "save", "club"].includes(page)
  ) {
    shell(stack(accountBanner(), btn("go:home", labels().home, "primary")));
    return;
  }
  shell(content());
}
async function load() {
  if (page === "manager" && manager) {
    try {
      admin = await api("manager");
    } catch {
      manager = "";
      admin = null;
    }
  }
  if (token && page !== "manager") {
    u = (await api(historyPath())).data;
    if (["bell", "shield", "send"].includes(page))
      alerts = (await api("notifications")).notifications;
  }
  render();
}
async function go(k) {
  pop.close();
  page = k;
  historyReplace(k);
  await load();
  window.scrollTo(0, 0);
}
function historyReplace(k) {
  window.history.replaceState(null, "", "#" + k);
}
function error(e) {
  if (e.need_pin && pop.open && !$("dialog input[name=pin]"))
    $("dialog form button").insertAdjacentHTML("beforebegin", pin());

  if (e.device) {
    modal(
      t("Новый браузер", "New browser", "Жаңа браузер"),
      form(
        "device",
        input(
          "device_code",
          t("Код из терминала", "Terminal code", "Терминал коды") +
            " · R3 DEVICE · 3 min",
          "text",
          "000000",
          'inputmode="numeric" pattern="[0-9]{6}"',
        ),
        confirmText(),
      ),
    );
    $("#err").textContent = e.msg;
    return;
  }
  if (e.op_status) {
    modal(
      status(
        e.op_status === "HOLD"
          ? "pending"
          : e.op_status === "REJECTED"
            ? "declined"
            : "BLOCKED",
      ),
      stack(
        t("Деньги не списаны.", "No funds were debited.", "Ақша алынған жоқ."),
        btn("go:shield", "R³ Shield", "primary"),
      ),
    );
    return;
  }
  if (!manager && page === "manager") render();
  let m = e.msg || String(e);
  const errs = [
    [
      "Неверный логин",
      "Invalid username or password",
      "Логин немесе құпиясөз қате",
    ],
    ["Неверный код устройства", "Incorrect device code", "Құрылғы коды қате"],
    ["Три ошибки", "PIN locked for 10 minutes", "PIN 10 минутқа бұғатталды"],
    [
      "Повторная ошибка",
      "Locked. Contact the manager",
      "Бұғатталды. Менеджерге жүгініңіз",
    ],
    ["Неверный PIN", "Incorrect PIN", "PIN қате"],
    [
      "Счёт заблокирован",
      "Account locked. Contact the manager",
      "Шот бұғатталды. Менеджерге жүгініңіз",
    ],
    ["Недостаточно", "Insufficient funds", "Қаражат жеткіліксіз"],
    ["Не найден", "Not found", "Табылмады"],
    ["Получатель не найден", "Recipient not found", "Алушы табылмады"],
    ["PIN временно", "PIN temporarily locked", "PIN уақытша бұғатталды"],
    [
      "Подтвердите PIN",
      "Verify PIN in Card after timeout",
      "Үзілістен кейін картада PIN растаңыз",
    ],
    ["Карта заморожена", "Card frozen", "Карта бұғатталған"],
    ["Нельзя перевести", "Choose another recipient", "Басқа алушыны таңдаңыз"],
    ["Неверный код", "Invalid code", "Код қате"],
  ];
  const translated = errs.find((x) => m.startsWith(x[0]));
  if (translated) m = t(m, translated[1], translated[2]);
  let el = pop.open ? $("#err") : $("form .warn");
  if (el) el.textContent = m;
  else notify(m);
}
function onlineSettings() {
  const { online_limit: cap, online_spent: spent } = u.card;
  return (
    '<div class="online-cap"><h3>' +
    t("Покупки в интернете", "Online purchases", "Интернеттегі сатып алулар") +
    "</h3>" +
    line(
      "card",
      cap === null
        ? t("Без отдельного лимита", "No separate limit", "Жеке лимит жоқ")
        : t("Осталось сегодня", "Available today", "Бүгін қалды") +
            " · " +
            money(Math.max(0, cap - spent)),
      t("Потрачено", "Spent", "Жұмсалды") + " · " + money(spent),
    ) +
    form(
      "online",
      input(
        "limit",
        t("Лимит на сутки · ₸", "Daily limit · ₸", "Тәуліктік лимит · ₸"),
        "number",
        "0 – 10 000 000",
        'min="0" max="10000000" step="1" value="' + (cap ?? "") + '"',
      ) +
        "<small>" +
        t(
          "0 ₸ запрещает покупки. Лимит обновляется в полночь по времени Казахстана.",
          "Set 0 to block purchases. Resets at midnight in Kazakhstan.",
          "0 ₸ сатып алуды бұғаттайды. Лимит Қазақстан уақытымен түн ортасында жаңарады.",
        ) +
        "</small>",
      t("Сохранить лимит", "Save limit", "Лимитті сақтау"),
    ) +
    (cap === null
      ? ""
      : btn(
          "uncap",
          t("Снять лимит", "Remove limit", "Лимитті алып тастау"),
          "link",
        )) +
    "</div>"
  );
}
async function saveOnline(limit) {
  await api("card/online-limit", { limit });
  await load();
  modal(
    t("Лимит обновлён", "Limit updated", "Лимит жаңартылды"),
    btn("close", "OK", "primary"),
  );
}
async function done(r) {
  pop.close();
  await go("home");
  modal(
    t("Готово", "Done", "Дайын"),
    stack(esc(r.txn_id || "✓"), btn("close", "OK", "primary")),
  );
}
const familyTitle = () =>
  t("Близкий рядом", "Trusted contact", "Жақының жаныңда");
function familyCard(c) {
  const info = esc(c.owner) + " → " + esc(c.target) + " · " + money(c.amount);
  const msg =
    c.state === "stop"
      ? t(
          "Стоп. Перезвоните лично. Пауза до ",
          "Stop. Call back independently. Paused until ",
          "Тоқтаңыз. Өзіңіз қоңырау шалыңыз. Үзіліс ",
        ) + date(c.until)
      : c.state === "talked"
        ? t(
            "Разговор подтверждён. Деньги не списаны.",
            "Call confirmed. No money moved.",
            "Сөйлесу расталды. Ақша алынған жоқ.",
          )
        : c.mine
          ? t("Ждём ответа от ", "Waiting for ", "Жауап күтеміз: ") +
            esc(c.helper) +
            " · " +
            date(c.until)
          : t(
              "Перезвоните отправителю по знакомому номеру. Не просите PIN или коды.",
              "Call the sender on a known number. Never ask for codes.",
              "Жіберушіге таныс нөмірмен қоңырау шалыңыз. Код сұрамаңыз.",
            );
  return box(
    familyTitle(),
    stack(
      line("shield", info, msg),
      !c.mine && c.state === "waiting"
        ? bar(
            btn(
              "stop:" + c.id,
              t("Стоп, не отправляй", "Stop, don’t send", "Тоқта, жіберме"),
              "primary",
            ),
            btn("talked:" + c.id, t("Поговорили", "We spoke", "Сөйлестік")),
          )
        : "",
    ),
  );
}
async function otp(data) {
  let r = await api("request_pay_otp", data);
  pending = {
    to: r.receiver,
    amount: r.amount,
    targetId: r.target_id,
    tiyn: r.amount_tiyn,
  };
  modal(
    confirmText(),
    form(
      "otp",
      line("send", esc(nameOf(r.receiver)), money(r.amount)) +
        pin() +
        input(
          "otp",
          "Demo OTP · " + r.demo_otp,
          "text",
          "",
          'inputmode="numeric"',
        ),
      confirmText(),
    ),
  );
  pop.insertAdjacentHTML(
    "beforeend",
    btn(
      "family",
      icon("shield") +
        t(
          "Меня торопят · спросить близкого",
          "Under pressure? Ask someone",
          "Асықтырып жатыр · жақыннан сұрау",
        ),
      "link",
    ),
  );
}
async function submit(id, b) {
  let r;
  if (["register", "login", "device"].includes(id)) {
    if (id !== "device") loginData = b;
    r = await api(id === "register" ? "register" : "login", {
      ...loginData,
      ...b,
    });
    loginData = null;
    SS.rubyToken = token = r.access_token;
    u = r.user;
    await go("home");
    return;
  }
  if (id === "manager") {
    manager = SS.rubyManager = (await api("manager/login", b)).token;
    return go("manager");
  }
  if (id === "invite") {
    await api("club/invite", b);
    await go("club");
    notify("✓ R³ Friends");
    return;
  }
  if (id === "purchase") {
    r = await api("club/buy", { ...b, ...pending });
    await go("club");
    return modal(
      t("Оплачено", "Paid", "Төленді"),
      stack(
        breakdown(r.offer, r.bonus),
        esc(r.txn_id),
        btn("close", "OK", "primary"),
      ),
    );
  }
  if (id === "reserve") {
    admin = await api("manager", {
      op: b.direction,
      id: Number(b.id),
      amount: b.amount,
    });
    pop.close();
    render();
    notify(t("Резерв обновлён", "Reserve updated", "Резерв жаңартылды"));
    return;
  }
  if (id === "watch") return change(b.op, Number(b.id));
  if (id === "send") return otp(b);
  if (id === "otp") return done(await api("confirm_pay", { ...pending, ...b }));
  if (id === "external") {
    r = (await api("interbank/preview", b)).preview;
    pending = b;
    return modal(
      confirmText(),
      form(
        "wire",
        line(
          "send",
          esc(r.counterparty),
          money(r.amount) + " + " + money(r.fee),
        ) + pin(),
        confirmText(),
      ),
    );
  }
  if (id === "wire")
    return done(await api("interbank/transfer", { ...pending, ...b }));
  if (id === "bill") {
    pending = (await api("bills/fetch", b)).bill;
    return modal(
      labels().pay,
      form(
        "billpay",
        line("pay", esc(pending.operator), money(pending.amount)) + pin(),
        confirmText(),
      ),
    );
  }
  if (id === "online") return saveOnline(b.limit);
  if (id === "billpay")
    return done(await api("bills/pay", { ...pending, mpin: b.pin }));
  if (id === "reveal") {
    r = await api("card/reveal", b);
    return modal(
      labels().card,
      stack(
        esc(u.display),
        "<h2>" + esc(r.pan) + "</h2>",
        esc(r.expiry) + " · CVV " + esc(r.cvv),
      ),
    );
  }
  if (id === "vault")
    return done(
      await api("vaults/" + pending.action, { vault_id: pending.id, ...b }),
    );
  return done(await api({ deposit: "deposit", limit: "card/limit" }[id], b));
}
async function change(op, id) {
  if (
    ["lock", "review", "arrest", "unlock"].includes(op) &&
    !confirm(
      t(
        "Подтвердить изменение статуса счёта?",
        "Change account status?",
        "Шот күйін өзгерту керек пе?",
      ),
    )
  )
    return;
  admin = await api("manager", { op, id });
  pop.close();
  render();
}
async function act(k, i) {
  let l = labels();
  switch (k) {
    case "menu":
      if (innerWidth <= 780) document.body.classList.toggle("open");
      else {
        folded = !folded;
        LS.rubyFold = +folded;
        render();
      }
      return;
    case "dark":
      dark = !dark;
      LS.rubyDark = +dark;
      document.body.classList.toggle("dark", dark);
      $(".tools").outerHTML = tools();
      return;
    case "easy":
      easy = !easy;
      LS.rubyEasy = +easy;
      if (u && page !== "manager") return go("home");
      return render();
    case "close":
      return pop.close();
    case "mask":
      masked = !masked;
      return render();
    case "offer": {
      let o = u.club.offers.find((x) => x.key === i);
      pending = {
        key: i,
        nonce: Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-"),
      };
      return modal(
        "R³ Club",
        form(
          "purchase",
          breakdown(o) + pin(),
          t("Оплатить", "Pay", "Төлеу") + " " + money(o.net / 100),
        ),
      );
    }
    case "family":
      return modal(
        familyTitle(),
        stack(
          t(
            "Код перевода будет отменён. Выбранный человек увидит сумму и получателя. Переводы этому получателю приостановятся до ответа или на 10 минут.",
            "This cancels the code and shares the amount and recipient. Transfers to this recipient pause for up to ten minutes pending a reply.",
            "Код жойылады. Жақыныңыз сома мен алушыны көреді. Жауап келгенше немесе 10 минутқа дейін аударым тоқтайды.",
          ),
          ...Object.keys(people)
            .filter((x) => x !== pending.to && x !== u.username)
            .map((x) => btn("ask:" + x, esc(people[x]), "primary")),
        ),
      );
    case "ask":
      await api("family", {
        helper: i,
        target: pending.targetId,
        amount: pending.tiyn,
      });
      pending = null;
      return go("home");
    case "talked":
    case "stop":
      await api("family", { id: Number(i), answer: k });
      return go("home");
    case "demo":
      return submit("login", { username: i, password: "DemoR3@123" });
    case "login":
    case "register":
      return go(k);
    case "uncap":
      return saveOnline(null);
    case "go":
      external = false;
      preset = "";
      return go(i);
    case "endadmin":
      await api("manager/logout", {});
      manager = "";
      admin = null;
      SS.removeItem("rubyManager");
      return go("home");
    case "exit":
      return logout();
    case "external":
      external = !external;
      return render();
    case "quick":
      external = false;
      preset = i;
      return go("send");
    case "reveal":
      return modal(l.card, form("reveal", pin(), confirmText()));
    case "freeze":
      await api("card/freeze", {});
      return load();
    case "read":
      await api("notifications/read", {});
      return load();
    case "withdraw":
    case "deposit":
      pending = { action: k, id: i };
      return modal(l.save, form("vault", amount(), confirmText()));
    case "tx": {
      let v = u.history[i];
      return modal(
        status(v.status),
        stack(
          line(
            "history",
            esc(nameOf(v.counterparty)),
            money(v.amount) + " · " + date(v.timestamp),
          ),
          esc(v.txn_id),
          v.can_reverse
            ? btn(
                "reverse:" + v.txn_id,
                t("Отменить перевод", "Reverse transfer", "Аударымды қайтару"),
                "primary",
              )
            : "",
        ),
      );
    }
    case "reverse":
      return done(
        await api("transactions/" + encodeURIComponent(i) + "/reverse", {}),
      );
    case "seen": {
      const ids =
        i === "all"
          ? admin.alerts.filter((a) => !a.seen).map((a) => a.id)
          : [Number(i)];
      admin = await api("manager", { op: "seen", ids });
      render();
      return;
    }
    case "approved":
    case "declined":
    case "review":
    case "arrest":
    case "lock":
    case "unlock":
      return change(k, Number(i));
    case "reserve": {
      const v = admin.users.find((x) => x.id == i);
      return modal(
        esc(nameOf(v.name)),
        form(
          "reserve",
          line(
            "bank",
            t("Резерв банка", "Bank reserve", "Банк резерві"),
            money(admin.reserve),
          ) +
            line(
              "card",
              t("Банковский счёт", "Bank account", "Банк шоты"),
              money(v.bank),
            ) +
            '<input type="hidden" name="id" value="' +
            i +
            '">' +
            select("direction", t("Направление", "Direction", "Бағыт"), {
              fund: t(
                "Из резерва на счёт",
                "Reserve to account",
                "Резервтен шотқа",
              ),
              return: t(
                "Со счёта в резерв",
                "Account to reserve",
                "Шоттан резервке",
              ),
            }) +
            input(
              "amount",
              t("Сумма", "Amount", "Сома") + " · ₸",
              "number",
              "0",
              'min="1" max="100000000000" step=".01"',
            ),
          confirmText(),
        ),
      );
    }
    case "account": {
      let v = admin.users.find((x) => x.id == i);
      return modal(
        esc(nameOf(v.name)),
        stack(
          line(
            "bank",
            accountLabel(v.account_status),
            t("Карта", "Card", "Карта") +
              " · " +
              money(v.balance) +
              " / " +
              t("Счёт", "Account", "Шот") +
              " · " +
              money(v.bank),
          ),
          !v.merchant && v.account_status === "active"
            ? btn(
                "reserve:" + i,
                icon("bank") +
                  t("Управлять резервом", "Manage reserve", "Резервті басқару"),
                "primary",
              )
            : "",
          form(
            "watch",
            '<input type="hidden" name="id" value="' +
              i +
              '">' +
              select("op", "Demo · R³ Shield", {
                clear: t("Снять метку", "Clear", "Белгіні өшіру"),
                report: t("Жалоба", "Report", "Шағым"),
                gaming: t("Игровой сервис", "Gaming", "Ойын қызметі"),
                deny: t("Стоп-лист", "Stop list", "Тоқтату тізімі"),
              }),
            confirmText(),
          ),
          v.account_status !== "active" || v.paused
            ? btn(
                "unlock:" + i,
                t("Снять ограничение", "Lift restriction", "Шектеуді алу"),
                "primary",
              )
            : stack(
                btn(
                  "review:" + i,
                  t(
                    "Отправить на проверку",
                    "Start review",
                    "Тексеруге жіберу",
                  ),
                ),
                btn(
                  "arrest:" + i,
                  t("Наложить арест", "Seize account", "Тыйым салу"),
                  "red",
                ),
                btn(
                  "lock:" + i,
                  t("Заблокировать счёт", "Block account", "Шотты бұғаттау"),
                  "primary",
                ),
              ),
        ),
      );
    }
  }
}
document.addEventListener("click", async (e) => {
  let b = e.target.closest("[data-do]");
  if (!b) return;
  b.disabled = true;
  try {
    await act(...b.dataset.do.split(":"));
  } catch (err) {
    error(err);
  } finally {
    b.disabled = false;
  }
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  let f = e.target,
    b = f.querySelector("button");
  if (b.disabled) return;
  b.disabled = true;
  try {
    await submit(f.dataset.form, Object.fromEntries(new FormData(f)));
  } catch (err) {
    error(err);
  } finally {
    b.disabled = false;
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "lang") {
    lang = LS.rubyLang = e.target.value;
    render();
  }
});
let refreshing = false;
async function refreshManager() {
  if (
    refreshing ||
    !manager ||
    !admin ||
    document.hidden ||
    pop.open ||
    page !== "manager"
  )
    return;
  refreshing = true;
  const key = manager,
    prev = admin;
  try {
    const fresh = await api("manager");
    if (
      manager !== key ||
      admin !== prev ||
      page !== "manager" ||
      pop.open ||
      JSON.stringify(fresh) === JSON.stringify(prev)
    )
      return;
    const last = Math.max(0, ...prev.alerts.map((a) => a.id));
    const added = fresh.alerts.find((a) => !a.seen && a.id > last);
    const top = $(".feed")?.scrollTop || 0;
    admin = fresh;
    render();
    if ($(".feed")) $(".feed").scrollTop = added ? 0 : top;
    if (added)
      notify(
        t(
          "Подозрительная активность",
          "Suspicious activity",
          "Күдікті әрекеттер",
        ) +
          " · @" +
          added.name +
          " · " +
          money(added.amount),
      );
  } catch (e) {
    if (!manager && page === "manager") {
      admin = null;
      render();
    }
  } finally {
    refreshing = false;
  }
}
setInterval(refreshManager, 2500);
setInterval(async () => {
  if (!u || document.hidden || pop.open || page === "manager" || $("form"))
    return;
  try {
    let r = (await api(historyPath())).data;
    if (
      u &&
      r.username === u.username &&
      JSON.stringify(r) !== JSON.stringify(u) &&
      !pop.open &&
      !$("form")
    )
      await load();
  } catch {}
}, 2000);
load().catch((e) => {
  render();
  error(e);
});
