"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, ChevronRight, FolderOpen, History, LayoutGrid, ShieldCheck, type LucideIcon } from "lucide-react";
import { NAV_ITEMS, isActive } from "@/lib/navigation";

const views: Record<string, { icon: LucideIcon; short: string }> = {
  "/": { icon: LayoutGrid, short: "Overview" },
  "/live": { icon: Activity, short: "Live" },
  "/approvals": { icon: ShieldCheck, short: "Approvals" },
  "/artifacts": { icon: FolderOpen, short: "Artifacts" },
  "/history": { icon: History, short: "History" },
};

export function MainNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="main-nav">
      {NAV_ITEMS.map((item) => {
        const { icon: Icon, short } = views[item.href];
        const active = isActive(pathname, item.href);
        return (
          <Link key={item.href} href={item.href} className="nav-link" aria-label={item.label} aria-current={active ? "page" : undefined}>
            <Icon size={18} aria-hidden="true" />
            <span className="nav-full">{item.label}</span>
            <span className="nav-short">{short}</span>
            {active && <ChevronRight className="nav-chevron" size={14} aria-hidden="true" />}
          </Link>
        );
      })}
    </nav>
  );
}
