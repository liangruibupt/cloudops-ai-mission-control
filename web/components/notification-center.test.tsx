import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { NotificationCenter } from "./notification-center";

it("lists and updates completed and failed tenant events", async () => {
  let handler: (event: MessageEvent) => void = () => {};
  const close = vi.fn();
  class Source {
    onopen = null;
    onerror = null;
    constructor(public url: string) {}
    addEventListener(_name: string, callback: (event: MessageEvent) => void) { handler = callback; }
    close = close;
  }
  vi.stubGlobal("EventSource", Source);
  const user = userEvent.setup();
  const view = render(<NotificationCenter />);
  await user.click(screen.getByRole("button", { name: "Notifications" }));
  expect(screen.getByText("No investigation notifications.")).toBeInTheDocument();
  act(() => {
    handler({ data: JSON.stringify({ investigation_id: 1, status: "completed", progress: 100 }) } as MessageEvent);
    handler({ data: JSON.stringify({ investigation_id: 2, status: "failed", progress: 40 }) } as MessageEvent);
  });
  expect(screen.getByText("Investigation 1 completed")).toBeInTheDocument();
  expect(screen.getByText("Investigation 2 failed")).toBeInTheDocument();
  view.unmount();
  expect(close).toHaveBeenCalled();
});
