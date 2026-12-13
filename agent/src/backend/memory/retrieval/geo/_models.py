"""Spatial inputs consumed by geo retrieval after place resolution."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.places import Boundary, Point


class Nearby(BaseModel):
    """Search for saved place points within a straight-line distance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point: Point
    radius_meters: Annotated[float, Field(gt=0, allow_inf_nan=False)]


class GeoQuery(BaseModel):
    """An exact place lookup with optional containment or proximity criteria."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    place_id: UUID | None = None
    area: Boundary | None = None
    nearby: Nearby | None = None
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @model_validator(mode="after")
    def validate_target(self) -> "GeoQuery":
        """Require a target and a single spatial criterion."""
        if (
            self.place_id is None
            and self.area is None
            and self.nearby is None
            and self.country_code is None
        ):
            raise ValueError("Geo search requires a place, area, or nearby target")
        if self.area is not None and self.nearby is not None:
            raise ValueError("Choose either area containment or proximity")
        return self
