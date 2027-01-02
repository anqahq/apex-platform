import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import ToolsPage from "@/app/(dashboard)/tools/page"
import { ToolList } from "@/components/tools/ToolList"
import { signInWith } from "@/test/auth"

const tool = { id: "t1", name: "lookup", description: "d", tool_type: "http", is_active: true }

vi.mock("@/lib/hooks/useTools", () => ({
  useToolsList: () => ({ data: [tool], isLoading: false, error: null }),
  useDeleteTool: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))
vi.mock("@/components/tools/ToolForm", () => ({ ToolForm: () => null }))

describe("tools", () => {
  it("hides Create Tool without tools:create", () => {
    signInWith(["tools:view"], "analyst")
    render(<ToolsPage />)
    expect(screen.queryByText("Create Tool")).not.toBeInTheDocument()
  })

  it("shows only a notice without tools:view", () => {
    signInWith(["evaluation:read", "connections:view"], "analyst")
    render(<ToolsPage />)
    expect(screen.getByRole("note")).toHaveTextContent("tools:view")
    expect(screen.queryByText("lookup")).not.toBeInTheDocument()
  })

  it("shows Create Tool with tools:create", () => {
    signInWith(["tools:view", "tools:create"])
    render(<ToolsPage />)
    expect(screen.getByText("Create Tool")).toBeInTheDocument()
  })

  it("gates edit and delete separately", () => {
    signInWith(["tools:view", "tools:edit"])
    render(<ToolList onEdit={() => undefined} />)
    expect(screen.getByRole("button", { name: "Edit lookup" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Delete lookup" })).not.toBeInTheDocument()
  })

  it("hides both for a read-only role", () => {
    signInWith(["tools:view"], "analyst")
    render(<ToolList onEdit={() => undefined} />)
    expect(screen.queryByRole("button", { name: /lookup/ })).not.toBeInTheDocument()
  })
})
