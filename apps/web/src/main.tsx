import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { LangProvider } from "./lib/i18n";
import { Snow } from "./lib/snow";
import { applyTextSize } from "./lib/textSize";
import { applyTheme } from "./lib/theme";
// AlexMentor fonts, served by the app itself (no Google Fonts): Inter for the interface,
// Literata for headings and reading texts. Both have Cyrillic.
import "@fontsource-variable/inter";
import "@fontsource-variable/literata";
import "@fontsource-variable/nunito";
import "./index.css";

applyTextSize(); // the text size the person chose on this device, before the first paint
applyTheme(); // light or dark, as chosen on this device

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <LangProvider>
          <App />
          <Snow />
        </LangProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
