import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { KnowledgeBaseCard } from "@/components/knowledge/KnowledgeBaseCard"
import { signInWith } from "@/test/auth"

vi.mock("@/lib/hooks/useKnowledge", () => ({
  useDeleteKnowledgeBase: () => ({ mutateAsync: vi.fn() }),
}))

const kb = { id: "k1", name: "Docs", description: "d", document_count: 0 } as never

const renderCard = () => render(<KnowledgeBaseCard knowledgeBase={kb} onSelect={() => undefined} onEdit={() => undefined} />)

describe("knowledge base card", () => {
  it("shows no write buttons with knowledge:view only", () => {
    signInWith(["connections:view"], "analyst")
    renderCard()
    expect(screen.queryAllByRole("button")).toHaveLength(0)
  })

  it("shows edit and delete with knowledge:edit and knowledge:delete", () => {
    signInWith(["knowledge:view", "knowledge:edit", "knowledge:delete"])
    renderCard()
    expect(screen.getAllByRole("button")).toHaveLength(2)
  })
})
