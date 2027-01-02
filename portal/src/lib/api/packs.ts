import { apiClient } from "./client"

export interface PackSummary {
  name: string
  agent_name: string
  description: string
  knowledge_bases: string[]
  documents: number
  suites: number
  cases: number
}

export interface PackInstallResult {
  pack: string
  agent_id: string
  agent_name: string
  knowledge_base_ids: Record<string, string>
  documents: number
}

const INSTALL_ERRORS: Record<number, string> = {
  400: "The pack could not be read",
  409: "Already installed",
  413: "The pack is too large",
  415: "The pack holds an unsupported file type",
  422: "The pack refers to something this workspace does not have",
}

export function packErrorTitle(e: unknown): string {
  const status = (e as { response?: { status?: number } })?.response?.status
  return (status && INSTALL_ERRORS[status]) || "Could not install the pack"
}

export const packsApi = {
  list: async (): Promise<PackSummary[]> => (await apiClient.get<PackSummary[]>("/packs")).data,
  install: async (name: string): Promise<PackInstallResult> =>
    (await apiClient.post<PackInstallResult>(`/packs/${encodeURIComponent(name)}/install`)).data,
  installZip: async (file: File): Promise<PackInstallResult> => {
    const form = new FormData()
    form.append("file", file)
    return (
      await apiClient.post<PackInstallResult>("/packs/install", form, {
        headers: { "Content-Type": "multipart/form-data" },
      })
    ).data
  },
}
