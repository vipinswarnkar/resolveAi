import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge, VerificationBadge } from "./badges";

describe("VerificationBadge", () => {
  it.each([
    ["verified_source", "Verified"],
    ["ai_generated", "AI-generated"],
    ["needs_verification", "Needs verification"],
    ["simulated", "Simulated"],
  ])("labels %s as %s", (status, label) => {
    render(<VerificationBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("never shows an unknown or missing status as verified", () => {
    render(<><VerificationBadge status="something_new" /><VerificationBadge status={null} /></>);
    expect(screen.queryByText("Verified")).not.toBeInTheDocument();
    expect(screen.getAllByText("Needs verification")).toHaveLength(2);
  });
});

describe("StatusBadge", () => {
  it("humanises workflow statuses", () => {
    render(<StatusBadge status="awaiting_approval" />);
    expect(screen.getByText("Awaiting approval")).toBeInTheDocument();
  });
});
