# Network Allowlist v2

| Item | Value |
| --- | --- |
| Version | 2 |
| Status | **draft**, for review (MOB-ARC-06: reviewed before any connector code is merged) |
| Extension rule | Later versions add optional fields only; semantics never change. |
| Builds on | [v1](../v1/spec.md). The HTTPS flows of v1 and their rules are unchanged and stay in `../v1/allowlist.json`. |
| Decision record | [ADR 0023](../../../docs/adr/0023-mobile-connector.md) |
| Owner of the code | connector (`services/connector/`); the firewall rule: `aios_common/platforms/` |
| Files | `links.json` (data), `links.schema.json`, `golden-vectors/link-cases.json` (allow/deny decisions, written with the connector's first tests) |
| Spec | AIOS Mobile and Desktop Connectivity v1.1: D2 (allowlist row), MOB-CONN-01, MOB-CONN-02, MOB-RLY-02, C7 |

## 1 Why a new version

v1 lists only outbound HTTPS flows to named hosts. The device link is different: it is UDP, both
ways, to phones that have no host name and change address. It cannot be written in v1's format,
so v2 adds a second list, **links**. A link is allowed only if it matches one entry and that
entry's condition holds. Anything else is refused.

## 2 Format

`{"version": 2, "links": [ … ]}`; each link:

| Field | Req. | Meaning |
| --- | --- | --- |
| `id` | yes | Stable link name: `device-link-local`, `device-link-relay` in v2 |
| `transport` | yes | `quic-udp`: QUIC with TLS 1.3, both ends prove an Ed25519 key |
| `client` | yes | `connector`: the only component that opens a link |
| `peers` | yes | `paired-devices`: only keys paired at this computer, plus, during an open pairing window, the phone that holds the QR secret |
| `addresses` | yes | `relay` (added as optional, rule 7): the organisation's relays and the direct paths found through them, only while remote access is on. `local-network`: on-link addresses only, meaning in the subnet of one of this computer's own network interfaces, or IPv6 link-local (fe80::/10). A private address that is not on-link (a mobile operator's 10.x address, a VPN's range) is **not** local |
| `relays` | with `relay` | `configured`: the relay hosts come from `operator.json` (`phone_relay_urls`), rule 7. Added in v2 as optional |
| `when` | yes | Human-readable trigger, checked in review and tests |

## 3 Enforcement rules

1. **Peers by key.** The connector accepts or dials only keys that the backend reports as paired
   and not removed or locked. An unknown key is closed before any request is read (MOB-PAIR-07).
2. **Local only.** With remote access off, and always for pairing, `addresses: local-network`
   holds. With `addresses: local-network` the connector offers, accepts and dials only
   on-link addresses (section 2), worked out again whenever the computer's networks change. A
   packet to or from any other address is not sent and not answered. The phone app does the same
   from its side: it offers only its Wi-Fi addresses. This closes the VAL-14 finding of the
   prototype, where the link also tried the phone's mobile-data address (10.90.x.x, a private
   range, so a range check alone would not have stopped it).
3. **No relay, no discovery service.** No iroh public relay, no publisher DNS, no pkarr. The
   publisher's host names may stay in the library but are never used; captures are the proof
   (VAL-13). The one exception is rule 7: the organisation's own relays, while remote access is on.
4. **No port mapping.** The link library is built without UPnP, NAT-PMP and PCP (ADR 0023). No
   setting can turn it on.
5. **Inbound on the computer.** The firewall admits the link only for `connector.exe`, UDP, from
   the local subnet. The rule is added once, with the user's administrator approval, when phone
   access is first switched on, and removed when it is switched off for good or AIOS is
   uninstalled (ADR 0023).
6. **Content-free refusals.** A refused peer or address writes one content-free log line: the
   link id, the first 8 hex of the key, the address kind (`private`, `public`, `relay`), never a
   full key or address.
7. **The relay, only when named and switched on.** `device-link-relay` is in effect only while
   phone access and remote access are both on **and** `operator.json` names a relay
   (`phone_relay_urls`: one or two `https://` DNS names on port 443, no path; one unacceptable
   address leaves out the whole list). Its hosts are the only relays the connector and the phone
   may contact, over HTTPS 443 and address discovery on UDP 7842; never an iroh public relay or
   discovery service (MOB-RLY-02). With no relay named, remote access is not offered, the backend
   sends `remote: false` (process-ipc v2, IPC-73), the phone's hello names no relay (device API
   v1, section 4), and rules 2 and 3 hold unchanged (MOB-CONN-02). Pairing never uses the relay.
   A phone that leaves the local network keeps the relays it was last told only until its next
   hello says otherwise (see section 6, P-3).

## 4 What comes later (not in v2)

The relay hosts themselves. When the operator is named (spec C2, MOB-RLY-02, MOB-RLY-04), the
hosts go into `operator.json` (or a release default), and the release review adds them to the
captures of VAL-13. Settings > Privacy and connections lists only the v1 HTTPS flows today; the
relay hosts are shown on the Phones and tablets page (`relay_hosts`).

## 5 Rejection rules for the file

The build fails if `links.json` is invalid against the schema, has duplicate `id`s, or names a
`client`, `peers` or `addresses` value the schema does not list.

## 6 Open points for review

- **P-1 What "local" means.** PROPOSED: on-link only (section 2), not "any private range". It
  also covers a network that hands out public addresses on its LAN, and it leaves out a VPN's
  range unless the computer is on that subnet itself.
- **P-2 Hotspot.** PROPOSED: the computer on a phone's hotspot counts as local (the prototype ran
  this way: 192.168.x addresses).
- **P-3 A phone away when remote access is switched off.** The phone learns that remote access is
  off at its next hello. Until it reaches the computer again it may still try the relay it was
  told, and fail there, because the computer no longer listens on it. PROPOSED: accept, or have
  the relay refuse keys of computers that left it (decided with the relay operator, MOB-RLY-05).
