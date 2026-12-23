"""Services qui transforment des photos en objet 3D, derrière une seule interface.

- ``trellis2`` : TRELLIS.2 (Microsoft), démonstration gratuite sur Hugging Face, une photo.
- ``trellis`` : TRELLIS, version précédente, une ou plusieurs vues du même objet.
- ``tripo`` : Tripo, avec une clé et ses crédits offerts ; une photo ou quatre faces.

Un service local (TRELLIS.2 sur un Mac Apple Silicon) se branchera de la même façon : une
classe de plus ici, et une ligne dans ``services``.

Les démonstrations changent sans prévenir. On lit donc la liste de leurs fonctions avant
d'appeler, et on ne donne que les réglages qu'elles annoncent.
"""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import httpx

from brick_factory.config import Settings
from brick_factory.errors import BrickFactoryError

Progress = Callable[[str], None]
VIEWS = ("front", "left", "back", "right")


class ServiceError(BrickFactoryError):
    """Le service n'a pas donné d'objet 3D : on peut essayer le suivant."""


class QuotaError(ServiceError):
    """Temps de calcul gratuit épuisé."""


class Reconstructor(Protocol):
    """Un service photos → 3D."""

    name: str
    label: str
    max_photos: int

    def missing(self) -> str | None:
        """Ce qui manque pour l'employer, ou ``None`` s'il est prêt."""
        ...

    def run(self, photos: Sequence[Path], out: Path, seed: int, progress: Progress) -> None:
        """Écrit l'objet 3D (GLB) dans ``out``. Plusieurs photos : la principale d'abord."""
        ...


def services(settings: Settings) -> dict[str, Reconstructor]:
    """Services connus, dans l'ordre d'essai."""
    token = settings.hf_token.get_secret_value() if settings.hf_token else None
    key = settings.tripo_api_key.get_secret_value() if settings.tripo_api_key else None
    found: list[Reconstructor] = [Trellis2(token), Trellis(token), Tripo(key)]
    return {service.name: service for service in found}


# --- Hugging Face -----------------------------------------------------------------------


class _Space:
    """Démonstration Gradio hébergée par Hugging Face."""

    space: str
    label: str

    def __init__(self, token: str | None = None) -> None:
        self.token = token

    def missing(self) -> str | None:
        import importlib.util

        if importlib.util.find_spec("gradio_client") is None:
            return "bibliothèque absente : lancer uv sync --all-extras"
        return None

    def run(self, photos: Sequence[Path], out: Path, seed: int, progress: Progress) -> None:
        client = None
        try:
            progress(f"connexion à {self.label}")
            client = self._connect(out.parent)
            calls = client.view_api(print_info=False, return_format="dict")["named_endpoints"]
            if "/start_session" in calls:
                client.predict(api_name="/start_session")
            result = self._generate(_Calls(client, calls), photos, seed, progress)
            shutil.copyfile(_glb(result), out)
        except BrickFactoryError:
            raise
        except Exception as error:  # réseau, file d'attente, erreur du service : tout varie
            raise _explain(self.label, error, bool(self.token)) from error
        finally:
            if client is not None:
                client.close()

    def _connect(self, folder: Path) -> Any:
        # La bibliothèque envoie sinon des statistiques d'usage.
        os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
        from gradio_client import Client

        return Client(
            self.space,
            token=self.token,
            verbose=False,
            analytics_enabled=False,
            download_files=folder / "recu",
            httpx_kwargs={"timeout": 120},
        )

    def _generate(
        self, calls: _Calls, photos: Sequence[Path], seed: int, progress: Progress
    ) -> Any:
        raise NotImplementedError


class _Calls:
    """Fonctions annoncées par la démonstration."""

    def __init__(self, client: Any, known: Mapping[str, Any]) -> None:
        self.client = client
        self.known = known

    def __contains__(self, name: str) -> bool:
        return f"/{name}" in self.known

    def names(self) -> list[str]:
        return [name.lstrip("/") for name in self.known]

    def __call__(self, name: str, progress: Progress | None = None, **values: Any) -> Any:
        """Appelle ``name`` avec les seuls réglages qu'elle connaît."""
        if name not in self:
            raise ServiceError(f"le service a changé : la fonction {name} n'existe plus")
        given = {}
        for parameter in self.known[f"/{name}"]["parameters"]:
            key = parameter["parameter_name"]
            if key in values:
                given[key] = values[key]
            elif not parameter.get("parameter_has_default"):
                raise ServiceError(f"le service a changé : réglage inconnu « {key} »")
        job = self.client.submit(api_name=f"/{name}", **given)
        shown = None
        started = time.monotonic()
        while not job.done():
            if time.monotonic() - started > _MAX_WAIT_S:
                job.cancel()
                raise ServiceError("le service n'a pas répondu en 20 minutes")
            rank = getattr(job.status(), "rank", None)
            if progress is not None and rank and rank != shown:
                progress(f"file d'attente : {rank} demande(s) devant")
                shown = rank
            time.sleep(0.5)
        return job.result()


