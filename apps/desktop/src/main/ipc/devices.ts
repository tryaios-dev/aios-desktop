import { z } from "zod";
import { DeviceGrants, DeviceId, PairedDevice, Pairing, PhoneChanges, Phones } from "@aios/bridge-contract";
import type { Handler } from "./index.js";

const device = (id: unknown) => `/devices/${DeviceId.parse(id)}`;
const requestId = (id: unknown) =>
  `/devices/pairing/${encodeURIComponent(
    z
      .string()
      .regex(/^[A-Za-z0-9_-]{1,64}$/)
      .parse(id),
  )}`;
const grants = (value: unknown) => DeviceGrants.strict().parse(value);

/** Phones and tablets (ADR 0023). The pairing secret stays in the backend: the window gets the QR
 * as a picture only. Every argument is checked here before it reaches the backend. */
export const devicesHandlers: Record<string, Handler> = {
  "devices.status": async (b) => Phones.parse(await b.client.request("GET", "/devices")),
  "devices.changes": async (b) => PhoneChanges.parse(await b.client.request("GET", "/devices/changes")),
  "devices.setAccess": async (b, enabled) =>
    Phones.parse(await b.client.request("PUT", "/devices/access", { enabled: z.boolean().parse(enabled) })),
  "devices.setLock": async (b, locked) =>
    Phones.parse(await b.client.request("PUT", "/devices/lock", { locked: z.boolean().parse(locked) })),
  // Remote access (MOB-CONN-01): `confirmed` is set by the window after it explained the relay.
  "devices.setRemote": async (b, enabled, confirmed) =>
    Phones.parse(
      await b.client.request("PUT", "/devices/remote", {
        enabled: z.boolean().parse(enabled),
        confirmed: z.boolean().default(false).parse(confirmed),
      }),
    ),
  // The system asks the person for an approval; that can take as long as they need.
  "devices.addFirewall": async (b) => Phones.parse(await b.client.requestLong("POST", "/devices/firewall")),
  "devices.removeFirewall": async (b) => Phones.parse(await b.client.requestLong("DELETE", "/devices/firewall")),
  "devices.openPairing": async (b) => Pairing.parse(await b.client.request("POST", "/devices/pairing")),
  "devices.pairing": async (b) => Pairing.parse(await b.client.request("GET", "/devices/pairing")),
  "devices.closePairing": async (b) => {
    await b.client.request("DELETE", "/devices/pairing");
  },
  "devices.approve": async (b, id, value) => {
    const path = `${requestId(id)}/approve`;
    return PairedDevice.parse(await b.client.request("POST", path, grants(value)));
  },
  "devices.reject": async (b, id) => {
    await b.client.request("POST", `${requestId(id)}/reject`);
  },
  "devices.setPermissions": async (b, id, value) => {
    const path = `${device(id)}/permissions`;
    await b.client.request("PUT", path, grants(value));
  },
  "devices.disconnect": async (b, id) => {
    await b.client.request("POST", `${device(id)}/disconnect`);
  },
  "devices.remove": async (b, id) => {
    await b.client.request("DELETE", device(id));
  },
};
