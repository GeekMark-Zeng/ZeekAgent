import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App.jsx";
import "./control-tower.css";
import "./styles.css";
import "./conversation.css";
import "./model-menu.css";
import "./status.css";
import "./overlays.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