_MAX_WAIT_S = 20 * 60


class Trellis2(_Space):
    name = "trellis2"
    label = "TRELLIS.2"
    space = "microsoft/TRELLIS.2"
    max_photos = 1

    #: Réglages d'origine de la démonstration, pour les champs sans valeur par défaut.
    #: Les briques font 8 mm : ni la finesse ni la texture n'ont besoin du maximum.
    values: Mapping[str, Any] = {
        "resolution": "1024",
        "ss_guidance_strength": 7.5,
        "ss_guidance_rescale": 0.7,
        "ss_sampling_steps": 12,
        "ss_rescale_t": 5.0,
        "shape_slat_guidance_strength": 7.5,
        "shape_slat_guidance_rescale": 0.5,
        "shape_slat_sampling_steps": 12,
        "shape_slat_rescale_t": 3.0,
        "tex_slat_guidance_strength": 1.0,
        "tex_slat_guidance_rescale": 0.0,
        "tex_slat_sampling_steps": 12,
        "tex_slat_rescale_t": 3.0,
        "decimation_target": 100_000,
        "texture_size": 1024,
    }

    def _generate(
        self, calls: _Calls, photos: Sequence[Path], seed: int, progress: Progress
    ) -> Any:
        image = _cut_out(calls, photos[0], progress)
        values = {**self.values, "image": image, "seed": seed}
        progress("calcul de la forme")
        if "generate_glb" in calls:
            return calls("generate_glb", progress, **values)
        calls("image_to_3d", progress, **values)
        progress("préparation du fichier")
        return calls("extract_glb", progress, **values)


class Trellis(_Space):
    name = "trellis"
    label = "TRELLIS (plusieurs vues)"
    space = "trellis-community/TRELLIS"
    max_photos = 6

    values: Mapping[str, Any] = {
        "ss_guidance_strength": 7.5,
        "ss_sampling_steps": 12,
        "slat_guidance_strength": 3.0,
        "slat_sampling_steps": 12,
        "multiimage_algo": "stochastic",
        "mesh_simplify": 0.95,
        "texture_size": 1024,
    }

    def _generate(
        self, calls: _Calls, photos: Sequence[Path], seed: int, progress: Progress
    ) -> Any:
        from gradio_client import handle_file

        if len(photos) == 1:
            image, views = _cut_out(calls, photos[0], progress), []
        else:
            progress("détourage des photos")
            # L'onglet « plusieurs images » se choisit par une fonction sans nom, la deuxième.
            tabs = [name for name in calls.names() if name.startswith("lambda")]
            if len(tabs) < 2:
                raise ServiceError("le service a changé : plusieurs vues impossibles")
            calls(tabs[1])
            gallery = [{"image": handle_file(str(p)), "caption": None} for p in photos]
            cut = calls("preprocess_images", images=gallery)
            image, views = (
                None,
                [{"image": handle_file(_path(item)), "caption": None} for item in cut],
            )
        values = {
            **self.values,
            "image": image,
            "multiimages": views,
            "is_multiimage": len(photos) > 1,
            "seed": seed,
        }
        progress("calcul de la forme")
        if "generate_and_extract_glb" in calls:
            return calls("generate_and_extract_glb", progress, **values)
        calls("image_to_3d", progress, **values)
        progress("préparation du fichier")
        return calls("extract_glb", progress, **values)


def _cut_out(calls: _Calls, photo: Path, progress: Progress) -> Any:
    """Le service enlève le fond, sauf si la photo est déjà détourée."""
    from gradio_client import handle_file

    if "preprocess_image" not in calls:
        return handle_file(str(photo))
    progress("détourage de la photo")
    parameter = calls.known["/preprocess_image"]["parameters"][0]["parameter_name"]
    done = calls("preprocess_image", **{parameter: handle_file(str(photo))})
    return handle_file(_path(done))


def _path(value: Any) -> str:
    """Chemin d'un fichier rendu par Gradio, sous ses diverses formes."""
    if isinstance(value, (str, os.PathLike)):
        return str(value)
    if isinstance(value, (list, tuple)) and value:
        return _path(value[0])
    if isinstance(value, dict):
        for key in ("path", "image", "value", "name"):
            if value.get(key):
                return _path(value[key])
    raise ServiceError("le service a rendu une image illisible")


