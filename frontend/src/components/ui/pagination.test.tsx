import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Pagination } from "./pagination";

describe("Pagination", () => {
  it("renders nothing when everything fits on one page", () => {
    const { container } = render(<Pagination page={1} pageSize={20} total={20} onPage={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the position and moves one page at a time, disabling the ends", async () => {
    const onPage = vi.fn();
    const { rerender } = render(<Pagination page={1} pageSize={20} total={45} noun="files" onPage={onPage} />);
    expect(screen.getByText("Page 1 of 3 · 45 files")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onPage).toHaveBeenCalledWith(2);
    rerender(<Pagination page={3} pageSize={20} total={45} noun="files" onPage={onPage} />);
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(onPage).toHaveBeenLastCalledWith(2);
  });

  it("disables both buttons while a page is loading", () => {
    render(<Pagination page={2} pageSize={10} total={50} busy onPage={() => {}} />);
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("is a labelled navigation landmark", () => {
    render(<Pagination page={1} pageSize={10} total={50} onPage={() => {}} />);
    expect(screen.getByRole("navigation", { name: "Pagination" })).toBeInTheDocument();
  });
});
