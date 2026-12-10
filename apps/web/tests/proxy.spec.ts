import { expect, test } from "@playwright/test";

// The web server forwards /v1/* to API_URL, read when the server runs (architecture
// section 2). The fake API echoes what it received.
test("forwards /v1 requests to the API with method, path, query, headers and body", async ({
  request,
}) => {
  const response = await request.post("/v1/echo/some/path?x=1&t=f1.abc", {
    headers: { Authorization: "Bearer v1.visitor", Range: "bytes=0-9" },
    data: { question: "Olá" },
  });

  expect(response.status()).toBe(206);
  expect(response.headers()["x-fake-api"]).toBe("echo");
  const echo = await response.json();
  expect(echo.method).toBe("POST");
  expect(echo.path).toBe("/v1/echo/some/path?x=1&t=f1.abc");
  expect(echo.authorization).toBe("Bearer v1.visitor");
  expect(echo.range).toBe("bytes=0-9");
  expect(JSON.parse(echo.body)).toEqual({ question: "Olá" });
});

test("forwards GET requests without a body", async ({ request }) => {
  const response = await request.get("/v1/assistants/pk_aviation_demo", {
    headers: { Authorization: "Bearer v1.visitor" },
  });

  expect(response.status()).toBe(200);
  const echo = await response.json();
  expect(echo.method).toBe("GET");
  expect(echo.path).toBe("/v1/assistants/pk_aviation_demo");
  expect(echo.authorization).toBe("Bearer v1.visitor");
});
