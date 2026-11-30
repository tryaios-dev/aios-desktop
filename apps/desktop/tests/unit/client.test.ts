import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { afterEach, describe, expect, it } from "vitest";
import { BackendClient } from "../../src/main/backend/client.js";

let server: Server | undefined;

async function serve(handler: Parameters<typeof createServer>[1]): Promise<number> {
  server = createServer(handler);
  await new Promise<void>((resolve) => server!.listen(0, "127.0.0.1", resolve));
  return (server!.address() as AddressInfo).port;
}

afterEach(() => new Promise<void>((resolve) => (server ? server.close(() => resolve()) : resolve())));

describe("a call that waits for a whole answer (requestLong)", () => {
  it("sends the token and the body, and returns the JSON answer", async () => {
    let seen: { auth?: string; body?: string } = {};
    const port = await serve((req, res) => {
      let body = "";
      req.on("data", (c) => (body += c));
      req.on("end", () => {
        seen = { auth: req.headers.authorization, body };
        res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ ok: true }));
      });
    });
    const client = new BackendClient(port, "launch-token");
    expect(await client.requestLong("POST", "/conversations/c/messages", { text: "hi" })).toEqual({ ok: true });
    expect(seen).toEqual({ auth: "Bearer launch-token", body: JSON.stringify({ text: "hi" }) });
  });

  it("waits for a slow answer and passes on the backend's error code", async () => {
    const port = await serve((_req, res) => {
      setTimeout(() => res.writeHead(409, { "Content-Type": "application/json" }).end(JSON.stringify({ error: "busy" })), 300);
    });
    await expect(new BackendClient(port, "t").requestLong("POST", "/x", {})).rejects.toThrow("busy");
  });

  it("names an error that is not JSON by its status", async () => {
    const port = await serve((_req, res) => res.writeHead(500).end("oops"));
    await expect(new BackendClient(port, "t").requestLong("GET", "/x")).rejects.toThrow("backend_500");
  });
});
