import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useQueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { clearToken, setToken } from "@/lib/auth";
import { Providers } from "./providers";
import { NotificationCenter } from "./notification-center";

afterEach(() => { clearToken(); sessionStorage.clear(); });

it("clears the query cache and closes and reconnects streams when the session changes", async () => {
  const sources: { url: string; close: ReturnType<typeof vi.fn>; addEventListener: ReturnType<typeof vi.fn> }[] = [];
  class Source {
    close = vi.fn();
    addEventListener = vi.fn();
    constructor(public url: string) { sources.push(this); }
  }
  vi.stubGlobal("EventSource", Source);
  let client: ReturnType<typeof useQueryClient>;
  function Content() {
    client = useQueryClient();
    return <><NotificationCenter /><button onClick={() => setToken("second")}>Change identity</button></>;
  }
  setToken("first");
  render(<Providers><Content /></Providers>);
  client!.setQueryData(["private"], "first user's data");
  expect(new URL(sources[0].url).searchParams.get("token")).toBe("first");
  fireEvent.click(screen.getByText("Change identity"));
  expect(client!.getQueryData(["private"])).toBeUndefined();
  expect(sources[0].close).toHaveBeenCalled();
  await waitFor(() => expect(new URL(sources.at(-1)!.url).searchParams.get("token")).toBe("second"));
  act(() => clearToken());
  expect(sources.at(-2)!.close).toHaveBeenCalled();
});
