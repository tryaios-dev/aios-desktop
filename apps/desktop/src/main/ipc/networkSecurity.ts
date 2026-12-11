import { z } from "zod";
import { NetworkHistory, NetworkState } from "@aios/bridge-contract";
import type { Handler } from "./index.js";

const FindingId = z.string().regex(/^[0-9a-f]{16}$/);
const finding = (id: unknown) => `/network-security/findings/${FindingId.parse(id)}`;

/** Network security: the backend reads this computer; main only passes the calls on. */
export const networkSecurityHandlers: Record<string, Handler> = {
  "networkSecurity.state": async (b) => NetworkState.parse(await b.client.request("GET", "/network-security")),
  "networkSecurity.check": async (b, findingId) =>
    NetworkState.parse(
      await b.client.request("POST", "/network-security/check", {
        finding_id: findingId === undefined || findingId === null ? null : FindingId.parse(findingId),
      }),
    ),
  "networkSecurity.seen": async (b) => {
    await b.client.request("POST", "/network-security/seen");
  },
  "networkSecurity.explain": async (b, findingId) =>
    NetworkState.parse(await b.client.request("POST", `${finding(findingId)}/explain`)),
  "networkSecurity.deleteFindings": async (b) => {
    await b.client.request("DELETE", "/network-security/findings");
  },
  "networkSecurity.setAdmin": async (b, on) =>
    NetworkState.parse(await b.client.request("POST", "/network-security/admin", { on: z.boolean().parse(on) })),
  "networkSecurity.history": async (b) =>
    NetworkHistory.parse(await b.client.request("GET", "/network-security/history")),
};
