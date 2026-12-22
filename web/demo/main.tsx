import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "../src/App";
import "../src/styles.css";
import "./demo.css";
import { Simulation } from "./simulation";
import { installTransport } from "./transport";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("elemento #root ausente no index.html");
}

installTransport(new Simulation(Date.now()));

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
