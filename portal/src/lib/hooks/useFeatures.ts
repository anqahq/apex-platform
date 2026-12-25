import { useQuery } from "@tanstack/react-query"
import { metaApi, type FeatureName } from "@/lib/api/meta"

export function useFeatures() {
  const { data, isLoading } = useQuery({
    queryKey: ["meta", "features"],
    queryFn: metaApi.getFeatures,
    staleTime: Infinity,
    gcTime: Infinity,
  })
  const features = data?.features
  return {
    isLoading,
    signupOpen: data?.signup_open ?? false,
    isEnabled: (name: FeatureName): boolean => features?.includes(name) ?? false,
  }
}
