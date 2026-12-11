import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { expect, test } from "@playwright/test";
import { NextRequest } from "next/server";

import { apiUrl } from "../lib/api-url";
import {
  buildFrameAncestors,
  FRAME_ANCESTORS_NONE,
  parseAllowedOriginsPayload,
} from "../lib/frame-ancestors";
import { proxy } from "../proxy";

const WIDGET_ORIGIN = "http://127.0.0.1:3100";
const KEY = "pk_aviation_demo";
const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js**";
const TURNSTILE_STUB = `
(() => {
  window.turnstile = {
    render(container, options) { setTimeout(() => options.callback("ts-pass"), 0); return "w1"; },
    reset() {}, remove() {}, getResponse() { return "ts-pass"; },
  };
  const src = document.currentScript && document.currentScript.src;
  const onload = src ? new URL(src).searchParams.get("onload") : null;
  if (onload && typeof window[onload] === "function") window[onload]();
})();
`;
const CONFIG = {
  name: "Ridgeline Aero Maintenance",
  locale: "en",
  suggested_questions: ["How long must maintenance records be kept?"],
  notices: [],
};

function captureConsole(method: "warn" | "error") {
  const logged: string[] = [];
  const original = console[method];
  console[method] = (...args: unknown[]) => {
    logged.push(args.map(String).join(" "));
  };
  return {
    logged,
    restore: () => {
      console[method] = original;
    },
  };
}

test.describe("apiUrl and frame-ancestors helpers", () => {
  test("apiUrl preserves multi-segment prefixes, encoded segments and prevents host escape", () => {
    expect(apiUrl("http://api:8000/a/b", "/v1/assistants/pk%20t031%2Fx/allowed-origins").href).toBe(
      "http://api:8000/a/b/v1/assistants/pk%20t031%2Fx/allowed-origins",
    );
    expect(apiUrl("https://api.example/base/", "v1/x?a=1&b=2").href).toBe(
      "https://api.example/base/v1/x?a=1&b=2",
    );
    expect(apiUrl("http://api:8000", "//evil.example/v1").origin).toBe("http://api:8000");
    expect(() => apiUrl("ftp://api:8000", "/v1/x")).toThrow();
    expect(() => apiUrl("javascript:alert(1)", "/v1/x")).toThrow();
    expect(() => apiUrl("", "/v1/x")).toThrow();
  });

  test("parseAllowedOriginsPayload rejects non-object and non-string-array shapes", () => {
    expect(parseAllowedOriginsPayload(null)).toBeNull();
    expect(parseAllowedOriginsPayload("text")).toBeNull();
    expect(parseAllowedOriginsPayload([])).toBeNull();
    expect(parseAllowedOriginsPayload({})).toBeNull();
    expect(parseAllowedOriginsPayload({ allowed_origins: "*" })).toBeNull();
    expect(parseAllowedOriginsPayload({ allowed_origins: [123] })).toBeNull();
    expect(parseAllowedOriginsPayload({ allowed_origins: ["https://ok.example", null] })).toBeNull();
    expect(parseAllowedOriginsPayload({ allowed_origins: ["https://ok.example"] })).toEqual([
      "https://ok.example",
    ]);
  });

  test("buildFrameAncestors validates origin syntax strictly and counts dropped entries", () => {
    expect(buildFrameAncestors(["invalid", "*"])).toEqual({
      directive: "frame-ancestors *",
      dropped: 0,
    });
    expect(
      buildFrameAncestors([
        "https://a.example/",
        "https://a.example:123456",
        "https://a.example:",
        "HTTPS://a.example",
        "https://",
        " https://a.example",
        "https://a.example ",
        "https://a.example?q=1",
        "https://a.example#frag",
        "https://a.example\t",
      ]),
    ).toEqual({
      directive: "frame-ancestors 'self'",
      dropped: 10,
    });
    expect(buildFrameAncestors(["http://127.0.0.1:1", "https://sub-1.a.example:65535"])).toEqual({
      directive: "frame-ancestors 'self' http://127.0.0.1:1 https://sub-1.a.example:65535",
      dropped: 0,
    });
  });
});

