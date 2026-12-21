import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FakeSocket, liveEvent } from "../testing/fixtures";
import { LiveFeedConnection, type FeedState } from "./feedConnection";

function setup() {
  const events: unknown[] = [];
  const states: FeedState[] = [];
  const connection = new LiveFeedConnection({
    url: "ws://localhost/api/v1/live",
    onEvent: (event) => events.push(event),
    onState: (state) => states.push(state),
    createSocket: (url) => new FakeSocket(url) as unknown as WebSocket,
    random: () => 1,
  });
  return { connection, events, states, last: () => states.at(-1) };
}

describe("LiveFeedConnection", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.instances = [];
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("entrega eventos válidos e conta os inválidos", () => {
    const { connection, events, last } = setup();
    connection.start();
    const socket = FakeSocket.latest();
    socket.serverOpen();
    expect(last()?.status).toBe("open");

    socket.serverSend(JSON.stringify(liveEvent()));
    socket.serverSend("lixo");
    expect(events).toHaveLength(1);
    expect(connection.invalidMessages).toBe(1);
  });

  it("reconecta com intervalo crescente enquanto o servidor estiver fora", () => {
    const { connection, last } = setup();
    connection.start();

    const delays: number[] = [];
    for (let attempt = 0; attempt < 4; attempt += 1) {
      FakeSocket.latest().serverClose(1006);
      const state = last();
      expect(state?.status).toBe("waiting");
      delays.push(state?.retryInMs ?? 0);
      vi.advanceTimersByTime(state?.retryInMs ?? 0);
    }
    expect(delays).toEqual([1_000, 2_000, 4_000, 8_000]);
    expect(FakeSocket.instances).toHaveLength(5);
  });

  it("zera o backoff depois de uma conexão bem-sucedida", () => {
    const { connection, last } = setup();
    connection.start();
    FakeSocket.latest().serverClose(1006);
    vi.advanceTimersByTime(1_000);
    FakeSocket.latest().serverClose(1006);
    expect(last()?.retryInMs).toBe(2_000);
    vi.advanceTimersByTime(2_000);

    FakeSocket.latest().serverOpen();
    FakeSocket.latest().serverClose(1001);
    expect(last()?.retryInMs).toBe(1_000);
  });

  it.each([1013, 1008])("espera mais quando o servidor fecha com %i", (code) => {
    const { connection, last } = setup();
    connection.start();
    FakeSocket.latest().serverOpen();
    FakeSocket.latest().serverClose(code);
    expect(last()).toEqual({ status: "waiting", retryInMs: 15_000, closeCode: code });
  });

  it("stop fecha o socket e cancela a reconexão agendada", () => {
    const { connection, last } = setup();
    connection.start();
    FakeSocket.latest().serverClose(1006);
    connection.stop();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.instances).toHaveLength(1);
    expect(last()?.status).toBe("stopped");
  });

  it("stop com o socket aberto não dispara reconexão", () => {
    const { connection } = setup();
    connection.start();
    const socket = FakeSocket.latest();
    socket.serverOpen();
    connection.stop();
    expect(socket.closedWith).toBe(1000);
    expect(socket.onclose).toBeNull();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("start repetido não abre um segundo socket", () => {
    const { connection } = setup();
    connection.start();
    connection.start();
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("ignora o fechamento atrasado de um socket já substituído", () => {
    const { connection, states } = setup();
    connection.start();
    const first = FakeSocket.latest();
    connection.stop();
    connection.start();
    const before = states.length;
    first.onclose?.({ code: 1006 });
    expect(states.length).toBe(before);
  });
});
