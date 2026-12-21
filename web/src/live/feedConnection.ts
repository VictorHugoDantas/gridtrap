import type { LiveEvent } from "../api/types";
import { backoffDelay, DEFAULT_BACKOFF, type BackoffPolicy } from "./backoff";
import { parseLiveEvent } from "./liveEvent";

export type FeedStatus = "connecting" | "open" | "waiting" | "stopped";

export interface FeedState {
  status: FeedStatus;
  retryInMs?: number;
  closeCode?: number;
}

// Códigos que a API usa para pedir que o cliente espere (ADR 0010): 1013 quando o worker
// está cheio, 1008 quando o cliente não acompanhou o ritmo do envio.
const SERVER_ASKED_TO_WAIT = new Set([1008, 1013]);
const SERVER_WAIT_FLOOR_MS = 15_000;
const MAX_EXPONENT = 10;

export interface FeedConnectionOptions {
  url: string;
  onEvent: (event: LiveEvent) => void;
  onState: (state: FeedState) => void;
  createSocket?: (url: string) => WebSocket;
  policy?: BackoffPolicy;
  random?: () => number;
}

export class LiveFeedConnection {
  private socket: WebSocket | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private attempt = 0;
  private stopped = true;
  invalidMessages = 0;

  constructor(private readonly options: FeedConnectionOptions) {}

  start(): void {
    if (!this.stopped) {
      return;
    }
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    const socket = this.socket;
    this.socket = null;
    if (socket !== null) {
      socket.onopen = null;
      socket.onmessage = null;
      socket.onclose = null;
      socket.onerror = null;
      socket.close(1000);
    }
    this.options.onState({ status: "stopped" });
  }

  private connect(): void {
    const create = this.options.createSocket ?? ((url: string) => new WebSocket(url));
    const socket = create(this.options.url);
    this.socket = socket;
    this.options.onState({ status: "connecting" });

    socket.onopen = () => {
      this.attempt = 0;
      this.options.onState({ status: "open" });
    };
    socket.onmessage = (message: MessageEvent) => {
      const event = parseLiveEvent(message.data);
      if (event === null) {
        this.invalidMessages += 1;
        return;
      }
      this.options.onEvent(event);
    };
    socket.onclose = (close: CloseEvent) => {
      if (this.socket !== socket) {
        return;
      }
      this.socket = null;
      if (!this.stopped) {
        this.scheduleReconnect(close.code);
      }
    };
  }

  private scheduleReconnect(closeCode: number): void {
    const backoff = backoffDelay(
      this.attempt,
      this.options.policy ?? DEFAULT_BACKOFF,
      this.options.random,
    );
    const delay = SERVER_ASKED_TO_WAIT.has(closeCode)
      ? Math.max(backoff, SERVER_WAIT_FLOOR_MS)
      : backoff;
    this.attempt = Math.min(this.attempt + 1, MAX_EXPONENT);
    this.options.onState({ status: "waiting", retryInMs: delay, closeCode });
    this.timer = setTimeout(() => {
      this.timer = null;
      this.connect();
    }, delay);
  }
}
