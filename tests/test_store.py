from __future__ import annotations

from datetime import timedelta

import pytest

from brick_factory.config import Settings
from brick_factory.errors import ApprovalError, BrickFactoryError, NotFoundError
from brick_factory.project.model import Brick, place
from brick_factory.project.store import Store, Version


def _add(store: Store, project: str = "tour") -> Version:
    model = place("Tour", [Brick(part="3001"), Brick(part="3003", color="bleu", z=3, step=2)])
    return store.add_version(project, model, model.to_ldraw(), "essai")


@pytest.fixture
def store(settings: Settings) -> Store:
    store = Store(settings)
    store.create_project("Tour")
    return store


def test_projects(store: Store) -> None:
    assert store.create_project("Château d'eau").id == "chateau-d-eau"
    assert store.project("Château d'eau").latest == 0
    for name in ("tour", "  ", "Calibration"):  # existe déjà, vide, réservé
        with pytest.raises(BrickFactoryError):
            store.create_project(name)
    with pytest.raises(NotFoundError, match="tour"):
        store.project("fusée")


def test_versions_are_kept(store: Store) -> None:
    first, second = _add(store), _add(store)
    assert (first.number, second.number) == (1, 2)
    assert store.version("Tour").number == 2
    assert store.version("tour", 1).note == "essai"
    assert len(store.load_model(first).bricks) == 2
    assert store.load_ldraw(first).count("0 STEP") == 2
    with pytest.raises(NotFoundError):
        store.version("tour", 9)


def test_approval_lifecycle(store: Store) -> None:
    version = _add(store)
    assert store.approval_status(version).status == "none"
    with pytest.raises(ApprovalError):
        store.require_token(version, "model")

    assert store.approve(version, version.digest).valid
    assert len(store.require_token(version, "model")) > 30
    # Valider un modèle ne permet pas d'imprimer, ni ne valide la version suivante.
    with pytest.raises(ApprovalError):
        store.require_token(version, "print")
    assert store.approval_status(_add(store)).status == "none"

    assert store.revoke(version).status == "revoked"
    with pytest.raises(ApprovalError):
        store.require_token(version, "model")


def test_approval_expires(store: Store) -> None:
    version = _add(store)
    status = store.approve(version, version.digest, ttl=timedelta(seconds=-1))
    assert status.status == "expired"
    with pytest.raises(ApprovalError):
        store.require_token(version, "model")


def test_changed_file_voids_approval(store: Store) -> None:
    version = _add(store)
    store.approve(version, version.digest)
    folder = store.version_dir("tour", 1)
    (folder / ".DS_Store").write_text("Finder")  # sans effet
    assert store.approval_status(version).valid
    with (folder / "model.ldr").open("a") as handle:
        handle.write("0\n")
    assert store.approval_status(version).status == "modified"
    with pytest.raises(ApprovalError):
        store.require_token(version, "model")
    with pytest.raises(ApprovalError):
        store.approve(version, version.digest)


def test_approval_needs_the_digest_on_screen(store: Store) -> None:
    with pytest.raises(ApprovalError):
        store.approve(_add(store), "autre")


def test_view_revision(store: Store, settings: Settings) -> None:
    assert store.view() == {"rev": 0, "kind": "empty"}
    store.set_view("part", part="3001", color="4")
    view = Store(settings).set_view("project", project="tour", version=1)
    assert view["rev"] == 2
    assert store.view() == view


def test_model_errors_name_the_brick() -> None:
    with pytest.raises(NotFoundError, match="brique n° 2"):
        place("x", [Brick(part="3001"), Brick(part="3001", color="zzz")])
    with pytest.raises(BrickFactoryError, match="vide"):
        place("x", [])
