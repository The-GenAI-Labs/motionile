import { ConsentProblem, ConsentScreen } from "@/features/oauth-consent/components/consent-screen";
import {
  CONSENT_PATH,
  consentErrorMessage,
  consentRequestIdSchema,
} from "@/features/oauth-consent/schemas/oauth-consent.schema";
import { requireUser } from "@/lib/auth/guards";
import { buildMetadata } from "@/lib/seo/metadata";
import { firstSearchParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Connect an app",
  description:
    "Review what an AI assistant asks to do with your Motionile account, choose its permissions and daily credit limit, then approve or deny.",
  path: CONSENT_PATH,
  noIndex: true,
});

interface ConsentPageProps {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

export default async function ConsentPage({ searchParams }: ConsentPageProps) {
  const params = await searchParams;
  const error = firstSearchParam(params["error"]);
  if (error !== null) {
    return <ConsentProblem message={consentErrorMessage(error)} />;
  }
  const requestId = consentRequestIdSchema.safeParse(firstSearchParam(params["request"]));
  if (!requestId.success) {
    return <ConsentProblem message={consentErrorMessage("invalid_request")} />;
  }
  await requireUser(
    `${CONSENT_PATH}?${new URLSearchParams({ request: requestId.data }).toString()}`,
  );
  return <ConsentScreen requestId={requestId.data} />;
}
