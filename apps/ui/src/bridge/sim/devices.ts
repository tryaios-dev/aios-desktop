/**
 * Phones and tablets in the browser preview: one sample phone, in the backend's shapes
 * (services/backend/aios_backend/apps/devices). Nothing here opens a network or pairs a real phone.
 *
 * "Pair a phone" shows a sample QR picture; a few seconds later a sample phone asks to pair, so the
 * matching code and Approve / Reject can be seen.
 */
import type { DeviceGrants, PairedDevice, Pairing, Phones } from "@aios/bridge-contract";

/** A sample QR picture. It holds the words "aios-pair:preview-only", not a pairing secret. */
const SAMPLE_QR =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAK4AAACuAQAAAACHdwtDAAAA+ElEQVR42u1XwQkDMQwTzQAZKat7pAwQcC07KS3ct+igNeEI/kTIku2DX8XCb6cnItocwMhvxFgPXMY304FkBKLmXkjiEhkVksSA1Y2QJvlRInGrGt0BiWdptEiyKJsNqU5w6qL2zg5bncxsc4uqQwt3IxVxEo8KSby+gDohXa1ig5MkhDWSKZYN1hKM150U6bwDlmaUZmRI+LQlDOoEXdlPWk7AlkhoZKFOJv1bLt5WEnGSVJCZdQSj7LEzLmxurpyANXe4n7ymj3Rns1rbSM4NNqUaxGok2Ua6Sb2z99jSaspGvNufZmK6/QRvuzR7i7DH/v9GP9NPzYk1bOFMZAwAAAAASUVORK5CYII=";
const WINDOW_S = 120;
const ASK_AFTER_MS = 4_000;

const fail = (code: string): never => {
  throw new Error(code);
};

export class SimDevices {
  #enabled = false;
  #locked = false;
  #firewall: Phones["firewall"] = "needed";
  #devices: PairedDevice[] = [
    {
      id: "5d".repeat(32),
      name: "Office phone",
      platform: "android",
      paired_at: new Date(Date.now() - 6 * 86_400_000).toISOString(),
      last_seen: new Date(Date.now() - 2 * 3_600_000).toISOString(),
      connected: false,
      path: null,
      projects: [],
      collections: [],
    },
  ];
  #pairing: Pairing = { state: "closed", qr: null, expires_at: null, request: null };
  #openedAt = 0;

  #status(): Phones {
    return {
      enabled: this.#enabled,
      locked: this.#locked,
      running: this.#enabled,
      addresses: this.#enabled ? 1 : 0,
      addresses_known: true,
      firewall: this.#firewall,
      // No relay is named in the preview (MOB-RLY-02): remote access is not offered.
      remote_available: false,
      remote: false,
      relay_hosts: [],
      devices: this.#devices.map((d) => ({ ...d, connected: this.#enabled && !this.#locked && d.connected })),
    };
  }

  #current(): Pairing {
    const p = this.#pairing;
    if (p.state !== "closed" && p.expires_at !== null && Date.now() / 1000 > p.expires_at) this.#close();
    else if (p.state === "open" && Date.now() - this.#openedAt > ASK_AFTER_MS) {
      this.#pairing = {
        ...p,
        state: "waiting",
        request: { request_id: "sim-request", name: "Sample phone", platform: "android", code: "482913" },
      };
    }
    return { ...this.#pairing };
  }

  #close() {
    this.#pairing = { state: "closed", qr: null, expires_at: null, request: null };
  }

  readonly status = async () => this.#status();
  /** The sample has no phone talking to it: the number never moves. */
  readonly changes = async () => ({ chats: 0 });
  readonly setAccess = async (enabled: boolean) => {
    this.#enabled = enabled;
    if (!enabled) this.#close();
    return this.#status();
  };
  /** The preview names no relay, so remote access cannot be switched on (as the backend). */
  readonly setRemote = async (enabled: boolean, _confirmed?: boolean) => {
    if (enabled) fail("remote_unavailable");
    return this.#status();
  };
  readonly setLock = async (locked: boolean) => {
    this.#locked = locked;
    if (locked) this.#close();
    return this.#status();
  };
  readonly addFirewall = async () => {
    this.#firewall = "added";
    return this.#status();
  };
  readonly removeFirewall = async () => {
    this.#firewall = "needed";
    return this.#status();
  };
  readonly openPairing = async () => {
    if (!this.#enabled) fail("phone_access_off");
    if (this.#locked) fail("phone_access_locked");
    this.#openedAt = Date.now();
    this.#pairing = { state: "open", qr: SAMPLE_QR, expires_at: Math.floor(Date.now() / 1000) + WINDOW_S, request: null };
    return this.#current();
  };
  readonly pairing = async () => this.#current();
  readonly closePairing = async () => {
    this.#close();
  };
  readonly approve = async (requestId: string, grants: DeviceGrants) => {
    const request = this.#current().request;
    if (!request || request.request_id !== requestId) return fail("no_request");
    const device: PairedDevice = {
      id: "7a".repeat(32),
      name: request.name,
      platform: request.platform,
      paired_at: new Date().toISOString(),
      last_seen: new Date().toISOString(),
      connected: true,
      path: "local",
      projects: [...grants.projects],
      collections: [...grants.collections],
    };
    this.#devices = [...this.#devices.filter((d) => d.id !== device.id), device];
    this.#close();
    return device;
  };
  readonly reject = async (requestId: string) => {
    if (this.#current().request?.request_id !== requestId) fail("no_request");
    this.#close();
  };
  readonly setPermissions = async (deviceId: string, grants: DeviceGrants) => {
    const d = this.#devices.find((x) => x.id === deviceId) ?? fail("device_not_found");
    d.projects = [...grants.projects];
    d.collections = [...grants.collections];
  };
  readonly disconnect = async (deviceId: string) => {
    const d = this.#devices.find((x) => x.id === deviceId) ?? fail("device_not_found");
    d.connected = false;
    d.path = null;
  };
  readonly remove = async (deviceId: string) => {
    if (!this.#devices.some((x) => x.id === deviceId)) fail("device_not_found");
    this.#devices = this.#devices.filter((x) => x.id !== deviceId);
  };
}
