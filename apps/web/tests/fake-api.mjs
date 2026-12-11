// Stand-in for the API in browser tests (T-030): echoes each request as JSON, so a
// test can see what the web server forwarded. Answers 206 when a Range header is
// present, to show that status codes pass through unchanged.
// T-031: answers GET /v1/assistants/<key>/allowed-origins (D-035) from ALLOWED_ORIGINS;
// any other key allows every origin, so the T-030 embed tests keep working.
import { createServer } from "node:http";

const port = Number(process.env.FAKE_API_PORT ?? 3101);

const ALLOWED_ORIGINS = {
  pk_t031_only_a: ["http://host-a.test"],
  pk_t031_two: ["http://host-a.test", "https://shop.example:8443"],
  pk_t031_empty: [],
  pk_t031_star_mixed: ["https://a.example", "*"],
  pk_t031_mixed: [
    "https://ok.example:8443",
    "https://x.example/path",
    "https://y.example; script-src *",
    "https://n.example\r\nX-Evil: 1",
    "ftp://z.example",
    "",
    "http://localhost:3000",
  ],
};
const ORIGINS_PATH = /^\/v1\/assistants\/([^/?]+)\/allowed-origins$/;

function sendJson(response, status, value) {
  response.writeHead(status, { "content-type": "application/json" });
  response.end(JSON.stringify(value));
}

// Assistants whose allowed-origins answer is not a normal list.
const ORIGINS_FAILURES = {
  pk_t031_missing: (response) => sendJson(response, 404, { detail: "Not Found" }),
  pk_t031_api_error: (response) => sendJson(response, 500, { detail: "boom" }),
  pk_t031_not_json: (response) => {
    response.writeHead(200, { "content-type": "text/html" });
    response.end("<html>not json</html>");
  },
  pk_t031_bad_shape: (response) => sendJson(response, 200, { allowed_origins: "*" }),
};

function answerAllowedOrigins(assistant, response) {
  const failure = ORIGINS_FAILURES[assistant];
  if (failure) return failure(response);
  return sendJson(response, 200, { allowed_origins: ALLOWED_ORIGINS[assistant] ?? ["*"] });
}

createServer((request, response) => {
  const originsMatch = request.method === "GET" && ORIGINS_PATH.exec(request.url ?? "");
  if (originsMatch) {
    request.resume();
    return answerAllowedOrigins(decodeURIComponent(originsMatch[1]), response);
  }
  const chunks = [];
  request.on("data", (chunk) => chunks.push(chunk));
  request.on("end", () => {
    const body = JSON.stringify({
      method: request.method,
      path: request.url,
      authorization: request.headers.authorization ?? null,
      range: request.headers.range ?? null,
      body: Buffer.concat(chunks).toString("utf8"),
    });
    response.writeHead(request.headers.range ? 206 : 200, {
      "content-type": "application/json",
      "x-fake-api": "echo",
    });
    response.end(body);
  });
}).listen(port, "127.0.0.1");
