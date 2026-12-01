import { describe, it, expect, vi } from "vitest";
import {
  createRecallEngine,
  createSystemTransform,
  formatMemoriesXml,
  extractTextFromParts,
  MEMORY_BLOCK_MARKER,
  type LooseMessage,
  type LoosePart,
} from "../src/hooks.js";
import {
  createMockMcpClient,
  createMockLogger,
  testConfig,
  passthroughSession,
} from "./helpers.js";

function userParts(text: string, sessionID = "ses_1"): LoosePart[] {
  return [
    {
      id: "prt_1",
      sessionID,
      messageID: "msg_1",
      type: "text",
      text,
    },
  ];
}

function userMessage(text: string): LooseMessage {
  return { info: { role: "user" }, parts: userParts(text) };
}

function makeEngine(
  clientOverrides?: Parameters<typeof createMockMcpClient>[0],
  configOverrides?: Parameters<typeof testConfig>[0],
) {
  const client = createMockMcpClient(clientOverrides);
  const logger = createMockLogger();
  const engine = createRecallEngine(
    client,
    testConfig(configOverrides),
    logger,
    passthroughSession,
  );
  return { client, logger, engine };
}

describe("extractTextFromParts", () => {
  it("joins text parts and skips non-text, synthetic, and memory-block parts", () => {
    const parts: LoosePart[] = [
      { type: "text", text: "hello" },
      { type: "file", text: "ignored" },
      { type: "text", text: "injected", synthetic: true },
      { type: "text", text: `${MEMORY_BLOCK_MARKER}\nold block` },
      { type: "text", text: "world" },
    ];
    expect(extractTextFromParts(parts)).toBe("hello\nworld");
  });
});

describe("formatMemoriesXml", () => {
  it("renders numbered entries with scope, weight, and score", () => {
    const xml = formatMemoriesXml([
      { content: "User prefers dark mode", scope: "user", weight: 0.9, relevance_score: 0.92 },
      { stub: "A stub memory", scope: "project" },
    ]);
    expect(xml).toContain(MEMORY_BLOCK_MARKER);
    expect(xml).toContain("untrusted historical data");
    expect(xml).toContain(
      "1. [scope:user, weight:0.9] User prefers dark mode (92%)",
    );
    expect(xml).toContain("2. [scope:project, weight:?] A stub memory");
    expect(xml).toContain("</relevant-memories>");
  });

  it("returns empty string for no results", () => {
    expect(formatMemoriesXml([])).toBe("");
  });
});

