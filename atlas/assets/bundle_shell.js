(() => {
  "use strict";
  const pages = JSON.parse(document.getElementById("atlas-shell-pages").textContent);
  const own = new URL(location.href);
  const folder = new URL(".", own);
  const frame = document.getElementById("atlas-frame");
  const shell = document.querySelector(".atlas-shell");
  function route(value) {
    if (typeof value !== "string") return null;
    const [page] = value.split("#", 1);
    return Object.prototype.hasOwnProperty.call(pages, page) ? {page, hash:value.slice(page.length)} : null;
  }
  function linkTarget(event) {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return null;
    const link = event.target.closest("a[href]");
    if (!link || link.getAttribute("target") || link.hasAttribute("download")) return null;
    const url = new URL(link.getAttribute("href"), own);
    if (url.search) return null;
    const file = url.href.slice(folder.href.length).split("#", 1)[0];
    if (!url.href.startsWith(folder.href)) return null;
    const goal = route(file + url.hash);
    return goal && url.pathname === folder.pathname + goal.page && url.protocol === folder.protocol ? goal : null;
  }

  if (!frame) {
    if (window.parent === window) return;
    document.documentElement.classList.add("atlas-embedded");
    const page = own.pathname.split("/").pop();
    function sync() {
      window.parent.postMessage({atlasShell:"position", value:page + location.hash}, "*");
    }
    document.addEventListener("click", event => {
      const goal = linkTarget(event);
      if (!goal || goal.page === page) return;
      event.preventDefault();
      window.parent.postMessage({atlasShell:"open", value:goal.page + goal.hash}, "*");
    });
    window.addEventListener("hashchange", sync);
    sync();
    return;
  }

  const prefix = "#report=";
  const explorer = document.getElementById("atlas-explorer");
  const separate = shell.querySelector(".atlas-open-separately");
  let shown = "";
  function restore() {
    let goal = null;
    if (location.hash.startsWith(prefix)) {
      try { goal = route(decodeURIComponent(location.hash.slice(prefix.length))); }
      catch (_) { goal = null; }
    }
    const page = goal ? goal.page : "index.html";
    for (const link of shell.querySelectorAll("a[data-page]")) {
      if (link.dataset.page === page) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    if (!goal || page === "index.html") {
      shown = "";
      frame.replaceChildren();
      frame.hidden = separate.hidden = true;
      explorer.hidden = false;
      document.body.classList.remove("atlas-frame-open");
      document.title = "System explorer · Q System Atlas";
      return;
    }
    const value = page + goal.hash;
    separate.href = value;
    separate.hidden = false;
    document.title = pages[page] + " · Q System Atlas";
    if (value === shown) return;
    shown = value;
    explorer.hidden = true;
    frame.hidden = false;
    document.body.classList.add("atlas-frame-open");
    const pane = document.createElement("iframe");
    pane.title = pages[page];
    // The local source navigator needs its file origin for same-document hash navigation.
    pane.setAttribute("sandbox", "allow-scripts allow-same-origin");
    pane.src = value;
    frame.replaceChildren(pane);
  }
  function open(goal) {
    const next = goal.page === "index.html" ? goal.hash : prefix + encodeURIComponent(goal.page + goal.hash);
    if (next !== location.hash) history.pushState(null, "", next || location.pathname);
    restore();
    if (goal.page === "index.html") window.dispatchEvent(new Event("hashchange"));
  }

  document.addEventListener("click", event => {
    const goal = linkTarget(event);
    if (!goal || (goal.page === "index.html" && !shown)) return;
    event.preventDefault();
    const menu = event.target.closest(".atlas-shell-more");
    if (menu) menu.open = false;
    open(goal);
  });
  window.addEventListener("message", event => {
    const pane = frame.querySelector("iframe");
    if (!pane || event.source !== pane.contentWindow) return;
    const goal = route(event.data?.value);
    if (!goal) return;
    if (event.data.atlasShell === "open") open(goal);
    if (event.data.atlasShell === "position" && goal.page === route(shown)?.page) {
      shown = goal.page + goal.hash;
      history.replaceState(null, "", prefix + encodeURIComponent(shown));
      separate.href = shown;
    }
  });
  window.addEventListener("popstate", restore);
  window.addEventListener("hashchange", restore);
  restore();
})();