test.describe("proxy branches for /embed/<key> and /v1 prefix", () => {
  test("missing or invalid API_URL on /embed/<key> returns 502 with frame-ancestors none", async () => {
    const originalApiUrl = process.env.API_URL;
    const errors = captureConsole("error");
    try {
      delete process.env.API_URL;
      const missingRes = await proxy(new NextRequest("http://127.0.0.1:3100/embed/pk_missing_env"));
      expect(missingRes.status).toBe(502);
      expect(missingRes.headers.get("content-security-policy")).toBe(FRAME_ANCESTORS_NONE);

      process.env.API_URL = "not a url";
      const badRes = await proxy(new NextRequest("http://127.0.0.1:3100/embed/pk_bad_env"));
      expect(badRes.status).toBe(502);
      expect(badRes.headers.get("content-security-policy")).toBe(FRAME_ANCESTORS_NONE);

      const joined = errors.logged.join("\n");
      expect(joined).toContain("pk_missing_env");
      expect(joined).toContain("pk_bad_env");
    } finally {
      errors.restore();
      if (originalApiUrl === undefined) {
        delete process.env.API_URL;
      } else {
        process.env.API_URL = originalApiUrl;
      }
    }
  });

  test("network error, bad JSON, malformed key, and dropped origins logging", async () => {
    const originalApiUrl = process.env.API_URL;
    const originalFetch = globalThis.fetch;
    const errors = captureConsole("error");
    const warns = captureConsole("warn");
    const calls: Array<{ url: string; init?: RequestInit }> = [];

    try {
      process.env.API_URL = "http://backend.test:8000/prefix/";

      // Network failure
      globalThis.fetch = async (input, init) => {
        calls.push({ url: String(input), init });
        throw new Error("ECONNREFUSED");
      };
      const netRes = await proxy(
        new NextRequest("http://127.0.0.1:3100/embed/pk%20t031%2Fx", {
          headers: { Authorization: "Bearer secret-should-not-forward" },
        }),
      );
      expect(netRes.status).toBe(502);
      expect(netRes.headers.get("content-security-policy")).toBe(FRAME_ANCESTORS_NONE);
      expect(calls[0].url).toBe(
        "http://backend.test:8000/prefix/v1/assistants/pk%20t031%2Fx/allowed-origins",
      );
      expect(calls[0].init?.cache).toBe("no-store");
      expect(calls[0].init?.headers).toBeUndefined();

      // Non-JSON response must never log response body
      const secretBody = "TOP_SECRET_HTML_BODY_NEVER_LOG";
      globalThis.fetch = async () =>
        new Response(secretBody, { status: 200, headers: { "content-type": "text/html" } });
      const badJsonRes = await proxy(new NextRequest("http://127.0.0.1:3100/embed/pk_html_body"));
      expect(badJsonRes.status).toBe(502);
      expect(badJsonRes.headers.get("content-security-policy")).toBe(FRAME_ANCESTORS_NONE);
      const errorLogText = errors.logged.join("\n");
      expect(errorLogText).toContain("pk_html_body");
      expect(errorLogText).not.toContain(secretBody);

      // Mixed valid + invalid origins logs one warning with key and count
      globalThis.fetch = async () =>
        Response.json({
          allowed_origins: ["https://ok.example", "ftp://bad.example", "https://bad.example/path"],
        });
      const mixedRes = await proxy(new NextRequest("http://127.0.0.1:3100/embed/pk_warn_key"));
      expect(mixedRes.status).toBe(200);
      expect(mixedRes.headers.get("content-security-policy")).toBe(
        "frame-ancestors 'self' https://ok.example",
      );
      expect(warns.logged).toHaveLength(1);
      expect(warns.logged[0]).toContain("pk_warn_key");
      expect(warns.logged[0]).toContain("2");

      // Malformed percent-encoding gets 404 without calling API
      let fetched = false;
      globalThis.fetch = async () => {
        fetched = true;
        return Response.json({ allowed_origins: ["*"] });
      };
      const malformedRes = await proxy(new NextRequest("http://127.0.0.1:3100/embed/%E0%A4%A"));
      expect(malformedRes.status).toBe(404);
      expect(malformedRes.headers.get("content-security-policy")).toBe(FRAME_ANCESTORS_NONE);
      expect(fetched).toBe(false);

      // /v1 rewrite keeps API_URL path prefix
      const rewriteRes = await proxy(new NextRequest("http://127.0.0.1:3100/v1/echo?x=1"));
      expect(rewriteRes.headers.get("x-middleware-rewrite")).toBe(
        "http://backend.test:8000/prefix/v1/echo?x=1",
      );
    } finally {
      globalThis.fetch = originalFetch;
      errors.restore();
      warns.restore();
      if (originalApiUrl === undefined) {
        delete process.env.API_URL;
      } else {
        process.env.API_URL = originalApiUrl;
      }
    }
  });
});

