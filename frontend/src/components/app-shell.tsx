import { Suspense, type ReactNode } from "react";
import { DemoModeIndicator } from "@/components/demo-mode-indicator";
import { MainNav } from "@/components/main-nav";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-full flex-1 flex-col">
      <header className="flex flex-wrap items-center gap-4 border-b px-6 py-3">
        <span className="font-semibold">LifeOS</span>
        <Suspense fallback={null}>
          <MainNav />
        </Suspense>
        <div className="ml-auto">
          <DemoModeIndicator />
        </div>
      </header>
      <main className="flex-1 p-6">{children}</main>
    </div>
  );
}
