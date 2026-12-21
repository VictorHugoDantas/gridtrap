import type { LiveEvent } from "../api/types";
import { RingBuffer } from "./ringBuffer";

export interface ReceivedEvent {
  event: LiveEvent;
  // Relógio do navegador, não o observed_at do sensor: a animação depende de quando o
  // evento chegou aqui, e o relógio do servidor pode estar adiantado ou atrasado.
  receivedAt: number;
}

export interface LiveSnapshot {
  recent: readonly ReceivedEvent[];
  received: number;
  evicted: number;
}

const EMPTY: LiveSnapshot = { recent: [], received: 0, evicted: 0 };

/**
 * Estado de alta frequência do feed, fora do React.
 *
 * O WebSocket pode entregar dezenas de eventos por segundo durante uma varredura. Se cada
 * evento virasse um setState, a árvore inteira renderizaria a cada mensagem. Aqui os
 * eventos vão para um buffer circular e cada consumidor lê no ritmo dele:
 * - o mapa recebe um aviso barato a cada evento e redesenha no próprio laço, via setData;
 * - os painéis do React recebem um snapshot no máximo a cada `uiIntervalMs`.
 */
export class AttackStore {
  private readonly buffer: RingBuffer<ReceivedEvent>;
  private readonly mapListeners = new Set<() => void>();
  private readonly uiListeners = new Set<() => void>();
  private snapshot: LiveSnapshot = EMPTY;
  private uiTimer: ReturnType<typeof setTimeout> | null = null;
  private received = 0;

  constructor(
    capacity: number,
    private readonly uiIntervalMs: number,
    private readonly listLength: number,
    private readonly now: () => number = Date.now,
  ) {
    this.buffer = new RingBuffer(capacity);
  }

  push(event: LiveEvent): void {
    this.buffer.push({ event, receivedAt: this.now() });
    this.received += 1;
    for (const listener of this.mapListeners) {
      listener();
    }
    this.scheduleUiUpdate();
  }

  /** Eventos recebidos a partir de `since` (relógio local), do mais novo ao mais antigo. */
  receivedSince(since: number): ReceivedEvent[] {
    const result: ReceivedEvent[] = [];
    for (const item of this.buffer.newest()) {
      if (item.receivedAt < since) {
        break;
      }
      result.push(item);
    }
    return result;
  }

  subscribeMap(listener: () => void): () => void {
    this.mapListeners.add(listener);
    return () => this.mapListeners.delete(listener);
  }

  // Arrow functions: o useSyncExternalStore compara a identidade das funções entre renders.
  subscribeUi = (listener: () => void): (() => void) => {
    this.uiListeners.add(listener);
    return () => this.uiListeners.delete(listener);
  };

  getUiSnapshot = (): LiveSnapshot => this.snapshot;

  dispose(): void {
    if (this.uiTimer !== null) {
      clearTimeout(this.uiTimer);
      this.uiTimer = null;
    }
  }

  private scheduleUiUpdate(): void {
    if (this.uiTimer !== null) {
      return;
    }
    this.uiTimer = setTimeout(() => {
      this.uiTimer = null;
      this.snapshot = {
        recent: this.buffer.newest(this.listLength),
        received: this.received,
        evicted: this.buffer.evicted,
      };
      for (const listener of this.uiListeners) {
        listener();
      }
    }, this.uiIntervalMs);
  }
}
