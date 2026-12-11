(() => {
  "use strict";

  const STYLE_ID = "crosscheck-widget-styles";
  const CLOSE_MESSAGE_TYPE = "crosscheck:close";

  const script = document.currentScript;
  if (!script) {
    return;
  }

  const rawKey = script.getAttribute("data-assistant");
  const key = typeof rawKey === "string" ? rawKey.trim() : "";
  if (!key) {
    console.error("Crosscheck widget: missing or blank data-assistant attribute.");
    return;
  }

  const scriptSrc = script.getAttribute("src") || "";
  let widgetOrigin;
  try {
    widgetOrigin = new URL(scriptSrc, window.location.href).origin;
  } catch {
    console.error("Crosscheck widget: invalid script src.");
    return;
  }

  const iframeUrl = `${widgetOrigin}/embed/${encodeURIComponent(key)}`;

  function launcherLabel() {
    const lang = (document.documentElement && document.documentElement.lang) || "";
    return /^pt/i.test(lang.trim()) ? "Pergunte" : "Ask us";
  }

  function ensureStyles() {
    if (document.getElementById(STYLE_ID)) {
      return;
    }
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = [
      ".crosscheck-launcher{",
      "position:fixed;right:16px;bottom:16px;z-index:2147483647;",
      "display:inline-flex;align-items:center;gap:8px;height:40px;width:auto;",
      "padding:0 16px;margin:0;border:0;border-radius:9999px;",
      "background:#1d4ed8;color:#ffffff;",
      'font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;',
      "font-size:14px;font-weight:500;line-height:1;letter-spacing:normal;",
      "white-space:nowrap;cursor:pointer;box-sizing:border-box;",
      "box-shadow:0 6px 18px rgba(15,23,42,0.18);",
      "}",
      ".crosscheck-launcher:hover{background:#1e40af;}",
      ".crosscheck-launcher:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px;}",
      ".crosscheck-launcher-dot{width:8px;height:8px;border-radius:50%;background:currentColor;flex:none;}",
      ".crosscheck-frame{",
      "position:fixed;right:16px;bottom:68px;z-index:2147483647;",
      "display:block;width:400px;height:640px;",
      "max-width:calc(100vw - 32px);max-height:calc(100vh - 76px);",
      "margin:0;padding:0;border:0;border-radius:12px;",
      "background:#f6f7f9;box-sizing:border-box;",
      "box-shadow:0 12px 32px rgba(15,23,42,0.2),0 0 0 1px rgba(15,23,42,0.08);",
      "}",
      ".crosscheck-frame[hidden]{display:none;}",
      "@media (prefers-color-scheme: dark){",
      ".crosscheck-frame{background:#111418;box-shadow:0 12px 32px rgba(0,0,0,0.45),0 0 0 1px rgba(255,255,255,0.12);}",
      "}",
      "@media (max-width: 479px){",
      ".crosscheck-frame{",
      "top:0;right:0;bottom:0;left:0;width:100%;height:100%;",
      "max-width:none;max-height:none;border-radius:0;box-shadow:none;",
      "}",
      "}",
    ].join("");
    (document.head || document.body).appendChild(style);
  }

  function mount() {
    if (!document.body) {
      return;
    }

    ensureStyles();

    const label = launcherLabel();
    const button = document.createElement("button");
    button.type = "button";
    button.className = "crosscheck-launcher";
    button.setAttribute("aria-expanded", "false");

    const dot = document.createElement("span");
    dot.className = "crosscheck-launcher-dot";
    dot.setAttribute("aria-hidden", "true");
    button.appendChild(dot);
    button.appendChild(document.createTextNode(label));

    let iframe = null;
    let isOpen = false;

    function open() {
      if (!iframe) {
        iframe = document.createElement("iframe");
        iframe.className = "crosscheck-frame";
        iframe.src = iframeUrl;
        iframe.title = label;
        document.body.appendChild(iframe);
      }
      iframe.hidden = false;
      iframe.style.display = "";
      isOpen = true;
      button.setAttribute("aria-expanded", "true");
      try {
        iframe.focus();
        if (iframe.contentWindow) {
          iframe.contentWindow.focus();
        }
      } catch {
        // Ignore cross-origin focus restrictions if a host environment blocks them.
      }
    }

    function close(restoreFocus) {
      if (!isOpen) {
        return;
      }
      isOpen = false;
      if (iframe) {
        iframe.hidden = true;
        iframe.style.display = "none";
      }
      button.setAttribute("aria-expanded", "false");
      if (restoreFocus) {
        button.focus();
      }
    }

    button.addEventListener("click", () => {
      if (isOpen) {
        close(true);
      } else {
        open();
      }
    });

    window.addEventListener("message", (event) => {
      if (!iframe || !isOpen) {
        return;
      }
      if (event.source !== iframe.contentWindow || event.origin !== widgetOrigin) {
        return;
      }
      if (!event.data || typeof event.data !== "object" || event.data.type !== CLOSE_MESSAGE_TYPE) {
        return;
      }
      close(true);
    });

    document.body.appendChild(button);
  }

  if (document.body) {
    mount();
  } else {
    document.addEventListener("DOMContentLoaded", mount, { once: true });
  }
})();
