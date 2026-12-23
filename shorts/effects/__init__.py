"""The transitions from one meme of a video to the next. They're drawn here, frame by frame: nothing to download.

    draw = EFFECTS["spin"].make(random.Random())
    frame = draw(a, b, 0.3)     # 30% of the way from picture a to picture b

a and b are whole frames (BGR arrays of the same size), without the caption, which stays in place. draw() is called with
t rising from 0 to 1, never changes a or b, and gives a at 0 and b at 1. What's random in an effect (the direction of a
whip, the shape of a tear) is chosen by make(), so every use of it looks a bit different.

To add one: a function that takes the rng and returns draw(), with @effect, in the module of its group. Its name is what a
video's recipe has, so it isn't to be changed.
"""
from shorts.effects.base import EFFECTS, Effect
from shorts.effects import camera, space, pieces, shapes, distortion, screen  # noqa: F401: they fill EFFECTS, in this order

__all__ = ["EFFECTS", "Effect"]
