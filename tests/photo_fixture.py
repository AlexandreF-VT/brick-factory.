"""Fausses photos, et faux service photos → 3D au format des démonstrations Gradio."""

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from brick_factory.engine.samples import sample


def photo(path: Path, size: tuple[int, int] = (900, 700), **save: Any) -> Path:
    """Un objet rouge et net sur un fond clair."""
    image = Image.new("RGB", size, "#D9D9D9")
    draw = ImageDraw.Draw(image)
    w, h = size
    draw.rectangle((w * 0.3, h * 0.4, w * 0.7, h * 0.8), fill="#B40000", outline="black", width=4)
    for k in range(6):
        x = w * (0.34 + 0.06 * k)
        draw.ellipse((x, h * 0.5, x + w * 0.03, h * 0.54), fill="white")
    image.save(path, **save)
    return path


def glb(path: Path, name: str = "voiture") -> Path:
    """Forme d'exemple au format des services : GLB, Y vers le haut."""
    import numpy as np
    import trimesh

    meshes = sample(name)
    for mesh in meshes:
        mesh.apply_transform(np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1.0]]))
    trimesh.Scene(meshes).export(path)
    return path


class Job:
    def __init__(self, value: Any) -> None:
        self.value = value

    def done(self) -> bool:
        return True

    def result(self) -> Any:
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class FakeClient:
    """Imite ``gradio_client.Client`` : mêmes méthodes, mêmes refus."""

    def __init__(self, functions: dict[str, tuple[list[str], Any]]) -> None:
        self.functions = functions
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def view_api(self, **_: Any) -> dict[str, Any]:
        return {
            "named_endpoints": {
                f"/{name}": {
                    "parameters": [
                        {"parameter_name": p.rstrip("?"), "parameter_has_default": p[-1] == "?"}
                        for p in parameters
                    ]
                }
                for name, (parameters, _) in self.functions.items()
            }
        }

    def submit(self, api_name: str, **values: Any) -> Job:
        name = api_name.lstrip("/")
        parameters, value = self.functions[name]
        allowed = {p.rstrip("?") for p in parameters}
        assert set(values) <= allowed
        assert {p for p in parameters if p[-1] != "?"} <= set(values)
        self.calls.append((name, values))
        return Job(value)

    def predict(self, api_name: str) -> Any:
        return self.submit(api_name).result()

    def close(self) -> None:
        self.calls.append(("fermé", {}))
