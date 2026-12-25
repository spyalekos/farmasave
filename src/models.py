from dataclasses import dataclass, field


@dataclass
class Medication:
    id: int
    name: str
    type: str
    pieces_per_box: int
    current_boxes: int
    current_pieces: float

    @property
    def total_pieces(self) -> float:
        return float(self.current_pieces) + (self.current_boxes * self.pieces_per_box)


@dataclass
class Dosage:
    med_id: int
    dosage_per_day: float
    dose_amount: float = 1.0
    schedule_times: list[str] = field(default_factory=lambda: ["Πρωί"])
    frequency_type: str = "daily"  # 'daily' | 'every_n_days' | 'weekdays'
    frequency_value: str = "1"     # '1', '2', ... or '0,2,4' (Mon=0..Sun=6)
    meal_relation: str = "Οποτεδήποτε"
