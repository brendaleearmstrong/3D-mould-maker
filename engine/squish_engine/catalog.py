"""What the engine offers, for the lab's menus."""
from .shapes import SHAPES
from .textures import PATTERNS

TEXTURE_GROUPS = {
    "Soft": ["fur", "hair", "curls", "knit", "weave", "quilt"],
    "Animal": ["leather", "scales", "feathers", "wrinkles"],
    "Food": ["waffle", "crust", "sponge", "seeds", "sprinkles"],
    "Patterns and nature": ["ribs", "rings", "bumps", "dimples", "waves", "crumpled", "bark", "stone", "cracks"],
}

SHAPE_LABELS = {
    "ball": "Ball", "egg": "Egg", "capsule": "Capsule", "rounded_box": "Rounded box",
    "doughnut": "Doughnut", "heart": "Heart", "star": "Star", "cylinder": "Cylinder",
    "cone": "Cone", "drop": "Drop", "dome": "Dome",
}


def catalog() -> dict:
    assert set(SHAPE_LABELS) == set(SHAPES)
    assert {t for g in TEXTURE_GROUPS.values() for t in g} == set(PATTERNS)
    return {"shapes": [{"id": k, "label": v} for k, v in SHAPE_LABELS.items()],
            "textures": TEXTURE_GROUPS}
