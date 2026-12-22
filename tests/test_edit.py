import pytest
from pydantic import ValidationError

from brick_factory.errors import BrickFactoryError
from brick_factory.project.edit import Edit, Selection, apply_edits
from brick_factory.project.model import Brick, BrickModel, place


@pytest.fixture
def model() -> BrickModel:
    return place(
        "Tour",
        [
            Brick(part="3001", color="rouge"),
            Brick(part="3001", color="bleu", z=3, step=2),
            Brick(part="3003", color="rouge", z=6, step=3),
        ],
    )


def _edit(model: BrickModel, *edits: dict[str, object]) -> list[Brick]:
    return apply_edits(model, [Edit.model_validate(e) for e in edits])[0]


def test_recolor_move_replace_delete_add(model: BrickModel) -> None:
    red = _edit(model, {"action": "recolor", "select": {"color": "rouge"}, "color": "vert"})
    assert [b.color for b in red] == [2, 1, 2]
    moved = _edit(model, {"action": "move", "select": {"pieces": [3]}, "dx": 1, "dz": 3})
    assert (moved[2].x, moved[2].z) == (1, 9)
    swapped = _edit(model, {"action": "replace", "select": {"part": "3001"}, "part": "brick_2x3"})
    assert [b.part for b in swapped] == ["brick_2x3", "brick_2x3", "3003"]
    fewer = _edit(model, {"action": "delete", "select": {"box": (0, 0, 5, 4, 4, 9)}})
    assert len(fewer) == 2
    more = _edit(model, {"action": "add", "bricks": [{"part": "3005", "z": 9}]})
    assert len(more) == 4


def test_selections_refer_to_the_starting_version(model: BrickModel) -> None:
    bricks = _edit(
        model,
        {"action": "delete", "select": {"pieces": [1]}},
        {"action": "recolor", "select": {"pieces": [2]}, "color": "noir"},
    )
    assert [(b.part, b.color) for b in bricks] == [("3001", 0), ("3003", 4)]


def test_moving_an_imported_piece_moves_its_matrix() -> None:
    tilted = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0)
    model = place("t", [Brick(part="3001", transform=tilted)])
    (brick,) = _edit(
        model, {"action": "move", "select": {"everything": True}, "dx": 1, "dy": 2, "dz": 1}
    )
    assert brick.transform is not None
    assert brick.transform[:3] == (20, -8, 40)
    with pytest.raises(BrickFactoryError, match="inclinée"):
        _edit(model, {"action": "replace", "select": {"everything": True}, "part": "3003"})


def test_errors(model: BrickModel) -> None:
    with pytest.raises(ValidationError, match="sélection vide"):
        Selection()
    for edit, message in (
        ({"action": "delete", "select": {"pieces": [9]}}, "n° 9"),
        ({"action": "delete", "select": {"color": "vert"}}, "aucune pièce"),
        ({"action": "recolor", "select": {"pieces": [1]}}, "demande color"),
        ({"action": "move"}, "demande select"),
        ({"action": "add"}, "demande bricks"),
    ):
        with pytest.raises(BrickFactoryError, match=message):
            _edit(model, edit)
