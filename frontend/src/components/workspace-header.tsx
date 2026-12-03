import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export function WorkspaceHeader({ icon: Icon, title, description, children }: {
  icon: LucideIcon;
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <header className="workspace-header">
      <span className="title-icon violet"><Icon aria-hidden="true" /></span>
      <div className="workspace-heading-copy"><h1>{title}</h1><p>{description}</p></div>
      {children}
    </header>
  );
}
