import { expect, test } from "@playwright/test";

import { apiUrl } from "../lib/api-url";

// Acceptance tests for T-031, open minor (2) of the T-030 review: the web server keeps any
// path prefix of API_URL when it builds the URL of an API call (proxy and allowed origins).

test("API_URL without a path", () => {
  expect(apiUrl("http://api:8000", "/v1/x?y=1").href).toBe("http://api:8000/v1/x?y=1");
  expect(apiUrl("http://api:8000/", "/v1/x").href).toBe("http://api:8000/v1/x");
});

test("API_URL with a path prefix keeps the prefix", () => {
  expect(apiUrl("http://api:8000/base", "/v1/x?y=1").href).toBe("http://api:8000/base/v1/x?y=1");
  expect(apiUrl("http://api:8000/base/", "/v1/x").href).toBe("http://api:8000/base/v1/x");
});

test("an invalid API_URL throws", () => {
  expect(() => apiUrl("not a url", "/v1/x")).toThrow();
});
