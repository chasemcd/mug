"""MountainCar, played in the browser of the participant.

This is the study of ``examples.mountain_car.study`` with one word changed:
the game is written with ``client_side=True``. The server does not step the
environment. The browser of the participant runs it (through Pyodide) and
reports the run, and the server checks the run afterwards.

Run it from the top folder of the repository::

    uv run python -m examples.mountain_car.browser_demo
"""

from __future__ import annotations

from examples.mountain_car.study import mountain_car_study

if __name__ == "__main__":
    mountain_car_study(client_side=True).run()
