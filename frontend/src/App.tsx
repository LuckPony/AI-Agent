import { lazy, Suspense, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { PwaUpdateBanner } from "./components/PwaUpdateBanner";
import { UserAppShell } from "./pages/UserAppShell";

const AdminConsolePage = lazy(() =>
  import("./pages/AdminConsolePage").then((m) => ({ default: m.AdminConsolePage }))
);
const DevicePairPage = lazy(() =>
  import("./pages/DevicePairPage").then((m) => ({ default: m.DevicePairPage }))
);
const DesktopSetupPage = lazy(() =>
  import("./pages/DesktopSetupPage").then((m) => ({ default: m.DesktopSetupPage }))
);

function RouteLoadingFallback() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F7F8FA] text-slate-500">
      <Loader2 className="h-5 w-5 animate-spin text-[#2563EB]" />
    </div>
  );
}

export default function App() {
  const [pathname, setPathname] = useState<string>(window.location.pathname);

  useEffect(() => {
    const sync = () => setPathname(window.location.pathname);
    window.addEventListener("popstate", sync);
    window.addEventListener("app:navigate", sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener("app:navigate", sync);
    };
  }, []);

  let content = <UserAppShell />;
  if (pathname.startsWith("/admin")) {
    content = (
      <Suspense fallback={<RouteLoadingFallback />}>
        <AdminConsolePage />
      </Suspense>
    );
  } else if (pathname.startsWith("/pair")) {
    content = (
      <Suspense fallback={<RouteLoadingFallback />}>
        <DevicePairPage />
      </Suspense>
    );
  } else if (pathname.startsWith("/setup/desktop")) {
    content = (
      <Suspense fallback={<RouteLoadingFallback />}>
        <DesktopSetupPage />
      </Suspense>
    );
  }

  return (
    <>
      {content}
      <PwaUpdateBanner />
    </>
  );
}