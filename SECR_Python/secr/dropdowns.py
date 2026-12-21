"""Dropdown reference data the rule-based normalizer validates against.

The combinations a client may use are in three esgdb tables (the same ones Review Data's dropdowns read):

* ``DropdownOtherFuelMapping``           EmissionSource + FuelName + MeasurementUnitType
* ``DropdownTransportVehicleMapping``    TransportCategoryName + VehicleName
* ``DropdownTransportConversionMapping`` VehicleName + FuelName + MeasurementUnitType + VehicleClass

Metrics are checked against ``RefMetricType`` (the standard types, ``BusinessPartnerGroupId IS NULL``) and
``RefMetricScope``, matched by code or name as ``LoadMetricInputData`` does.

Only active, not deleted rows are used. The values are matched ignoring case and extra spaces, and are written
back in the table's own spelling, because the Load* procedures and Review Data compare them as text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

_SQL = {
    "other_fuels": "SELECT EmissionSource, FuelName, MeasurementUnitType FROM DropdownOtherFuelMapping "
                   "WHERE IsActive = 1 AND IsDeleted = 0",
    "vehicles": "SELECT TransportCategoryName, VehicleName FROM DropdownTransportVehicleMapping "
                "WHERE IsActive = 1 AND IsDeleted = 0",
    "conversions": "SELECT VehicleName, FuelName, MeasurementUnitType, VehicleClass "
                   "FROM DropdownTransportConversionMapping WHERE IsActive = 1 AND IsDeleted = 0",
    "metric_types": "SELECT Code, Name FROM RefMetricType WHERE BusinessPartnerGroupId IS NULL AND IsDeleted = 0",
    "metric_scopes": "SELECT Code, Name FROM RefMetricScope WHERE IsDeleted = 0",
}


def norm(value) -> str:
    """Comparison key: trimmed, lower case, single spaces."""
    return re.sub(r"\s+", " ", "" if value is None else str(value)).strip().lower()


def unit_kind(unit: str) -> str:
    """litres / kg / tonnes / kwh / gj / miles / km as typed by a client (singular and short forms accepted)."""
    u = norm(unit)
    return {"litre": "litres", "l": "litres", "ltr": "litres", "tonne": "tonnes", "t": "tonnes", "mile": "miles",
            "kilometres": "km", "kilometers": "km", "kms": "km"}.get(u, u)


def other_fuel_kind(unit_type: str) -> str:
    """'Volume: litres' / 'Weight - kg' / 'Weight: tonnes' / 'kWh' -> litres / kg / tonnes / kwh."""
    t = norm(unit_type)
    m = re.match(r"^(?:volume|weight)\s*[:\-]\s*(.+)$", t)
    return unit_kind(m.group(1)) if m else t


_TRANSPORT_KINDS = {"mileage": "distance", "cost": "cost", "kwh": "kwh", "volume litres": "litres",
                    "weight kg": "kg", "weight tonnes": "tonnes"}


def transport_kind(unit_type: str) -> tuple[str, str]:
    """'Volume litres: petrol' -> ('litres', 'petrol'); 'Cost' -> ('cost', '')."""
    base, _, variant = norm(unit_type).partition(":")
    return _TRANSPORT_KINDS.get(base.strip(), base.strip()), variant.strip()


@dataclass
class DropdownReference:
    other_fuels: list[tuple[str, str, str]] = field(default_factory=list)   # (source, fuel, unit type)
    vehicles: list[tuple[str, str]] = field(default_factory=list)           # (category, vehicle)
    conversions: list[tuple[str, str, str, str]] = field(default_factory=list)  # (vehicle, fuel, unit type, class)
    metric_types: list[tuple[str, str]] = field(default_factory=list)       # (code, name)
    metric_scopes: list[tuple[str, str]] = field(default_factory=list)      # (code, name)

    @classmethod
    def from_session(cls, session) -> "DropdownReference":
        """Read the three tables. Raises when one cannot be read or is empty (the caller then skips the rules)."""
        def s(v):
            return "" if v is None else str(v).strip()

        ref = cls(
            [(s(r["EmissionSource"]), s(r["FuelName"]), s(r["MeasurementUnitType"]))
             for r in session.query(_SQL["other_fuels"])],
            [(s(r["TransportCategoryName"]), s(r["VehicleName"])) for r in session.query(_SQL["vehicles"])],
            [(s(r["VehicleName"]), s(r["FuelName"]), s(r["MeasurementUnitType"]), s(r["VehicleClass"]))
             for r in session.query(_SQL["conversions"])],
            [(s(r["Code"]), s(r["Name"])) for r in session.query(_SQL["metric_types"])],
            [(s(r["Code"]), s(r["Name"])) for r in session.query(_SQL["metric_scopes"])])
        empty = [n for n, rows in (("DropdownOtherFuelMapping", ref.other_fuels),
                                   ("DropdownTransportVehicleMapping", ref.vehicles),
                                   ("DropdownTransportConversionMapping", ref.conversions),
                                   ("RefMetricType", ref.metric_types),
                                   ("RefMetricScope", ref.metric_scopes)) if not rows]
        if empty:
            raise ValueError("no active rows in " + ", ".join(empty))
        return ref

    # ------------------------------------------------------------------ other fuels
    def emission_source(self, value: str) -> str | None:
        return next((s for s, _f, _t in self.other_fuels if norm(s) == norm(value)), None)

    def other_fuel(self, source: str, fuel: str) -> tuple[str, dict[str, str]] | None:
        """(fuel in the table's spelling, {unit kind: unit type}) or None when the pair is not in the table."""
        kinds, name = {}, None
        for s, f, t in self.other_fuels:
            if norm(s) == norm(source) and norm(f) == norm(fuel):
                name = f
                kinds.setdefault(other_fuel_kind(t), t)
        return (name, kinds) if name is not None else None

    def fuel_less_source(self, source: str) -> bool:
        """True for a source the table lists without a fuel (Purchased cooling)."""
        return any(norm(s) == norm(source) and not f for s, f, _t in self.other_fuels)

    # ------------------------------------------------------------------ metrics
    def metric_type(self, value: str) -> str | None:
        """The standard metric type's name for a code or name (any case), else None."""
        key = norm(value)
        return (next((n for c, n in self.metric_types if norm(c) == key), None)
                or next((n for _c, n in self.metric_types if norm(n) == key), None))

    def metric_scope(self, value: str) -> str | None:
        """The scope's name for a code or name (any case), else None."""
        key = norm(value)
        return next((n for c, n in self.metric_scopes if key in (norm(c), norm(n))), None)

    def metric_scope_by_code(self, code: str) -> str | None:
        return next((n for c, n in self.metric_scopes if norm(c) == norm(code)), None)

    # ------------------------------------------------------------------ transport
    def category(self, value: str) -> str | None:
        return next((c for c, _v in self.vehicles if norm(c) == norm(value)), None)

    def vehicle(self, category: str, value: str) -> str | None:
        return next((v for c, v in self.vehicles if norm(c) == norm(category) and norm(v) == norm(value)), None)

    def fuel(self, vehicle: str, value: str) -> str | None:
        return next((f for v, f, _t, _c in self.conversions if norm(v) == norm(vehicle) and norm(f) == norm(value)),
                    None)

    def unit_types(self, vehicle: str, fuel: str) -> list[str]:
        seen: list[str] = []
        for v, f, t, _c in self.conversions:
            if norm(v) == norm(vehicle) and norm(f) == norm(fuel) and t not in seen:
                seen.append(t)
        return seen

    def vehicle_classes(self, vehicle: str, fuel: str) -> list[str]:
        return [c for v, f, t, c in self.conversions
                if norm(v) == norm(vehicle) and norm(f) == norm(fuel) and transport_kind(t)[0] == "distance"]

    def pick_unit_type(self, vehicle: str, fuel: str, kind: str) -> tuple[str, bool] | None:
        """The table's unit type for this vehicle + fuel + kind (distance / cost / litres / kwh / kg / tonnes).

        (type, assumed): ``assumed`` is True when the table only has fuel-specific variants ('Cost: petrol',
        'Cost: unknown') and the 'unknown' one was taken. None when the table has none.
        """
        options = [t for t in self.unit_types(vehicle, fuel) if transport_kind(t)[0] == kind]
        plain = [t for t in options if not transport_kind(t)[1]]
        if plain:
            return plain[0], False
        unknown = [t for t in options if transport_kind(t)[1] == "unknown"]
        if unknown:
            return unknown[0], True
        return (options[0], True) if options else None

    def match_class(self, vehicle: str, fuel: str, value: str) -> tuple[str, bool] | None:
        """(vehicle class, ambiguous). A class is valid as written, or as the end of a table class such as
        'Electricity: Car - Small' (battery electric and plug-in hybrid rows carry that prefix). None = not valid."""
        classes = self.vehicle_classes(vehicle, fuel)
        exact = [c for c in classes if norm(c) == norm(value)]
        if exact:
            return exact[0], False
        ends = [c for c in classes if norm(c.split(":", 1)[-1]) == norm(value)]
        if len(ends) == 1:
            return ends[0], False
        if ends:  # e.g. PHEV has an 'Electricity:' and a 'Fuel:' row: the distance can be split downstream
            return value.strip(), True
        return None

    def names(self, rows: Iterable[str], limit: int = 6) -> str:
        uniq = sorted({r for r in rows if r})
        return ", ".join(uniq[:limit]) + (", ..." if len(uniq) > limit else "")
