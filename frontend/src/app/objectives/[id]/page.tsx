import { Suspense } from "react";
import { PlaceholderPage } from "@/components/placeholder-page";
import { ObjectiveWorkspace } from "@/components/objective-workspace/workspace";

async function Workspace({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { id } = await params;
  const q = await searchParams;
  const flag = Array.isArray(q.readOnly) ? q.readOnly[0] : q.readOnly;
  const readOnly = flag === "1" || flag === "true";
  return <ObjectiveWorkspace objectiveId={id} readOnly={readOnly} />;
}

export default function ObjectiveWorkspacePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  return (
    <Suspense fallback={<PlaceholderPage title="Objective Workspace" />}>
      <Workspace params={params} searchParams={searchParams} />
    </Suspense>
  );
}
