// Page d'attente. L'app y revient avec ?erreur=… si le moteur ne démarre pas.
const error = new URLSearchParams(location.search).get("erreur");
if (error) {
  document.getElementById("title").textContent = "Le moteur ne démarre pas";
  document.getElementById("text").textContent = error;
}
