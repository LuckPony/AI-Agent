import { useEffect, useState } from "react";
import { AdminConsolePage } from "./pages/AdminConsolePage";
import { DesktopSetupPage } from "./pages/DesktopSetupPage";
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

  if (pathname.startsWith("/admin")) {
    return <AdminConsolePage />;
  }
  if (pathname.startsWith("/setup/desktop") || pathname.startsWith("/pair")) {
    return <DesktopSetupPage />;
  }
  return <UserAppShell />;
}
