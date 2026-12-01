import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./index.css";
import { moveOldStorage } from "./storage";

moveOldStorage();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary what="The Studio">
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