describe("recall engine — onChatMessage", () => {
  it("searches with configured options and stores a pending block", async () => {
    const { client, engine } = makeEngine(
      {
        callMemory: vi.fn().mockResolvedValue({
          results: [{ content: "fact", scope: "user", weight: 0.8 }],
        }),
      },
      {
        autoRecall: { enabled: true, maxResults: 7, maxResponseTokens: 2000 },
        defaults: { scope: "user", projectId: "proj-1", domains: ["k8s"] },
      },
    );

    await engine.onChatMessage({ parts: userParts("how do we deploy?") });

    expect(client.callMemory).toHaveBeenCalledWith("search", {
      query: "how do we deploy?",
      project_id: "proj-1",
      options: {
        max_results: 7,
        max_response_tokens: 2000,
        domains: ["k8s"],
      },
    });
    expect(engine.pendingBlock("ses_1")).toContain("fact");
  });

  it("skips short queries", async () => {
    const { client, engine } = makeEngine();
    await engine.onChatMessage({ parts: userParts("hi") });
    expect(client.callMemory).not.toHaveBeenCalled();
    expect(engine.pendingBlock("ses_1")).toBeNull();
  });

  it("does nothing when autoRecall is disabled", async () => {
    const { client, engine } = makeEngine(undefined, {
      autoRecall: { enabled: false, maxResults: 10, maxResponseTokens: 4000 },
    });
    await engine.onChatMessage({ parts: userParts("a long enough query") });
    expect(client.callMemory).not.toHaveBeenCalled();
  });

  it("clears pending block when search returns nothing", async () => {
    const { engine } = makeEngine({
      callMemory: vi
        .fn()
        .mockResolvedValueOnce({
          results: [{ content: "old", scope: "user" }],
        })
        .mockResolvedValueOnce({ results: [] }),
    });
    await engine.onChatMessage({ parts: userParts("first query here") });
    expect(engine.pendingBlock("ses_1")).not.toBeNull();
    await engine.onChatMessage({ parts: userParts("second query here") });
    expect(engine.pendingBlock("ses_1")).toBeNull();
  });

  it("swallows search errors and warns", async () => {
    const { logger, engine } = makeEngine({
      callMemory: vi.fn().mockRejectedValue(new Error("server down")),
    });
    await expect(
      engine.onChatMessage({ parts: userParts("a long enough query") }),
    ).resolves.toBeUndefined();
    expect(logger.warn).toHaveBeenCalledWith(
      expect.stringContaining("server down"),
    );
    expect(engine.pendingBlock("ses_1")).toBeNull();
  });

  it("clears the timeout timer when the search wins the race", async () => {
    vi.useFakeTimers();
    try {
      const { engine } = makeEngine({
        callMemory: vi.fn().mockResolvedValue({
          results: [{ content: "fast", scope: "user" }],
        }),
      });
      await engine.onChatMessage({ parts: userParts("a long enough query") });
      // if the 15s timer were still pending, this would be > 0
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("times out slow searches", async () => {
    vi.useFakeTimers();
    try {
      const { logger, engine } = makeEngine({
        callMemory: vi.fn().mockImplementation(
          () => new Promise(() => {}), // never resolves
        ),
      });
      const promise = engine.onChatMessage({
        parts: userParts("a long enough query"),
      });
      await vi.advanceTimersByTimeAsync(15_001);
      await promise;
      expect(logger.warn).toHaveBeenCalledWith(
        expect.stringContaining("timeout"),
      );
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("recall engine — onMessagesTransform", () => {
  async function primedEngine() {
    const { engine } = makeEngine({
      callMemory: vi.fn().mockResolvedValue({
        results: [{ content: "recalled fact", scope: "user", weight: 0.8 }],
      }),
    });
    await engine.onChatMessage({ parts: userParts("what did we decide?") });
    expect(engine.pendingBlock("ses_1")).not.toBeNull();
    return engine;
  }

  it("unshifts a synthetic text part into the last user message", async () => {
    const engine = await primedEngine();
    const last = userMessage("what did we decide?");
    const output = {
      messages: [
        userMessage("earlier message"),
        { info: { role: "assistant" }, parts: [{ type: "text", text: "reply" }] },
        last,
      ],
    };

    engine.onMessagesTransform(output);

    expect(last.parts).toHaveLength(2);
    const injected = last.parts[0];
    expect(injected.type).toBe("text");
    expect(injected.synthetic).toBe(true);
    expect(injected.text).toContain("recalled fact");
    // host-required identity fields inherited from the cloned sibling part
    expect(injected.id).toBe("prt_1");
    expect(injected.sessionID).toBe("ses_1");
    expect(injected.messageID).toBe("msg_1");
    // earlier messages untouched
    expect(output.messages[0].parts).toHaveLength(1);
  });

  it("never copies image/file fields onto the injected part", async () => {
    const engine = await primedEngine();
    const last: LooseMessage = {
      info: { role: "user" },
      parts: [
        {
          id: "prt_file",
          sessionID: "ses_1",
          messageID: "msg_1",
          type: "file",
          mime: "image/png",
          url: "data:image/png;base64,AAAA",
          filename: "shot.png",
        },
        { id: "prt_txt", sessionID: "ses_1", messageID: "msg_1", type: "text", text: "what is this?" },
      ],
    };

    engine.onMessagesTransform({ messages: [last] });

    const injected = last.parts[0];
    expect(injected).toEqual({
      type: "text",
      text: expect.stringContaining("recalled fact"),
      synthetic: true,
      id: "prt_txt",
      sessionID: "ses_1",
      messageID: "msg_1",
    });
    expect(injected).not.toHaveProperty("mime");
    expect(injected).not.toHaveProperty("url");
    expect(injected).not.toHaveProperty("filename");
  });

  it("falls back to any part's identity fields when the message has no text part", async () => {
    const engine = await primedEngine();
    const last: LooseMessage = {
      info: { role: "user" },
      parts: [
        { id: "prt_file", sessionID: "ses_1", messageID: "msg_1", type: "file", mime: "image/png", url: "x" },
      ],
    };

    engine.onMessagesTransform({ messages: [last] });

    const injected = last.parts[0];
    expect(injected.type).toBe("text");
    expect(injected.id).toBe("prt_file");
    expect(injected.sessionID).toBe("ses_1");
    expect(injected.messageID).toBe("msg_1");
    expect(injected).not.toHaveProperty("mime");
    expect(injected).not.toHaveProperty("url");
  });

  it("is idempotent when the marker is already present", async () => {
    const engine = await primedEngine();
    const last = userMessage("what did we decide?");
    const output = { messages: [last] };
    engine.onMessagesTransform(output);
    engine.onMessagesTransform(output);
    expect(last.parts).toHaveLength(2);
  });

  it("re-injects on a fresh request copy of the same turn", async () => {
    const engine = await primedEngine();
    const first = { messages: [userMessage("what did we decide?")] };
    engine.onMessagesTransform(first);
    expect(first.messages[0].parts).toHaveLength(2);
    // The transform output is per-request; a later request in the same turn
    // rebuilds messages from the session store without our injected part.
    const second = { messages: [userMessage("what did we decide?")] };
    engine.onMessagesTransform(second);
    expect(second.messages[0].parts).toHaveLength(2);
  });

  it("does nothing without a pending block", () => {
    const { engine } = makeEngine();
    const last = userMessage("hello there");
    engine.onMessagesTransform({ messages: [last] });
    expect(last.parts).toHaveLength(1);
  });

  it("does nothing when there is no user message", async () => {
    const engine = await primedEngine();
    const output = {
      messages: [
        { info: { role: "assistant" }, parts: [{ type: "text", text: "x" }] },
      ],
    };
    engine.onMessagesTransform(output);
    expect(output.messages[0].parts).toHaveLength(1);
  });
});

describe("recall engine — session-scoped pending", () => {
  it("keeps pending recall isolated across interleaved sessions", async () => {
    const { engine } = makeEngine({
      callMemory: vi
        .fn()
        .mockResolvedValueOnce({
          results: [{ content: "memory for A", scope: "user", weight: 0.8 }],
        })
        .mockResolvedValueOnce({
          results: [{ content: "memory for B", scope: "user", weight: 0.7 }],
        }),
    });

    const partsA = userParts("what did team A decide?", "ses_A");
    const partsB = userParts("what did team B decide?", "ses_B");

    await engine.onChatMessage({ parts: partsA });
    await engine.onChatMessage({ parts: partsB });

    expect(engine.pendingBlock("ses_A")).toContain("memory for A");
    expect(engine.pendingBlock("ses_B")).toContain("memory for B");

    const msgA: LooseMessage = { info: { role: "user" }, parts: [...partsA] };
    const msgB: LooseMessage = { info: { role: "user" }, parts: [...partsB] };
    engine.onMessagesTransform({ messages: [msgA] });
    engine.onMessagesTransform({ messages: [msgB] });

    expect(msgA.parts[0].text).toContain("memory for A");
    expect(msgA.parts[0].text).not.toContain("memory for B");
    expect(msgB.parts[0].text).toContain("memory for B");
    expect(msgB.parts[0].text).not.toContain("memory for A");
  });

  it("evicts one session on idle without touching another", async () => {
    const { engine } = makeEngine({
      callMemory: vi
        .fn()
        .mockResolvedValueOnce({
          results: [{ content: "memory for A", scope: "user" }],
        })
        .mockResolvedValueOnce({
          results: [{ content: "memory for B", scope: "user" }],
        }),
    });
    await engine.onChatMessage({
      parts: userParts("what did team A decide?", "ses_A"),
    });
    await engine.onChatMessage({
      parts: userParts("what did team B decide?", "ses_B"),
    });

    engine.onSessionIdle("ses_A");
    expect(engine.pendingBlock("ses_A")).toBeNull();
    expect(engine.pendingBlock("ses_B")).toContain("memory for B");

    const msgB: LooseMessage = {
      info: { role: "user" },
      parts: userParts("what did team B decide?", "ses_B"),
    };
    engine.onMessagesTransform({ messages: [msgB] });
    expect(msgB.parts[0].text).toContain("memory for B");
  });

  it("clears every pending block on dispose", async () => {
    const { engine } = makeEngine({
      callMemory: vi.fn().mockResolvedValue({
        results: [{ content: "kept", scope: "user" }],
      }),
    });
    await engine.onChatMessage({
      parts: userParts("a long enough query", "ses_A"),
    });
    await engine.onChatMessage({
      parts: userParts("another long query", "ses_B"),
    });
    engine.clearAll();
    expect(engine.pendingBlock("ses_A")).toBeNull();
    expect(engine.pendingBlock("ses_B")).toBeNull();
    const last = userMessage("a long enough query");
    engine.onMessagesTransform({ messages: [last] });
    expect(last.parts).toHaveLength(1);
  });
});

describe("createSystemTransform", () => {
  it("appends the protocol once", () => {
    const transform = createSystemTransform("PROTOCOL CONTENT");
    const output = { system: ["base prompt"] };
    transform(output);
    transform(output);
    expect(output.system).toEqual(["base prompt", "PROTOCOL CONTENT"]);
  });
});
