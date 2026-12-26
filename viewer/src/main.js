import "@fontsource-variable/rubik";
import "./style.css";
import { followView } from "./api.js";
import pages from "./pages/index.js";
import { receive } from "./pages/model.js";
import { follow, go, start } from "./router.js";

//: Une vue demandée il y a moins longtemps vient d'ouvrir cette fenêtre : la montrer.
const RECENT_MS = 60_000;

start(pages, document.getElementById("nav"), document.getElementById("pages"));

// Un fichier lâché à côté de sa zone ne doit pas remplacer la page.
for (const type of ["dragover", "drop"]) window.addEventListener(type, (event) => event.preventDefault());

let shownRev = null;
followView(
  (view) => {
    // Après une reconnexion, la même vue est renvoyée : garder l'écran tel quel.
    if (view.rev === shownRev) return;
    const first = shownRev === null;
    shownRev = view.rev;
    receive(view);
    const fresh = view.at && Date.now() - new Date(view.at) < RECENT_MS;
    if (first ? fresh && !location.hash : view.kind !== "empty") go("modele");
  },
  (connected) => {
    const status = document.getElementById("status");
    status.textContent = connected ? "" : "Moteur arrêté : ferme puis rouvre l'app.";
    status.hidden = connected;
  },
);
follow();
