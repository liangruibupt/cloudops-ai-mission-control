import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AppShell } from "./app-shell";

describe("app shell", () => {
  it("provides navigation to each module", () => {
    render(<AppShell><p>Content</p></AppShell>);
    for (const [name, path] of [
      ["Dashboard", "/"], ["Resources", "/resources"], ["Incidents", "/incidents"],
      ["AI Agent", "/ai-agent"], ["Automation", "/automation"], ["Cost", "/cost"],
      ["Settings", "/settings"],
    ]) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", path);
    }
    expect(screen.getByRole("main")).toHaveTextContent("Content");
  });
});
