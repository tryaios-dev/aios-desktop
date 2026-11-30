import { request as httpRequest } from "node:http";

/** Typed HTTP client from Electron main to the local API. Only main holds the token. */
export class BackendClient {
  readonly #base: string;
  readonly #port: number;
  readonly #token: string;

  constructor(port: number, token: string) {
    this.#base = `http://127.0.0.1:${port}`;
    this.#port = port;
    this.#token = token;
  }

  /** Like `request`, for calls that wait for a whole answer from the AI model (sending a
   * message, asking again). `fetch` gives up when no response has started after 300 seconds,
   * and a long document on a slow computer can take longer than that before the answer is
   * done; this waits as long as the backend works. Loopback only, like every call here. */
  async requestLong<T>(method: string, path: string, body?: unknown): Promise<T> {
    const payload = body === undefined ? undefined : JSON.stringify(body);
    const { status, text } = await new Promise<{ status: number; text: string }>((resolve, reject) => {
      const req = httpRequest(
        {
          host: "127.0.0.1",
          port: this.#port,
          path,
          method,
          headers: {
            Authorization: `Bearer ${this.#token}`,
            "Content-Type": "application/json",
            ...(payload === undefined ? {} : { "Content-Length": Buffer.byteLength(payload) }),
          },
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on("data", (c: Buffer) => chunks.push(c));
          res.on("end", () => resolve({ status: res.statusCode ?? 0, text: Buffer.concat(chunks).toString("utf8") }));
          res.on("error", reject);
        },
      );
      req.on("error", reject);
      if (payload !== undefined) req.write(payload);
      req.end();
    });
    if (status < 200 || status >= 300) throw new Error(codeOf(status, text));
    if (status === 204 || text === "") return undefined as T;
    return JSON.parse(text) as T;
  }

  /** Throws `Error(code)`: the backend's `{"error": code}`, else `backend_<status>`. */
  async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const res = await fetch(this.#base + path, {
      method,
      headers: { Authorization: `Bearer ${this.#token}`, "Content-Type": "application/json" },
      body: body === undefined ? null : JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await errorCode(res));
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }

  /** POST and hand back the raw response, for server-sent event streams. */
  async stream(path: string, body: unknown): Promise<Response> {
    return fetch(this.#base + path, {
      method: "POST",
      headers: { Authorization: `Bearer ${this.#token}`, "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(body),
    });
  }
}

function codeOf(status: number, text: string): string {
  try {
    const body: unknown = JSON.parse(text);
    if (body && typeof body === "object" && "error" in body && typeof body.error === "string") {
      if (/^[a-z][a-z0-9_]*$/.test(body.error)) return body.error;
    }
  } catch {
    /* not JSON */
  }
  return status === 422 ? "invalid_request" : `backend_${status}`;
}

async function errorCode(res: Response): Promise<string> {
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "error" in body && typeof body.error === "string") {
      if (/^[a-z][a-z0-9_]*$/.test(body.error)) return body.error;
    }
  } catch {
    /* not JSON */
  }
  return res.status === 422 ? "invalid_request" : `backend_${res.status}`;
}
