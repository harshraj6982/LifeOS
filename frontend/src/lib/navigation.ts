export interface NavItem {
  href: string;
  label: string;
}

/** The six screens. The Objective_Workspace needs an id, so it is reached from the Command_Center. */
export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/", label: "Command Center" },
  { href: "/live", label: "Live Execution" },
  { href: "/approvals", label: "Approvals" },
  { href: "/artifacts", label: "Artifacts" },
  { href: "/history", label: "History" },
];

export function objectiveHref(id: string): string {
  return `/objectives/${id}`;
}

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
