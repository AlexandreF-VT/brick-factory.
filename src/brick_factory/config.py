"""Configuration de Brick Factory.

Ordre de priorité : variables d'environnement ``BRICK_FACTORY_*`` > fichier
``.env`` à la racine du dépôt > valeurs par défaut.

Les secrets (clé API Rebrickable) ne sont jamais écrits dans le dépôt : ils
vivent dans ``.env`` (ignoré par Git) ou dans le trousseau du Mac.
"""

from __future__ import annotations

import shutil
from functools import lru_cache
from pathlib import Path

from platformdirs import user_cache_path, user_data_path
from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_NAME = "brick-factory"

#: Racine du dépôt (là où se trouvent ``profiles/`` et ``viewer/``).
REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Réglages du moteur, lus depuis l'environnement."""

    model_config = SettingsConfigDict(
        env_prefix="BRICK_FACTORY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    data_dir: Path = Field(default_factory=lambda: user_data_path(APP_NAME))
    """Données persistantes : base SQLite, profils calibrés, catalogue."""
    cache_dir: Path = Field(default_factory=lambda: user_cache_path(APP_NAME))
    """Fichiers régénérables : maillages, rendus, slicing."""
    projects_dir: Path = Field(default_factory=lambda: REPO_ROOT / "projects")
    """Projets de l'utilisateur (hors Git)."""
    profiles_dir: Path = Field(default_factory=lambda: REPO_ROOT / "profiles")
    backup_dir: Path = Field(default_factory=lambda: Path.home() / "Sauvegardes Brick Factory")
    """Sauvegardes des projets (``bf backup``)."""

    ldraw_library: Path | None = None
    """Bibliothèque LDraw. Par défaut, celle téléchargée par pyldraw3."""
    rebrickable_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("BRICK_FACTORY_REBRICKABLE_API_KEY", "REBRICKABLE_API_KEY"),
    )
    """Clé API Rebrickable (gratuite). Aussi lue depuis ``REBRICKABLE_API_KEY``."""

    # P7 : services photos → 3D, tous facultatifs.
    hf_token: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("BRICK_FACTORY_HF_TOKEN", "HF_TOKEN")
    )
    """Jeton Hugging Face gratuit : plus de temps de calcul par jour pour TRELLIS."""
    tripo_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("BRICK_FACTORY_TRIPO_API_KEY", "TRIPO_API_KEY"),
    )
    """Clé du service de secours Tripo."""

    # Programmes externes (P1–P6). Vide = recherche dans le PATH et /Applications.
    bambu_studio: Path | None = None
    orcaslicer: Path | None = None
    lpub3d: Path | None = None
    leocad: Path | None = None
    ldview: Path | None = None
    blender: Path | None = None

    viewer_dist: Path = Field(default_factory=lambda: REPO_ROOT / "viewer" / "dist")
    """Visionneuse compilée (``npm run build``)."""

    api_host: str = "127.0.0.1"
    api_port: int = 8765
    share_port: int = 8766
    """Notice suivie sur l'iPhone ou l'iPad : ouvert seulement pendant un partage."""

    printer_adapter: str = "simulated"
    """Adaptateur d'imprimante : ``simulated`` tant que la X2D n'est pas là."""
    simulated_speed: float = Field(default=600.0, gt=0)
    """Vitesse de l'imprimante simulée : 600 = dix heures en une minute."""

    @field_validator("backup_dir")
    @classmethod
    def _home(cls, path: Path) -> Path:
        return path.expanduser()  # « ~ » écrit dans .env

    @property
    def approval_key_file(self) -> Path:
        """Clé des validations d'impression, enfermée par le code d'Alexandre."""
        return self.data_dir / "approval_key.json"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.cache_dir, self.projects_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


#: Emplacements habituels des applications sur macOS, par outil.
MAC_APP_BINARIES: dict[str, tuple[str, ...]] = {
    "bambu_studio": ("/Applications/BambuStudio.app/Contents/MacOS/BambuStudio",),
    "orcaslicer": ("/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",),
    "lpub3d": (
        "/Applications/LPub3D.app/Contents/MacOS/LPub3D",
        "/Applications/LPub3D.app/Contents/MacOS/lpub3d",
    ),
    "leocad": ("/Applications/LeoCAD.app/Contents/MacOS/LeoCAD",),
    "ldview": ("/Applications/LDView.app/Contents/MacOS/LDView",),
    "blender": ("/Applications/Blender.app/Contents/MacOS/Blender",),
}

#: Noms de commandes à chercher dans le PATH, par outil.
PATH_NAMES: dict[str, tuple[str, ...]] = {
    "bambu_studio": ("bambu-studio", "BambuStudio"),
    "orcaslicer": ("orca-slicer", "OrcaSlicer"),
    "lpub3d": ("lpub3d", "LPub3D"),
    "leocad": ("leocad", "LeoCAD"),
    "ldview": ("ldview", "LDView"),
    "blender": ("blender", "Blender"),
}


def find_tool(name: str, settings: Settings | None = None) -> Path | None:
    """Trouve un programme externe : réglage explicite, PATH, puis /Applications."""
    settings = settings or get_settings()
    explicit = getattr(settings, name, None)
    if explicit is not None:
        return Path(explicit) if Path(explicit).exists() else None
    for candidate in PATH_NAMES.get(name, ()):
        found = shutil.which(candidate)
        if found:
            return Path(found)
    for candidate in MAC_APP_BINARIES.get(name, ()):
        if Path(candidate).exists():
            return Path(candidate)
    return None
