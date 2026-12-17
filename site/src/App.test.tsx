import { it } from "vitest";
import { render, screen } from "@testing-library/react";
import App from "./App";

it("renders the shell", () => {
  render(<App />);
  // getByRole throws when absent, so finding the elements is the assertion:
  screen.getByRole("heading", { name: "pager-duel" });
  screen.getByRole("link", { name: "Matches" });
});
