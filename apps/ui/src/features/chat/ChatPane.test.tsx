import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/overlays";
import { api } from "@/lib/api";
import { useStore } from "@/lib/store";
import type { Conversation, InstalledModel, Message, Project } from "@/lib/types";
import { ChatPane } from "./ChatPane";

const MODEL: InstalledModel = {
  id: "light",
  catalogue_entry_id: "light",
  name: "MiniCPM5 2B",
  file_path: "light.gguf",
  artifact_digest: "x",
  size_bytes: 1,
  context_length: 16384,
  licence: "Apache-2.0",
  tier: "small",
  installed_at: "2026-12-02T10:00:00Z",
  source: "download",
};

const PROJECT = { id: "p1", name: "Test", classification: "restricted", archived: false } as unknown as Project;

const BASE: Conversation = {
  id: "c1",
  project_id: "p1",
  title: "hi",
  classification_effective: "restricted",
  classification_source: "project",
  provider_mode: "local",
  current_provider: "local",
  model_id: "light",
  archived: false,
  created_at: "2026-12-07T10:00:00Z",
  updated_at: "2026-12-07T10:00:00Z",
};

const MESSAGES: Message[] = [
  {
    id: "u1",
    conversation_id: "c1",
    role: "user",
    content: "Tell me a fact",
    classification_effective: "restricted",
    classification_source: "project",
    status: "complete",
    provider: "local",
    model_id: null,
    prompt_tokens: 0,
    completion_tokens: 0,
    created_at: "2026-12-07T10:00:00Z",
  },
  {
    id: "a1",
    conversation_id: "c1",
    role: "assistant",
    content: "There are more trees than stars.",
    classification_effective: "restricted",
    classification_source: "project",
    status: "complete",
    provider: "local",
    model_id: "light",
    prompt_tokens: 0,
    completion_tokens: 0,
    created_at: "2026-12-07T10:00:05Z",
  },
];

const initial = useStore.getState();

globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

// jsdom lays nothing out: give the thread a height so "the bottom" means something.
const scrollHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => 1000 });
  vi.spyOn(api.conversations, "load").mockImplementation(() => undefined as never);
  useStore.setState({ installedModels: [MODEL], messages: MESSAGES });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  if (scrollHeight) Object.defineProperty(HTMLElement.prototype, "scrollHeight", scrollHeight);
  useStore.setState(initial, true);
});

function pane(conversation: Conversation) {
  return (
    <MemoryRouter>
      <TooltipProvider>
        <ChatPane conversation={conversation} project={PROJECT} />
      </TooltipProvider>
    </MemoryRouter>
  );
}

describe("switching where a conversation runs", () => {
  it("marks a switch with a short line: the model and the time", () => {
    const moved = {
      ...BASE,
      current_provider: "resource" as const,
      moves: [
        {
          to: "resource" as const,
          at: "2026-12-07T10:01:00Z",
          model_id: "claude-sonnet-5-5",
          model_name: "Claude Sonnet 5.5",
        },
      ],
    };
    render(pane(moved));
    const line = screen.getByRole("separator", { name: /Switched to Claude Sonnet 5\.5/ });
    expect(line.textContent).toMatch(/Switched to Claude Sonnet 5\.5 · \d{1,2}:\d{2}/);
    expect(screen.queryByText(/its history was sent/)).toBeNull();
  });

  it("marks a switch back to this computer the same way", () => {
    const back = { ...BASE, moves: [{ to: "local" as const, at: "2026-12-07T10:02:00Z" }] };
    render(pane(back));
    const line = screen.getByRole("separator", { name: /Switched back to this computer/ });
    expect(line.textContent).toMatch(/Switched back to this computer · \d{1,2}:\d{2}/);
    expect(screen.queryByText(/nothing was sent/)).toBeNull();
  });

  it("scrolls down to the new line when the conversation switches", () => {
    const { container, rerender } = render(pane(BASE));
    const thread = container.querySelector(".overflow-y-auto") as HTMLElement;
    thread.scrollTop = 0;
    const moved = {
      ...BASE,
      current_provider: "resource" as const,
      moves: [
        {
          to: "resource" as const,
          at: "2026-12-07T10:01:00Z",
          model_id: "claude-sonnet-5-5",
          model_name: "Claude Sonnet 5.5",
        },
      ],
    };
    rerender(pane(moved));
    expect(thread.scrollTop).toBe(1000);
  });
});
