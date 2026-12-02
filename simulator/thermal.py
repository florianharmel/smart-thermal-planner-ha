"""Independent first-order synthetic room for automated tests and local experiments."""

from dataclasses import dataclass
from math import exp


@dataclass
class Room:
    temperature: float
    loss_coefficient: float = 0.045
    heat_capacity_rate: float = 1.65

    def advance(self, outdoor: float, heating_fraction: float, hours: float) -> float:
        equilibrium = outdoor + heating_fraction * self.heat_capacity_rate / self.loss_coefficient
        self.temperature = equilibrium + (self.temperature - equilibrium) * exp(
            -hours * self.loss_coefficient
        )
        return self.temperature


if __name__ == "__main__":
    room = Room(10)
    for hour in range(13):
        print(f"{hour:2} h  {room.temperature:5.2f} °C")
        room.advance(2, 1, 1)
