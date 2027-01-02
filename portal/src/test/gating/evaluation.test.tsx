import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import EvaluationLayout from "@/app/(dashboard)/evaluation/layout"
import { signInWith } from "@/test/auth"

const renderLayout = () =>
  render(
    <EvaluationLayout>
      <p>run list</p>
    </EvaluationLayout>
  )

describe("evaluation pages", () => {
  it("show a permission notice to end users", () => {
    signInWith(["chat:send", "chat:view_own"], "end_user")
    renderLayout()
    expect(screen.getByRole("note")).toHaveTextContent("evaluation:read")
    expect(screen.queryByText("run list")).not.toBeInTheDocument()
  })

  it.each([["evaluation:read"], ["evaluation:view"], ["agents:edit"]])("render for %s", (permission) => {
    signInWith([permission])
    renderLayout()
    expect(screen.getByText("run list")).toBeInTheDocument()
  })
})
