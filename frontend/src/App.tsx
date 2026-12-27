import { useEffect, useState } from "react";
import { PwaUpdateBanner } from "./components/PwaUpdateBanner";
import { AdminConsolePage } from "./pages/AdminConsolePage";
import { DesktopSetupPage } from "./pages/DesktopSetupPage";
import { DevicePairPage } from "./pages/DevicePairPage";
import { UserAppShell } from "./pages/UserAppShell";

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
    content = <AdminConsolePage />;
  } else if (pathname.startsWith("/pair")) {
    content = <DevicePairPage />;
  } else if (pathname.startsWith("/setup/desktop")) {
    content = <DesktopSetupPage />;
  }

  return (
    <>
      {content}
      <PwaUpdateBanner />
    </>
  );
}