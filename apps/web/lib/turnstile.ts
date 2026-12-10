export const VISITOR_TOKEN_KEY = "crosscheck.visitor_token";
export const TURNSTILE_SCRIPT_URL =
  "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

export type TurnstileRenderOptions = {
  sitekey: string;
  callback: (token: string) => void;
  "error-callback"?: () => void;
  "expired-callback"?: () => void;
  "timeout-callback"?: () => void;
};

export type TurnstileApi = {
  render: (container: HTMLElement, options: TurnstileRenderOptions) => string;
  reset: (widgetId?: string) => void;
  remove?: (widgetId?: string) => void;
};

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

export function getStoredVisitorToken(): string | null {
  try {
    const token = window.localStorage.getItem(VISITOR_TOKEN_KEY);
    return token && token.trim() ? token : null;
  } catch {
    return null;
  }
}

export function setStoredVisitorToken(token: string): void {
  try {
    window.localStorage.setItem(VISITOR_TOKEN_KEY, token);
  } catch {
    // Storage may be blocked in restricted iframe contexts; the caller keeps the token in memory.
  }
}

export function clearStoredVisitorToken(): void {
  try {
    window.localStorage.removeItem(VISITOR_TOKEN_KEY);
  } catch {
    // Ignore restricted storage errors.
  }
}

let scriptPromise: Promise<TurnstileApi> | null = null;

export function loadTurnstileScript(): Promise<TurnstileApi> {
  if (typeof window === "undefined") {
    return Promise.reject(new Error("Turnstile requires a browser environment"));
  }
  if (window.turnstile) {
    return Promise.resolve(window.turnstile);
  }
  if (scriptPromise) {
    return scriptPromise;
  }

  scriptPromise = new Promise<TurnstileApi>((resolve, reject) => {
    const fail = (message: string) => {
      scriptPromise = null;
      reject(new Error(message));
    };

    const existing = document.querySelector<HTMLScriptElement>(
      `script[src="${TURNSTILE_SCRIPT_URL}"]`,
    );
    const script = existing ?? document.createElement("script");

    const onLoad = () => {
      if (window.turnstile) {
        resolve(window.turnstile);
      } else {
        fail("Turnstile script loaded without window.turnstile");
      }
    };
    const onError = () => fail("Failed to load Turnstile script");

    script.addEventListener("load", onLoad, { once: true });
    script.addEventListener("error", onError, { once: true });

    if (!existing) {
      script.src = TURNSTILE_SCRIPT_URL;
      script.async = true;
      script.defer = true;
      document.head.appendChild(script);
    }
  });

  return scriptPromise;
}
