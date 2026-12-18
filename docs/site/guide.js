(() => {
  "use strict";
  const pages = Array.from(document.querySelectorAll("[data-page]"));
  const links = Array.from(document.querySelectorAll("nav a"));
  const sidebar = document.querySelector("#sidebar");
  const menu = document.querySelector("#menu");
  const main = document.querySelector("main");
  document.documentElement.classList.add("js");

  function setMenu(open) {
    sidebar.classList.toggle("open", open);
    menu.setAttribute("aria-expanded", String(open));
  }
  function showPage(focus) {
    const page = pages.find(item => "#" + item.id === location.hash) || pages[0];
    for (const item of pages) item.hidden = item !== page;
    for (const link of links) {
      if (link.hash === "#" + page.id) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    document.title = page.querySelector("h1").textContent + " · RaceRPC 飞驿";
    setMenu(false);
    if (focus) main.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
  menu.addEventListener("click", () => setMenu(!sidebar.classList.contains("open")));
  sidebar.addEventListener("click", event => {
    if (event.target.closest("a")) setMenu(false);
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && sidebar.classList.contains("open")) {
      setMenu(false);
      menu.focus();
    }
  });
  document.querySelector(".skip").addEventListener("click", event => {
    event.preventDefault();
    main.focus();
  });
  window.addEventListener("hashchange", () => showPage(true));

  for (const pre of document.querySelectorAll("pre")) {
    const box = document.createElement("div");
    box.className = "codebox";
    const bar = document.createElement("div");
    bar.className = "codebar";
    const label = document.createElement("span");
    label.textContent = pre.dataset.label || "Terminal";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "复制";
    button.setAttribute("aria-live", "polite");
    let resetTimer;
    button.addEventListener("click", async () => {
      clearTimeout(resetTimer);
      try {
        await navigator.clipboard.writeText(pre.textContent);
        button.textContent = "已复制";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(pre);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        button.textContent = "已选中，请手动复制";
      }
      resetTimer = setTimeout(() => {button.textContent = "复制";}, 2200);
    });
    pre.before(box);
    bar.append(label, button);
    box.append(bar, pre);
  }
  showPage(false);
})();
