import { API_BASE_URL, ApiError } from "@/lib/api";
import { ChatSSEEvent } from "@/lib/types";
import { redactSensitiveText } from "@/lib/utils";

interface StreamChatOptions {
  token: string;
  message: string;
  conversationId?: string | null;
  signal?: AbortSignal;
  onEvent: (event: ChatSSEEvent) => void;
}

function parseSSEBlock(block: string): ChatSSEEvent | null {
  const lines = block.split(/\r?\n/);
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) return null;
  const rawData = dataLines.join("\n");

  try {
    const parsed = JSON.parse(rawData);
    return {
      event: eventName,
      data: typeof parsed === "object" && parsed !== null ? parsed : { content: parsed },
    };
  } catch {
    return {
      event: eventName,
      data: { content: redactSensitiveText(rawData) },
    };
  }
}

export async function streamChat({
  token,
  message,
  conversationId,
  signal,
  onEvent,
}: StreamChatOptions): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        message,
        ...(conversationId ? { conversation_id: conversationId } : {}),
      }),
      signal,
    });
  } catch (err) {
    if ((err as Error)?.name === "AbortError") {
      throw err;
    }
    throw new ApiError(
      "Could not connect to Twiggy Genie. Ensure the backend server is running.",
      0,
      "NETWORK_ERROR",
    );
  }

  if (!response.ok) {
    let errorMessage = `Chat request failed (${response.status}).`;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
      if (typeof body?.detail === "string") {
        errorMessage = body.detail;
      }
    }
    throw new ApiError(errorMessage, response.status);
  }

  if (!response.body) {
    throw new ApiError("Streaming response body was empty.", 500, "EMPTY_STREAM");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const normalized = buffer.replace(/\r\n/g, "\n");
      const blocks = normalized.split("\n\n");
      buffer = blocks.pop() || "";

      for (const block of blocks) {
        const parsed = parseSSEBlock(block);
        if (parsed) {
          onEvent(parsed);
        }
      }
    }

    // Flush any remaining complete frame after stream EOF.
    buffer += decoder.decode();
    const trailing = buffer.trim();
    if (trailing) {
      const parsed = parseSSEBlock(trailing);
      if (parsed) {
        onEvent(parsed);
      }
    }
  } finally {
    reader.releaseLock();
  }
}
