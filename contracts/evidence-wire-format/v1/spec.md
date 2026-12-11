# Evidence Wire Format v1

| Item | Value |
| --- | --- |
| Version | 1 |
| Status | draft; golden vectors generated (F-02); frozen when the technical reviewer adds `FROZEN` |
| Extension rule | Later versions add optional fields only; semantics never change. |
| Freezes | week 2, by ticket F-02 (golden vectors + `FROZEN`) |
| Owner of the code | Evidence writer (`services/evidence-writer`, Python) and independent verifier (`apps/verifier-cli`, TypeScript); canonical JSON and hashing in `aios_common.canonical` |
| Schemas | `event.schema.json`, `checkpoint.schema.json`, `export-manifest.schema.json` |

## 1 Purpose

The byte-exact format of the evidence log: append-only, hash-chained events, signed
checkpoints, streams, epochs, branches, commitments and the export bundle. Two independent
implementations (writer in Python, verifier in TypeScript sharing no code) must produce and
accept the same bytes. The log is content-free: it proves *that* and *what exactly* happened
by hash, never stores the content itself.

## 2 Conventions (normative)

| Item | Rule |
| --- | --- |
| Canonical JSON | RFC 8785 (JCS). Every hashed or signed object is serialised with JCS; UTF-8, no BOM, no trailing newline. |
| Numbers | Integers only, `0 ≤ n ≤ 2^53−1`. No floats anywhere in this format. |
| Digest | SHA-256, written as 64 lowercase hex characters. |
| Domain separation | `H(tag, bytes) = SHA-256( UTF-8(tag) ‖ 0x00 ‖ bytes )`. Tags listed in section 9. |
| Signatures | Ed25519 (RFC 8032, pure, not Ed25519ph). Signature = 64 bytes, base64url without padding. |
| Public key | 32 raw bytes, base64url without padding. `key_id = H("aios/key/v1/ed25519", raw_public_key)`. |
| Binary in JSON | base64url without padding (RFC 4648 §5). |
| Time | RFC 3339 UTC with milliseconds and `Z`, e.g. `2026-10-28T09:15:02.123Z`. Informative only; order is `seq`. |
| Identifiers | `stream_id`: UUID (any version) in lowercase 8-4-4-4-12 form. |

Forward compatibility: additive changes keep `"v": 1`. v1 writers emit only the fields defined
here; readers accept and hash unknown fields and ignore their meaning (schemas therefore allow
additional properties). An unknown field never changes the meaning of a known one.

A reader re-serialises every parsed object with JCS and rejects it if the bytes differ from
the bytes it received (`E_NONCANONICAL`).

## 3 Concepts

- **Stream**: one evidence log with a stable `stream_id`, created with the store.
- **Event**: one record; `seq` starts at 0 and increases by exactly 1; each event names the hash
  of its predecessor.
- **Epoch**: integer starting at 1. It increases by exactly 1 on restore or signing-key
  rotation, and only through a `continuation` event (section 6).
- **Checkpoint**: a signed statement "the tip of stream S at seq N is hash H", made with the
  signing key of the current epoch.
- **Branch**: two or more distinct events in one stream with the same `prev_hash`. Each branch
  can be valid on its own (e.g. a restore on a new device while the old device kept writing).
- **Commitment**: a hiding hash binding an event to exact model input or output bytes.

## 4 Event

```json
{
  "v": 1,
  "stream_id": "…",
  "epoch": 1,
  "seq": 42,
  "prev_hash": "<64 hex>",
  "time": "2026-10-28T09:15:02.123Z",
  "type": "inference_completed",
  "body": { }
}
```

- `event_hash = H("aios/evidence/v1/event", JCS(event))`. `event_hash` is not a field of the
  event; it is computed (the writer may store it in a column for indexing).
- `seq = 0` (genesis): `prev_hash` is 64 zeros, `epoch = 1`, `type = "store_created"`.
- `seq > 0`: `prev_hash` = `event_hash` of an event with `seq − 1` in the same stream.
- `epoch` of an event ≥ `epoch` of its predecessor; it may only increase on a `continuation`
  event, by exactly 1.
