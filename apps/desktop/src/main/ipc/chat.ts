import { z } from "zod";
import {
  AttachmentIds,
  Conversation,
  ConversationPatch,
  ConversationSummary,
  ContinueExchange,
  EvidenceCheckpoint,
  EvidenceEvent,
  EvidenceExport,
  EvidenceExportInput,
  EvidenceStatus,
  EvidenceStream,
  Exchange,
  GenerationState,
  Id,
  ModelName,
  KnowledgeCheck,
  KnowledgeIds,
  KnowledgeMode,
  MaskChoice,
  MaskCopyId,
  MaskPreview,
  MaskPreviewInput,
  MaskRecord,
  Message,
  Provider,
  ProvidersStatus,
  SearchHit,
  SearchRun,
  SearchSuggestion,
} from "@aios/bridge-contract";
import { pickSaveTarget } from "./dialogs.js";
import type { Handler } from "./index.js";

const conv = (id: unknown) => `/conversations/${Id.parse(id)}`;
// Details sent as they are this time only (prompt masking, Review). Content: never logged.
const SendOnce = z.array(z.string().min(1).max(2000)).max(200).optional();
// One question's web search, as the backend named it.
const SearchId = z.string().min(1).max(64).regex(/^[A-Za-z0-9-]+$/);
// The request the person was shown, with parts of documents (Document masking B12).
const PreparedId = SearchId.optional();

/** Conversations and messages. Message text passes through main and is never logged. */
export const chatHandlers: Record<string, Handler> = {
  "conversations.list": async (b, projectId) =>
    z.array(Conversation).parse(await b.client.request("GET", `/projects/${Id.parse(projectId)}/conversations`)),
  "conversations.create": async (b, projectId, title) =>
    Conversation.parse(
      await b.client.request("POST", `/projects/${Id.parse(projectId)}/conversations`, {
        title: z.string().max(500).optional().parse(title) ?? null,
      }),
    ),
  "conversations.update": async (b, id, patch) =>
    Conversation.parse(await b.client.request("PATCH", conv(id), ConversationPatch.parse(patch))),
  "conversations.remove": async (b, id) => {
    await b.client.request("DELETE", conv(id));
  },
  "conversations.setProvider": async (b, id, to, confirmed, resourceId, modelId) =>
    Conversation.parse(
      await b.client.request("POST", `${conv(id)}/provider`, {
        to: Provider.parse(to),
        confirmed: z.boolean().parse(confirmed),
        resource_id: resourceId === undefined ? null : Id.parse(resourceId),
        model_id: modelId === undefined ? null : ModelName.parse(modelId),
      }),
    ),
  "conversations.messages": async (b, id) =>
    z.array(Message).parse(await b.client.request("GET", `${conv(id)}/messages`)),
  "conversations.send": async (b, id, text, knowledgeIds, allowed, sendOnce, mode, searchId, attachmentIds, preparedId) => {
    const search = SearchId.optional().parse(searchId ?? undefined);
    const prepared = PreparedId.parse(preparedId ?? undefined);
    return Exchange.parse(
      await b.client.requestLong("POST", `${conv(id)}/messages`, {
        text: z.string().min(1).max(200_000).parse(text),
        knowledge_ids: KnowledgeIds.parse(knowledgeIds) ?? [],
        allowed: z.boolean().optional().parse(allowed) ?? false,
        send_once: SendOnce.parse(sendOnce) ?? [],
        knowledge_mode: KnowledgeMode.optional().parse(mode) ?? null,
        ...(search ? { search_id: search } : {}),
        attachment_ids: AttachmentIds.parse(attachmentIds ?? undefined) ?? [],
        ...(prepared ? { prepared_id: prepared } : {}),
      }),
    );
  },
  // Web search: the model suggests words (nothing is searched), then only the checked words go.
  "conversations.searchSuggest": async (b, id, input) => {
    const body = z
      .object({
        text: z.string().min(1).max(200_000),
        searchId: SearchId.optional(),
        allowed: z.boolean().optional(),
        sendOnce: SendOnce,
        knowledgeIds: KnowledgeIds,
      })
      .strict()
      .parse(input);
    return SearchSuggestion.parse(
      await b.client.requestLong("POST", `${conv(id)}/search/suggest`, {
        text: body.text,
        ...(body.searchId ? { search_id: body.searchId } : {}),
        allowed: body.allowed ?? false,
        send_once: body.sendOnce ?? [],
        knowledge_ids: body.knowledgeIds ?? [],
      }),
    );
  },
  "conversations.searchRun": async (b, id, searchId, words) =>
    SearchRun.parse(
      await b.client.requestLong("POST", `${conv(id)}/search/run`, {
        search_id: SearchId.parse(searchId),
        words: z.array(z.string().min(1).max(200)).min(1).max(3).parse(words),
      }),
    ),
  "conversations.regenerate": async (b, id, allowed, knowledgeIds, sendOnce, mode, searchId, preparedId) => {
    const search = SearchId.optional().parse(searchId ?? undefined);
    const prepared = PreparedId.parse(preparedId ?? undefined);
    return Exchange.parse(
      await b.client.requestLong("POST", `${conv(id)}/regenerate`, {
        allowed: z.boolean().optional().parse(allowed) ?? false,
        knowledge_ids: KnowledgeIds.parse(knowledgeIds) ?? [],
        send_once: SendOnce.parse(sendOnce) ?? [],
        knowledge_mode: KnowledgeMode.optional().parse(mode) ?? null,
        ...(search ? { search_id: search } : {}),
        ...(prepared ? { prepared_id: prepared } : {}),
      }),
    );
  },
  "conversations.startCheck": async (b, id, messageId) =>
    KnowledgeCheck.parse(await b.client.request("POST", `${conv(id)}/checks`, { message_id: Id.parse(messageId) })),
  "conversations.checks": async (b, id) =>
    z.array(KnowledgeCheck).parse(await b.client.request("GET", `${conv(id)}/checks`)),
  "conversations.addAnswer": async (b, id, messageId, added) =>
    Message.parse(
      await b.client.request("PUT", `${conv(id)}/messages/${Id.parse(messageId)}/added`, {
        added: z.boolean().parse(added),
      }),
    ),
  "conversations.stopCheck": async (b, id, checkId) =>
    KnowledgeCheck.parse(await b.client.request("POST", `${conv(id)}/checks/${Id.parse(checkId)}/stop`)),
  "conversations.continueLocally": async (b, id, input) => {
    const body = z
      .union([
        z.object({ partialMessageId: Id }).strict(),
        z.object({ text: z.string().min(1).max(200_000) }).strict(),
      ])
      .parse(input);
    return ContinueExchange.parse(
      await b.client.requestLong(
        "POST",
        `${conv(id)}/continue-locally`,
        "partialMessageId" in body ? { partial_message_id: body.partialMessageId } : { text: body.text },
      ),
    );
  },
  "conversations.maskingPreview": async (b, id, input) =>
    MaskPreview.parse(await b.client.request("POST", `${conv(id)}/masking/preview`, MaskPreviewInput.parse(input))),
  "conversations.maskingChoice": async (b, id, value, choice) => {
    await b.client.request("PUT", `${conv(id)}/masking/choices`, {
      value: z.string().min(1).max(2000).parse(value),
      choice: MaskChoice.parse(choice),
    });
  },
  "conversations.maskingCopy": async (b, id, copy, hide) => {
    await b.client.request("PUT", `${conv(id)}/masking/copies`, { id: MaskCopyId.parse(copy), hide: z.boolean().parse(hide) });
  },
  "conversations.maskingRecord": async (b, id, messageId) =>
    MaskRecord.parse(await b.client.request("GET", `${conv(id)}/messages/${Id.parse(messageId)}/masking`)),
  "conversations.generation": async (b, id) =>
    GenerationState.parse(await b.client.request("GET", `${conv(id)}/generation`)),
  "conversations.stop": async (b, id) => Message.parse(await b.client.request("POST", `${conv(id)}/stop`)),
  "conversations.summary": async (b, id) =>
    ConversationSummary.nullable().parse(await b.client.request("GET", `${conv(id)}/summary`)),
  "conversations.providers": async (b) => ProvidersStatus.parse(await b.client.request("GET", "/providers/status")),
};

