import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import { CompanionApp } from "./companion/CompanionApp";
import { MainApp } from "./main_app/MainApp";

const mode = window.location.hash === "#companion" ? "companion" : "main";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {mode === "companion" ? <CompanionApp /> : <MainApp />}
  </React.StrictMode>
);
