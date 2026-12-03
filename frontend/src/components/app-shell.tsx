import Link from "next/link";
import { Compass, Layers2, Settings2, UserRound } from "lucide-react";
import { Suspense, type ReactNode } from "react";
import { DemoModeIndicator } from "@/components/demo-mode-indicator";
import { MainNav } from "@/components/main-nav";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="app-frame">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="side-rail">
        <Link href="/" aria-label="LifeOS home" className="wordmark">
          <span className="brand-symbol"><Compass aria-hidden="true" /></span>
          <span>Life<span className="brand-os">OS</span></span>
        </Link>
        <div className="nav-block">
          <p className="rail-label">Workspace</p>
          <Suspense fallback={null}><MainNav /></Suspense>
        </div>
        <Link href="/history#preferences" className="rail-settings">
          <Settings2 size={17} aria-hidden="true" /> Preferences
        </Link>
      </aside>
      <div className="main-column">
        <header className="utility-bar">
          <span className="workspace-name"><Layers2 size={16} aria-hidden="true" /> Personal workspace</span>
          <div className="utility-actions">
            <DemoModeIndicator />
            <Link className="profile-link" href="/history#preferences" aria-label="Workspace preferences">
              <UserRound size={16} aria-hidden="true" />
            </Link>
          </div>
        </header>
        <main className="page-body" id="main-content" tabIndex={-1}>{children}</main>
      </div>
    </div>
  );
}