def _glb(value: Any) -> Path:
    """Fichier GLB dans la réponse, où qu'il soit."""
    todo = [value]
    while todo:
        item = todo.pop(0)
        if isinstance(item, dict):
            todo += item.values()
        elif isinstance(item, (list, tuple)):
            todo += item
        elif isinstance(item, (str, os.PathLike)):
            path = Path(item)
            if path.suffix.lower() == ".glb" and path.is_file():
                return path
    raise ServiceError("le service n'a pas rendu d'objet 3D")


def _explain(label: str, error: Exception, signed_in: bool) -> ServiceError:
    text = " ".join(str(error).split())
    low = text.lower()
    if "quota" in low or "gpu limit" in low or "runs limit" in low:
        advice = (
            "réessayer demain"
            if signed_in
            else "ajouter un jeton Hugging Face gratuit (HF_TOKEN dans .env) ou réessayer demain"
        )
        return QuotaError(f"{label} : temps de calcul gratuit épuisé, {advice}")
    if "401" in low or "invalid token" in low or "unauthorized" in low:
        return ServiceError(f"{label} : jeton Hugging Face refusé, vérifier HF_TOKEN dans .env")
    return ServiceError(f"{label} : {text[:300] or type(error).__name__}")


# --- Tripo ------------------------------------------------------------------------------


class Tripo:
    """API de Tripo (https://developers.tripo3d.ai), payée en crédits, dont une part offerte."""

    name = "tripo"
    label = "Tripo"
    max_photos = 4
    url = "https://openapi.tripo3d.ai/v3"
    model = "v3.5-20261108"
    pause_s = 4.0

    def __init__(self, key: str | None = None) -> None:
        self.key = key

    def missing(self) -> str | None:
        return None if self.key else "clé absente : TRIPO_API_KEY dans .env"

    def run(self, photos: Sequence[Path], out: Path, seed: int, progress: Progress) -> None:
        headers = {"Authorization": f"Bearer {self.key}"}
        try:
            with httpx.Client(headers=headers, timeout=120, transport=_transport()) as client:
                progress("envoi des photos à Tripo")
                tokens = [self._send(client, photo) for photo in photos]
                body: dict[str, Any] = {"model": self.model, "texture": True, "model_seed": seed}
                if len(tokens) == 1:
                    kind, body["input"] = "image-to-model", tokens[0]
                else:
                    kind = "multiview-to-model"
                    body["inputs"] = [
                        {view: token} for view, token in zip(VIEWS, tokens, strict=False)
                    ]
                task = self._data(client.post(f"{self.url}/generation/{kind}", json=body))
                link = self._wait(client, task["task_id"], progress)
            # Le lien est signé : la clé n'a pas à partir vers cet autre serveur.
            with httpx.Client(timeout=120, follow_redirects=True, transport=_transport()) as web:
                response = web.get(link)
                response.raise_for_status()
                out.write_bytes(response.content)
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise ServiceError(f"Tripo : échange interrompu ({type(error).__name__})") from error

    def _send(self, client: httpx.Client, photo: Path) -> str:
        files = {"file": ("photo.png", photo.read_bytes(), "image/png")}
        return str(self._data(client.post(f"{self.url}/files", files=files))["file_token"])

    def _wait(self, client: httpx.Client, task: str, progress: Progress) -> str:
        shown, deadline = -1, time.monotonic() + _MAX_WAIT_S
        while time.monotonic() < deadline:
            data = self._data(client.get(f"{self.url}/tasks/{task}"))
            status = data["status"]
            if status == "success":
                return str(data["output"]["model_url"])
            if status not in ("queued", "running"):
                raise ServiceError(f"Tripo : calcul arrêté ({status})")
            done = int(data.get("progress") or 0)
            if done != shown:
                progress(f"calcul de la forme : {done} %")
                shown = done
            time.sleep(self.pause_s)
        raise ServiceError("Tripo n'a pas répondu en 20 minutes")

    @staticmethod
    def _data(response: httpx.Response) -> dict[str, Any]:
        try:
            answer = response.json()
        except ValueError:
            answer = {}
        if response.is_success and answer.get("code") == 0:
            data: dict[str, Any] = answer["data"]
            return data
        if response.status_code == 401:
            raise ServiceError("Tripo : clé refusée, vérifier TRIPO_API_KEY dans .env")
        reason = str(answer.get("message") or f"réponse {response.status_code}")
        if response.status_code in (402, 403) and "credit" in reason.lower():
            raise QuotaError(f"Tripo : plus de crédits ({reason[:200]})")
        raise ServiceError(f"Tripo : {reason[:200]}")


def _transport() -> httpx.BaseTransport | None:
    """Transport réseau par défaut ; remplacé dans les tests."""
    return None