- `body` is an object whose fields are defined per `type` (section 5). It must not contain
  message text, titles, file names, prompts, model output or any secret.

## 5 Event types (v1 registry)

| type | body fields (all required unless marked ?) |
| --- | --- |
| `store_created` | `signing_key` (public key, b64url), `key_id`, `app_version` |
| `recovery_package_written` | `package_id`, `package_digest` (H over the package file bytes, tag `aios/recovery/v1/file`) |
| `recovery_key_issued` | `package_id` (records that the key was shown once; never the key) |
| `continuation` | see section 6 |
| `project_created` | `project_id`, `classification` |
| `conversation_created` | `conversation_id`, `project_id`, `classification` |
| `inference_completed` | `conversation_id`, `message_id`, `provider` (`local`\|`company`\|`resource`), `model_id`, `input_commitment`, `output_commitment`, `tokens_in`, `tokens_out`, `status` (`ok`\|`cancelled`\|`error`) |
| `disclosure_confirmed` | `conversation_id`, `provider`, `classification` (explicit user confirmation before a Company or linked-resource call; `resource` is a cloud model the user linked on the Resources page) |
| `model_installed` | `model_id`, `artefact_sha256`, `catalogue_issued_at` |
| `project_exported` / `project_imported` | `project_id`, `package_id`, `manifest_digest` |
| `evidence_exported` | `export_id`, `to_seq`, `tip_hash`, `manifest_digest`?, `scope`? (`project`\|`range`) |

The backend also records `project_reclassified`, `project_deleted`, `conversation_deleted`,
`provider_changed` and `refusal` (ADR 0010). Their bodies follow the same content-free rule.

Web search (ADR 0019) adds `web_search`, one per search sent to the linked search service:
`conversation_id`, `provider` (`staan`\|`brave`), `status` (`ok`, or why it did not run, such as
`search_key_rejected`) and `results` (the number of pages it returned). Never the search words.
Asking the conversation's model for search words is an `inference_completed` with `purpose`
`search_words`.

Prompt masking (optional fields): an `inference_completed` or `media_requested` for a linked
resource whose request was masked carries one integer field per kind of detail hidden,
`masked_<category>` (for example `masked_email`, `masked_iban`, `masked_term`): counts only,
never a value, a placeholder or masked text. The fields are absent when nothing was masked and for
the local model and the company server. The input commitment covers the masked bytes sent.

`project_id`, `conversation_id`, `message_id`, `package_id`, `export_id`: UUID strings.
`classification`: `restricted` \| `internal` \| `public`.

Later versions may add event types and optional body fields. A v1 verifier verifies the chain,
hashes and signatures of events of unknown type and reports them as `unknown_type`; it does not
fail on them.

## 6 Continuation (restore and key rotation)

Body: `reason` (`restore`\|`key_rotation`), `previous_epoch`, `resumed_from` (`{seq, event_hash}`
of the last event present in the restored or current log, equal to `prev_hash`),
`last_checkpoint` (`{seq, event_hash}` of the last checkpoint present; the tip itself when there
is none), `signing_key`, `key_id` (the key of the new epoch), `previous_key_id`? (the key of
`previous_epoch`).

- The event has `epoch = previous_epoch + 1` and is the first event of that epoch. Only the
  writer writes it; an intent of type `continuation` is refused.
- **Restore always rotates the key** (MVP 9.2, M-16): the restored installation generates a new
  signing key, declared by the continuation.
- **Handover checkpoint**: the writer signs two checkpoints over the continuation event: one with
  the **old** key (the key of `previous_epoch`), then one with the new key. Every later checkpoint
  uses the new key. This hands trust from the old key to the new one inside the chain.
- On `restore` the old device may have written events after the backup; the result is a
  branch at `resumed_from`. The verifier reports both branches; neither is an error by itself.

## 7 Checkpoint

```json
{ "v": 1, "stream_id": "…", "epoch": 1, "seq": 42, "event_hash": "<64 hex>",
  "time": "…", "key_id": "<64 hex>", "sig": "<b64url>" }
```

- `sig = Ed25519(signing_key, H("aios/evidence/v1/checkpoint", JCS(checkpoint without "sig")))`
  — the 32-byte digest is the signed message.
