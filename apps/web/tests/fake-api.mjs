// Stand-in for the API in browser tests (T-030): echoes each request as JSON, so a
// test can see what the web server forwarded. Answers 206 when a Range header is
// present, to show that status codes pass through unchanged.
import { createServer } from "node:http";

const port = Number(process.env.FAKE_API_PORT ?? 3101);

createServer((request, response) => {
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