test.describe("widget.js loader edge cases", () => {
  let hostServer: Server;
  let hostOrigin: string;
  const htmlByPath: Record<string, string> = {};

  test.beforeAll(async () => {
    hostServer = createServer((req, res) => {
      const body = htmlByPath[req.url ?? "/"] ?? "<!doctype html><html><body></body></html>";
      res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
      res.end(body);
    });
    await new Promise<void>((resolve) => hostServer.listen(0, "127.0.0.1", resolve));
    const { port } = hostServer.address() as AddressInfo;
    hostOrigin = `http://127.0.0.1:${port}`;
  });

  test.afterAll(async () => {
    await new Promise<void>((resolve) => hostServer.close(() => resolve()));
  });

  test("blank data-assistant adds nothing and logs an error", async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    htmlByPath["/blank"] =
      `<!doctype html><html lang="en"><body><script src="${WIDGET_ORIGIN}/widget.js" data-assistant="   " async></script></body></html>`;
    await page.goto(`${hostOrigin}/blank`);

    await expect(page.getByRole("button")).toHaveCount(0);
    await expect(page.locator("iframe")).toHaveCount(0);
    expect(errors.some((text) => text.includes("data-assistant"))).toBe(true);
  });

  test("script in head mounts after DOMContentLoaded, handles PT lang, Esc close, no globals or storage", async ({
    page,
  }) => {
    const context = page.context();
    const requestsBeforeOpen: string[] = [];
    page.on("request", (req) => requestsBeforeOpen.push(req.url()));

    htmlByPath["/head-pt"] =
      `<!doctype html><html lang="PT"><head><title>Head</title><script src="${WIDGET_ORIGIN}/widget.js" data-assistant="${KEY}" async></script></head><body><p>Host</p></body></html>`;
    await context.route(TURNSTILE_SCRIPT, (route) =>
      route.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
    );
    await context.route("**/v1/visitors", (route) =>
      route.fulfill({ status: 201, json: { visitor_token: "v1.widget-extra" } }),
    );
    await context.route(`**/v1/assistants/${KEY}`, (route) =>
      route.fulfill({ json: CONFIG }),
    );

    htmlByPath["/empty"] = "<!doctype html><html><body></body></html>";
    await page.goto(`${hostOrigin}/empty`);
    const globalsBefore = await page.evaluate(() => Object.keys(window));
    requestsBeforeOpen.length = 0;
    await page.goto(`${hostOrigin}/head-pt`);

    const button = page.getByRole("button", { name: "Pergunte" });
    await expect(button).toBeVisible();
    expect(requestsBeforeOpen.some((url) => url.includes("/embed/") || url.includes("/v1/"))).toBe(
      false,
    );

    // No globals added to host window and no host storage written.
    const hostCheck = await page.evaluate((before) => {
      const added = Object.keys(window).filter((k) => !before.includes(k));
      return {
        added,
        localStorageLen: window.localStorage.length,
        sessionStorageLen: window.sessionStorage.length,
      };
    }, globalsBefore);
    expect(hostCheck.added).toEqual([]);
    expect(hostCheck.localStorageLen).toBe(0);
    expect(hostCheck.sessionStorageLen).toBe(0);

    // Open and verify iframe title, fixed positioning, z-index, no border, and stacking order.
    await button.click();
    const iframe = page.locator("iframe");
    await expect(
      page.frameLocator("iframe").getByText("Ridgeline Aero Maintenance assistant"),
    ).toBeVisible();
    await expect(iframe).toHaveAttribute("title", "Pergunte");

    const styles = await page.evaluate(() => {
      const btn = document.querySelector("button.crosscheck-launcher") as HTMLElement;
      const frame = document.querySelector("iframe.crosscheck-frame") as HTMLElement;
      const btnStyle = getComputedStyle(btn);
      const frameStyle = getComputedStyle(frame);
      const positionRelation = btn.compareDocumentPosition(frame);
      return {
        btnPosition: btnStyle.position,
        btnZIndex: btnStyle.zIndex,
        framePosition: frameStyle.position,
        frameZIndex: frameStyle.zIndex,
        frameBorderTopWidth: frameStyle.borderTopWidth,
        frameAfterButtonInDom: Boolean(positionRelation & Node.DOCUMENT_POSITION_FOLLOWING),
      };
    });
    expect(styles).toEqual({
      btnPosition: "fixed",
      btnZIndex: "2147483647",
      framePosition: "fixed",
      frameZIndex: "2147483647",
      frameBorderTopWidth: "0px",
      frameAfterButtonInDom: true,
    });

    // Pressing Esc inside the panel closes it and returns focus to the launcher.
    await page.frameLocator("iframe").getByRole("textbox").press("Escape");
    await expect(iframe).toBeHidden();
    await expect(button).toHaveAttribute("aria-expanded", "false");
    await expect(button).toBeFocused();
  });
});
