"""MountainCar, stepped on the server. One participant.

The study is in ``examples.mountain_car.study``. This file starts it.

Run it from the top folder of the repository::

    uv run python -m examples.mountain_car.native_demo
"""

from __future__ import annotations

from examples.mountain_car.study import mountain_car_study

if __name__ == "__main__":
    mountain_car_study().run()
