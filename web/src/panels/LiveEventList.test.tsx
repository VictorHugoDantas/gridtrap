// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AttackStore } from "../live/attackStore";
import { liveEvent } from "../testing/fixtures";
import { LiveEventList } from "./LiveEventList";

// O nome do AS vem do GeoLite2, mas a cidade, o AS e o payload são dados que um atacante
// influencia. Se algum deles fosse interpretado como HTML, o mapa público executaria
// script de quem varreu o sensor.
const HOSTILE = '<img src=x onerror="window.__pwned=1">';

describe("LiveEventList", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  function renderWith(store: AttackStore, onSelect = vi.fn()) {
    render(<LiveEventList store={store} onSelectSession={onSelect} />);
    return onSelect;
  }

  it("mostra estado vazio antes do primeiro evento", () => {
    renderWith(new AttackStore(10, 100, 5));
    expect(screen.getByText("Aguardando eventos do sensor.")).toBeTruthy();
  });

  it("renderiza campos hostis como texto", () => {
    const store = new AttackStore(10, 100, 5);
    renderWith(store);
    act(() => {
      store.push(liveEvent({ as_org: HOSTILE, city: HOSTILE, function_name: HOSTILE }));
      vi.advanceTimersByTime(100);
    });
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getAllByText(HOSTILE, { exact: false }).length).toBeGreaterThan(0);
  });

  it("só re-renderiza no ritmo do snapshot", () => {
    const store = new AttackStore(100, 100, 5);
    renderWith(store);
    act(() => {
      for (let n = 0; n < 40; n += 1) {
        store.push(liveEvent({ id: `e-${n}` }));
      }
    });
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(screen.getAllByRole("button")).toHaveLength(5);
  });

  it("seleciona a sessão ao clicar no evento", () => {
    const store = new AttackStore(10, 100, 5);
    const onSelect = renderWith(store);
    act(() => {
      store.push(liveEvent({ session_id: "abc123" }));
      vi.advanceTimersByTime(100);
    });
    fireEvent.click(screen.getByRole("button"));
    expect(onSelect).toHaveBeenCalledWith("abc123");
  });
});

describe("LiveEventList pausada", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("congela a lista sob o ponteiro e retoma ao sair", () => {
    const store = new AttackStore(10, 100, 5);
    render(<LiveEventList store={store} onSelectSession={vi.fn()} />);
    act(() => {
      store.push(liveEvent({ id: "a", city: "Primeiro" }));
      vi.advanceTimersByTime(100);
    });
    const list = screen.getByRole("region");
    fireEvent.mouseEnter(list);
    expect(screen.getByText(/pausado/)).toBeTruthy();

    act(() => {
      store.push(liveEvent({ id: "b", city: "Segundo" }));
      vi.advanceTimersByTime(100);
    });
    expect(screen.queryByText(/Segundo/)).toBeNull();

    fireEvent.mouseLeave(list);
    expect(screen.getByText(/Segundo/)).toBeTruthy();
    expect(screen.queryByText(/pausado/)).toBeNull();
  });
});