- `key_id` must be the key declared for `epoch` by `store_created` (epoch 1) or by the
  `continuation` that opened the epoch. Exception (section 6): a checkpoint whose `seq` is a
  `continuation` event may instead be signed with the key of the previous epoch.
- When: after every 100 events, or on the next append once 5 minutes have passed with new
  events, at clean shutdown, before an evidence export and after every `continuation` (P-3).

## 8 Commitments

`commitment = H(tag, nonce ‖ bytes)` with a fresh 32-byte random `nonce` per commitment.

| tag | bytes |
| --- | --- |
| `aios/evidence/v1/commit/input` | JCS of `{"model": <model_id>, "messages": [{"role", "content"}…]}` exactly as the context builder sent to the gateway |
| `aios/evidence/v1/commit/output` | UTF-8 bytes of the complete assistant message as saved in `chats.db` |

The nonce is stored with the message in the encrypted `chats.db`, never in evidence. Anyone
holding content + nonce can prove the binding; the evidence log alone reveals nothing, even for
short or guessable content.

## 9 Domain tags (v1)

`aios/evidence/v1/event`, `aios/evidence/v1/checkpoint`, `aios/evidence/v1/commit/input`,
`aios/evidence/v1/commit/output`, `aios/evidence/v1/export`, `aios/key/v1/ed25519`.

## 10 Export bundle

A ZIP with exactly four entries (stored or deflate, no encryption, no directories, no
symlinks, UTF-8 names; readers reject any other entry and enforce the sizes in the manifest
while inflating):

- `manifest.json` (`export-manifest.schema.json`): stream, range, tip, all public keys per epoch,
  `{path, size_bytes, sha256}` of `events.jsonl` and `checkpoints.jsonl`, the export scope, the
  checkpoints included and the custody statement (MVP 9.2).
- `manifest.sig.json` (`manifest-signature.schema.json`): `{"v": 1, "key_id": …, "sig": …}`,
  where `sig = Ed25519(key, H("aios/evidence/v1/export", JCS(manifest)))` with the key of the
  epoch of the tip. This makes the manifest a signed statement of what the export must contain.
- `events.jsonl`: one JCS event per line, LF-terminated, in `seq` order.
- `checkpoints.jsonl`: one JCS checkpoint per line, in the order they were written; the last one
  covers `to_seq`.

v1 exports always run from genesis (`from_seq = 0`) to the tip at export time, so every chain
link can be checked. The scope (question 7) only names which events the user asked for:
`{"kind": "project", "project_id", "first_seq", "last_seq"}`,
`{"kind": "date_range", "from", "to", "first_seq", "last_seq"}` or
`{"kind": "stream", "first_seq", "last_seq"}`. The other events in the range come along; they are
content-free already.

`custody` is `"self-custodied Local, no anchor"` in Phase 1a.

`manifest_digest = H("aios/evidence/v1/export", JCS(manifest))` is recorded in the
`evidence_exported` event.

Several bundles of the same stream can be verified together (for example the export of a restored
device and of the original device); that is how branches are found.

## 11 Verification and verdicts

The verifier prints exactly one verdict (MVP 9.2, M-13, AC-13), plus error codes and warnings:

| Verdict | When |
| --- | --- |
| `intact` | Every check passes; one chain. |
| `altered` | A hash, link or signature fails: `E_SCHEMA`, `E_NONCANONICAL`, `E_PREV_MISMATCH`, `E_EPOCH`, `E_SEQ_GAP`, `E_BAD_SIG`, `E_CHECKPOINT_MISMATCH`, `E_MANIFEST_SIG`, `E_FILE_DIGEST`. |
| `truncated` | The events stop before the manifest's `to_seq` / `tip_hash` while every event present still verifies (`E_TRUNCATED`). |
| `branched` | Two valid events share one `prev_hash` (in one bundle or across bundles of the same stream). |
| `unknown_signer` | A checkpoint or the manifest names a `key_id` that is not the key the chain declares for that epoch, or the epoch-1 key differs from `--expect-key` (`E_UNKNOWN_SIGNER`). Whether the signature itself verifies under the named key does not matter. |

Precedence when several apply: `altered`, then `unknown_signer`, then `truncated`, then
`branched`, then `intact`.