export const searchHandlers: Record<string, Handler> = {
  "search.query": async (b, q, workspaceId) => {
    const query = encodeURIComponent(z.string().max(200).parse(q));
    const scope = workspaceId === undefined ? "" : `&workspace_id=${Id.parse(workspaceId)}`;
    return z.array(SearchHit).parse(await b.client.request("GET", `/search?q=${query}${scope}`));
  },
};

export const evidenceHandlers: Record<string, Handler> = {
  "evidence.list": async (b, projectId) => {
    const query = projectId === undefined ? "" : `?project_id=${Id.parse(projectId)}`;
    return z.array(EvidenceEvent).parse(await b.client.request("GET", `/evidence${query}`));
  },
  "evidence.status": async (b) => EvidenceStatus.parse(await b.client.request("GET", "/evidence/status")),
  "evidence.stream": async (b) => EvidenceStream.parse(await b.client.request("GET", "/evidence/stream")),
  "evidence.checkpoints": async (b) =>
    z.array(EvidenceCheckpoint).parse(await b.client.request("GET", "/evidence/checkpoints")),
  /** The user picks where; the writer builds and signs the bundle (F-07); the backend writes it. */
  "evidence.export": async (b, input) => {
    const what = EvidenceExportInput.parse(input);
    const day = new Date().toISOString().slice(0, 10);
    const target = await pickSaveTarget("Export evidence", `aios-evidence-${day}.zip`, "zip");
    if (!target) return null;
    return EvidenceExport.parse(
      await b.client.request("POST", "/evidence/export", { ...what, path: target, confirmed: true }),
    );
  },
};
