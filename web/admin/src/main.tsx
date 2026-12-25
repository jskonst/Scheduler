import "./app/styles/global.css";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import App from "./app/App";
import { ErrorBoundary } from "./app/ErrorBoundary";

const access = window.location.hash.startsWith("#account=") ? window.location.hash.slice(9) : "";
if (access) window.history.replaceState(null, "", window.location.pathname);
const Account = lazy(() => import("./pages/account/Account"));
const PersonalApp = lazy(() => import("./pages/personal/PersonalApp"));

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      {window.location.pathname.replace(/\/$/, "").endsWith("/app") ? (
        <Suspense fallback={<p>Загрузка…</p>}>
          {access ? <Account token={access} /> : <PersonalApp />}
        </Suspense>
      ) : (
        <App />
      )}
    </ErrorBoundary>
  </StrictMode>,
);