| Code | Condition |
| --- | --- |
| `E_SCHEMA` | Object invalid against its schema, or `v` ≠ 1, or an unexpected ZIP entry |
| `E_NONCANONICAL` | Bytes differ from JCS re-serialisation |
| `E_PREV_MISMATCH` | `prev_hash` does not match the event with `seq − 1` |
| `E_SEQ_GAP` | Missing `seq` between genesis and the last event present |
| `E_EPOCH` | Epoch decreases, jumps by >1, or increases on a non-continuation event |
| `E_BAD_SIG` | Checkpoint signature does not verify |
| `E_UNKNOWN_SIGNER` | Checkpoint or manifest `key_id` not declared for its epoch (section 7) |
| `E_CHECKPOINT_MISMATCH` | Checkpoint `event_hash` differs from the computed hash at `seq` |
| `E_MANIFEST_SIG` | `manifest.sig.json` does not verify |
| `E_TRUNCATED` | Manifest `to_seq`/`tip_hash` not present in the events |
| `E_FILE_DIGEST` | `events.jsonl` or `checkpoints.jsonl` size or sha256 differs from the manifest and truncation does not explain it |

Warnings: `W_UNSIGNED_TAIL` (events after the last checkpoint; reported, not a failure) and
`W_UNKNOWN_TYPE` (an event type not in the v1 registry; it is still hashed, linked and covered
by signatures, per the extension rule).

Readings fixed by the reference verifier (`apps/verifier-cli`, F-04), normative for v1:
- A missing `seq` (`E_SEQ_GAP`) is `altered`, not `truncated`: truncation only removes events
  from the end.
- An event present at `to_seq` whose hash differs from `tip_hash` is `altered`
  (`E_CHECKPOINT_MISMATCH`), not `truncated`: the event is there but is not the signed one.
- A size/sha256 mismatch of a data file is explained by truncation only when the events are a
  prefix that verifies and every checkpoint, including those beyond the last event, still
  verifies under the manifest's keys; otherwise `E_FILE_DIGEST`.
- The handover checkpoint over a `continuation` is signed by the previous epoch's key; it is
  not `unknown_signer` (section 7).
- Each file appears once in the ZIP and each epoch once in `manifest.keys`; anything else is
  `E_SCHEMA`.
Golden vectors (F-02) are in `golden-vectors/`, one folder per case with the expected verdict.

## 12 Spec check

- [ ] MVP 9.2 / Master 9.3: confirm the minimum field list of event, checkpoint and export.
- [ ] Confirm the event-type list and names against the spec (`store_created`,
  `recovery_package_written`, `recovery_key_issued` are named in the developer brief).
- [ ] GV-01, GV-02, M-11, M-12, M-13: confirm verifier outputs and the trust anchor for epoch 1.
- [ ] Confirm the canonical JSON choice once `packages/py/aios-wire` exists (not in this repo
  yet); this draft assumes RFC 8785.

## 13 Open questions — PROPOSED, confirm against open question list (1, 6–13)

- **P-1 Canonicalisation.** PROPOSED: RFC 8785 JCS, integers only. Mature implementations in
  both languages; integers-only removes JCS's float edge cases.
- **P-2 Hiding commitments.** PROPOSED: 32-byte random nonce per commitment, stored only in
  `chats.db`. Without a nonce, short answers could be confirmed by guessing.
- **P-3 Checkpoint frequency.** PROPOSED: 100 events / 5 minutes / shutdown / export /
  continuation.
- **P-4 Trust anchor.** PROPOSED: epoch-1 key is taken from `store_created` and the verifier
  prints its `key_id`; an auditor compares it out of band (optionally `--expect-key <key_id>`).
- **P-5 Restore rotates the key.** DECIDED (MVP 9.2 wins over the earlier proposal): restore
  increments the epoch and generates a new signing key; the recovered key signs the handover
  checkpoint (section 6).
- **P-6 Content-free bodies.** PROPOSED: IDs, classifications, digests and counts only; no
  names or titles.
- **P-7 Unknown event types.** PROPOSED: allowed in later versions; v1 verifiers verify and
  report them, never fail.
