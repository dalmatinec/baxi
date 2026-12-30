// Бакси: общее для сайта и справки. Значки-приложения, док как на маке, часы в строке меню, живые цифры, демо чатов.
{
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------- значки: цвет фона (градиент) и белый рисунок ----------
  const G = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const ICONS = {
    home: ["#5ac8fa", "#0a6cff", G('<path d="M3.5 11 12 4l8.5 7"/><path d="M5.5 9.5V20h4.5v-5.5h4V20h4.5V9.5"/>')],
    spark: ["#d38cff", "#7a2ff0", G('<path d="M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8z"/><path d="M18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>')],
    chat: ["#7bd8ff", "#1c8fe6", G('<path d="M4 12.5c0-4.1 3.6-7.5 8-7.5s8 3.4 8 7.5S16.4 20 12 20c-1.2 0-2.4-.2-3.4-.7L4.5 20.5l1.2-3.4A7.2 7.2 0 0 1 4 12.5z"/><path d="M8.5 12.5h.01M12 12.5h.01M15.5 12.5h.01"/>')],
    game: ["#ffb340", "#ff3b6b", G('<path d="M7 8h10a4 4 0 0 1 4 4.4l-.5 3.6a2.5 2.5 0 0 1-4.3 1.3L14.5 15.5h-5l-1.7 1.8a2.5 2.5 0 0 1-4.3-1.3L3 12.4A4 4 0 0 1 7 8z"/><path d="M8 10.5v3M6.5 12h3"/><path d="M15.5 11h.01M17.5 13h.01"/>')],
    shield: ["#4fe08a", "#0b9a55", G('<path d="M12 3.5l7.5 2.8v5.4c0 4.4-3.1 7.9-7.5 8.8-4.4-.9-7.5-4.4-7.5-8.8V6.3z"/><path d="M8.8 12.2l2.2 2.2 4.4-4.6"/>')],
    cmd: ["#6b6b78", "#232330", G('<path d="M9 9V6.5a2.5 2.5 0 1 0-2.5 2.5H9zm0 0h6M9 9v6m6-6V6.5A2.5 2.5 0 1 1 17.5 9H15zm0 0v6m0 0h2.5a2.5 2.5 0 1 1-2.5 2.5V15zm0 0H9m0 0v2.5A2.5 2.5 0 1 1 6.5 15H9z"/>')],
    card: ["#ffd84a", "#ff9500", G('<rect x="3.5" y="6" width="17" height="12.5" rx="2.5"/><path d="M3.5 10h17M7 15h4"/>')],
    gift: ["#ff7aa2", "#e0245e", G('<rect x="4" y="9" width="16" height="11" rx="2"/><path d="M3.5 9h17M12 9v11"/><path d="M12 9c-1.5-3.5-5.5-4-5.5-1.5S10 9 12 9zm0 0c1.5-3.5 5.5-4 5.5-1.5S14 9 12 9z"/>')],
    book: ["#5fe3d3", "#0f8f9a", G('<path d="M5 5.5A2 2 0 0 1 7 3.5h12v14H7a2 2 0 0 0-2 2z"/><path d="M5 19.5a2 2 0 0 0 2 2h12v-4"/><path d="M9 8h6"/>')],
    rocket: ["#8fa8ff", "#3b4fe0", G('<path d="M14 4.5c3-1 5.5-1 5.5-1s0 2.5-1 5.5L13 14.5 9.5 11z"/><path d="M9.5 11 6 11.5l-2 2.5 4 1M13 14.5l-.5 3.5-2.5 2-1-4"/><path d="M15.5 8.5h.01"/>')],
    gear: ["#a3a3b5", "#55556a", G('<circle cx="12" cy="12" r="3"/><path d="M12 3.5v2.2M12 18.3v2.2M20.5 12h-2.2M5.7 12H3.5M18 6l-1.6 1.6M7.6 16.4 6 18M18 18l-1.6-1.6M7.6 7.6 6 6"/>')],
    wave: ["#ffcf6b", "#f2780c", G('<path d="M7 11V6.5a1.5 1.5 0 0 1 3 0V11M10 10.5V5a1.5 1.5 0 0 1 3 0v5.5M13 10.5V6a1.5 1.5 0 0 1 3 0v6"/><path d="M16 9.5a1.5 1.5 0 0 1 3 0V14a6.5 6.5 0 0 1-11.6 4L4.8 14a1.6 1.6 0 0 1 2.4-2.1L9 13.5"/>')],
    bolt: ["#ffe066", "#f5a300", G('<path d="M13 3.5 5.5 13.5H12l-1 7 7.5-10H12z"/>')],
    rules: ["#b9a7ff", "#5b3bd6", G('<path d="M7 3.5h7.5L19 8v12.5H7z"/><path d="M14.5 3.5V8H19M10 12.5h6M10 16h6"/>')],
    megaphone: ["#ff9b7a", "#ef4f3f", G('<path d="M4 10v4h3l7 4V6l-7 4z"/><path d="M17.5 9a4 4 0 0 1 0 6M7 14l1.5 5h2.5l-1-4.5"/>')],
    trigger: ["#79e7ff", "#2a8fd6", G('<path d="M4.5 7.5h15M4.5 12h9M4.5 16.5h6"/><path d="M16 14.5l4 2.5-4 2.5z"/>')],
    trophy: ["#ffd86b", "#e08a00", G('<path d="M8 4.5h8v5a4 4 0 0 1-8 0z"/><path d="M8 6.5H5v1.5a3 3 0 0 0 3 3M16 6.5h3v1.5a3 3 0 0 1-3 3M12 13.5V17M8.5 20h7M9.5 17h5v3h-5z"/>')],
    heart: ["#ff8fb1", "#e3306c", G('<path d="M12 19.5s-7.5-4.4-7.5-10A4.2 4.2 0 0 1 12 7a4.2 4.2 0 0 1 7.5 2.5c0 5.6-7.5 10-7.5 10z"/>')],
    eye: ["#9fd0ff", "#3a6fe0", G('<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>')],
    brush: ["#ff9de2", "#b13ae6", G('<path d="M19.5 4.5 11 13l-2-2 8.5-8.5"/><path d="M9 11c-2.5 0-4 1.5-4 4 0 1.5-.8 2.5-1.5 3 3.5 1.5 7.5.5 7.5-3z"/>')],
    globe: ["#7ee0b5", "#16956a", G('<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.5 3.5 5.5 3.5 8.5s-1 6-3.5 8.5c-2.5-2.5-3.5-5.5-3.5-8.5s1-6 3.5-8.5z"/>')],
    moon: ["#8b8bff", "#3730a3", G('<path d="M19.5 14.5A7.5 7.5 0 0 1 9.5 4.5a7.5 7.5 0 1 0 10 10z"/>')],
    coin: ["#ffe27a", "#e7a400", G('<circle cx="12" cy="12" r="8"/><path d="M14.5 9.5c-.4-1-1.4-1.5-2.5-1.5-1.5 0-2.5.8-2.5 2s1 1.7 2.5 2 2.5.8 2.5 2-1 2-2.5 2c-1.2 0-2.2-.6-2.6-1.6M12 6.5V8M12 16v1.5"/>')],
    ring: ["#ffb3c7", "#d9466f", G('<circle cx="12" cy="14.5" r="5.5"/><path d="M9.5 4.5h5l1.5 2.5-4 3-4-3z"/>')],
    tg: ["#5ec4ff", "#1f8ed6", G('<path d="M20.5 4.5 3.5 11l5.8 2.1L18 7.5l-6.8 6.6.3 5.4 3.1-3.7 3.9 2.7z"/>')],
    plus: ["#a586ff", "#6e3cf0", G('<path d="M12 5.5v13M5.5 12h13"/>')],
    lock: ["#c0b3ff", "#6c4fe0", G('<rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5"/>')],
    move: ["#9ce6c0", "#2a9d6c", G('<path d="M4 8h12l-3-3M20 16H8l3 3"/>')],
    calendar: ["#ff8a80", "#e53935", G('<rect x="4" y="5.5" width="16" height="15" rx="2.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>')],
    car: ["#7ab8ff", "#2a52d6", G('<path d="M5 15.5V12l2-4.5h10l2 4.5v3.5"/><path d="M3.5 15.5h17v2.5h-17z"/><circle cx="7.5" cy="18.5" r="1.5"/><circle cx="16.5" cy="18.5" r="1.5"/><path d="M7.5 12h9"/>')],
    star: ["#ffd86b", "#f08c00", G('<path d="M12 4l2.5 5.2 5.5.8-4 3.9 1 5.6-5-2.7-5 2.7 1-5.6-4-3.9 5.5-.8z"/>')],
  };
  const icon = (name, size) => {
    const [a, b, svg] = ICONS[name] || ICONS.spark;
    return `<span class="ico" style="background:linear-gradient(160deg,${a},${b})${size ? `;width:${size}px;height:${size}px` : ""}">${svg}</span>`;
  };
  window.BX = { icon, ICONS };
  document.querySelectorAll("[data-ico]").forEach((el) => { el.outerHTML = icon(el.dataset.ico, +el.dataset.size || 0); });

  // ---------- док ----------
  const dock = document.querySelector(".dock[data-items]");
  if (dock) {
    dock.innerHTML = JSON.parse(dock.dataset.items).map((it) => {
      if (it === "|") return '<span class="sep"></span>';
      const [href, name, label, short, desk] = it;
      const [a, b, svg] = ICONS[name];
      return `<a href="${href}"${desk ? ' class="pc"' : ""} aria-label="${label}"><span class="app" style="background:linear-gradient(160deg,${a},${b})">${svg}</span>` +
        `<span class="tip">${label}</span><span class="lbl">${short || label}</span><span class="run"></span></a>`;
    }).join("");
    const apps = [...dock.querySelectorAll("a")];
    // увеличение под курсором, соседи тоже растут: как у мака
    if (!reduce && matchMedia("(pointer: fine) and (min-width: 701px)").matches) {
      let x = null, raf = 0;
      const base = apps.map(() => 0);
      const measure = () => apps.forEach((a, i) => { const r = a.getBoundingClientRect(); base[i] = r.left + r.width / 2; });
      const paint = () => {
        raf = 0;
        apps.forEach((a, i) => {
          const d = x === null ? 999 : x - base[i];
          a.style.setProperty("--s", (1 + 0.62 * Math.exp(-(d * d) / (2 * 62 * 62))).toFixed(3));
        });
      };
      dock.addEventListener("mouseenter", () => { apps.forEach((a) => a.style.setProperty("--s", 1)); measure(); });
      dock.addEventListener("mousemove", (e) => { x = e.clientX; if (!raf) raf = requestAnimationFrame(paint); });
      dock.addEventListener("mouseleave", () => { x = null; if (!raf) raf = requestAnimationFrame(paint); });
    }
    apps.forEach((a) => a.addEventListener("click", () => {
      a.classList.remove("bounce"); void a.offsetWidth; a.classList.add("bounce");
    }));
    // какой раздел сейчас на экране: точка под значком и подсветка в строке меню
    const marks = [...document.querySelectorAll('.dock a[href^="#"], .menubar nav a[href^="#"]')];
    const targets = [...new Set(marks.map((a) => a.getAttribute("href")))].map((h) => document.querySelector(h)).filter(Boolean);
    const spy = new IntersectionObserver((items) => items.forEach((it) => {
      if (it.isIntersecting) marks.forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + it.target.id));
    }), { rootMargin: "-40% 0px -55% 0px" });
    targets.forEach((t) => spy.observe(t));
  }

  // ---------- часы в строке меню ----------
  const clock = document.querySelector(".menubar .clock");
  if (clock) {
    const tick = () => {
      const d = new Date();
      clock.textContent = d.toLocaleDateString("ru-RU", { weekday: "short", day: "numeric", month: "short" }).replace(".", "") +
        "  " + d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
    };
    tick(); setInterval(tick, 15000);
  }
  // строка меню над тёмной шапкой светлая, ниже обычная
  const bar = document.querySelector(".menubar"), dark = document.querySelector("[data-dark-top]");
  if (bar && dark) {
    const sw = () => bar.classList.toggle("dark", dark.getBoundingClientRect().bottom > 44);
    sw(); addEventListener("scroll", sw, { passive: true });
  }

  // ---------- живые цифры ----------
  const live = document.querySelectorAll("[data-stat]");
  if (live.length) {
    fetch("/stats.json", { cache: "no-store" }).then((r) => (r.ok ? r.json() : Promise.reject())).then((s) => {
      live.forEach((el) => { el.textContent = Number(s[el.dataset.stat] || 0).toLocaleString("ru-RU"); });
      document.querySelectorAll("[data-live]").forEach((el) => { el.hidden = false; });
    }).catch(() => {});
  }

  // ---------- чат: сообщения из списка ----------
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
  // m: [кто, текст, вид] вид: bot | me | sys | card; текст может содержать **жирный** и [[кнопки|кнопки]]
  const bubble = (m) => {
    const [who, text, kind] = m;
    let html = esc(text).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>");
    html = html.replace(/\[\[(.+?)\]\]/g, (_, row) => '<span class="kb">' + row.split("|").map((x) => {
      const [t, c] = x.split("~"); return `<span class="${c || ""}">${t}</span>`;
    }).join("") + "</span>");
    if (kind === "sys") return `<div class="b sys">${html}</div>`;
    const color = kind === "bot" ? "" : ` style="color:${m[3] || "#e0457b"}"`;
    return `<div class="b ${kind || ""}"><span class="n"${color}>${esc(who)}</span>${html}</div>`;
  };
  window.BX.bubble = bubble;
  window.BX.play = async (box, script, loop) => {
    const wait = (ms) => new Promise((r) => setTimeout(r, reduce ? 0 : ms));
    do {
      box.innerHTML = "";
      for (const m of script) {
        if (m[2] === "bot") {
          const t = document.createElement("div"); t.className = "typing"; t.innerHTML = "<i></i><i></i><i></i>";
          box.appendChild(t); await wait(900); t.remove();
        }
        box.insertAdjacentHTML("beforeend", bubble(m));
        while (box.children.length > 6) box.firstElementChild.remove();
        await wait(1250);
      }
      await wait(3200);
    } while (loop && !reduce && box.isConnected);
  };

  // ---------- копирование ----------
  document.addEventListener("click", (e) => {
    const c = e.target.closest("[data-copy]");
    if (!c) return;
    (navigator.clipboard ? navigator.clipboard.writeText(c.dataset.copy) : Promise.reject()).then(() => {
      c.classList.add("copied"); setTimeout(() => c.classList.remove("copied"), 1200);
    }).catch(() => {});
  });
}
