"""Provider-neutral place mentions, geography, and resolution results."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Position = tuple[Longitude, Latitude]
Ring = Annotated[tuple[Position, ...], Field(min_length=4)]
PolygonCoordinates = Annotated[tuple[Ring, ...], Field(min_length=1)]


class PlaceMention(BaseModel):
    """Text and qualifiers supplied by the memory workflow."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Name
    country_code: CountryCode | None = None
    parent_region: Name | None = None
    kind: Name | None = None


class PlaceLinkContext(BaseModel):
    """Current place mention context and preceding messages, newest first."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    current: Name
    previous: tuple[Name, ...] = Field(default=(), max_length=2)


class Point(BaseModel):
    """A WGS84 GeoJSON point in longitude, latitude order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["Point"] = "Point"
    coordinates: Position


class Polygon(BaseModel):
    """A GeoJSON polygon with one exterior ring and optional interior rings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["Polygon"] = "Polygon"
    coordinates: PolygonCoordinates


class MultiPolygon(BaseModel):
    """A GeoJSON boundary made up of multiple polygons."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["MultiPolygon"] = "MultiPolygon"
    coordinates: Annotated[tuple[PolygonCoordinates, ...], Field(min_length=1)]


Boundary = Annotated[Polygon | MultiPolygon, Field(discriminator="type")]


class PlaceCandidate(PlaceMention):
    """A lookup candidate whose geography carries source provenance."""

    provider: Name
    provider_place_id: Name | None = None
    aliases: tuple[Name, ...] = ()
    point: Point | None = None
    boundary: Boundary | None = None


class Place(PlaceMention):
    """A canonical account-owned record matching the ``places`` table."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    account_id: UUID
    place_id: UUID
    provider: Name
    provider_place_id: Name | None = None
    description: str = ""
    point_geometry: Point | None = None
    boundary_geometry: Boundary | None = None


class PlaceResolution(BaseModel):
    """Candidates in resolver order. Only a single candidate resolves the mention."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidates: tuple[Place | PlaceCandidate, ...] = ()

    @property
    def match(self) -> Place | PlaceCandidate | None:
        """Return the candidate only when it is unambiguous."""
        return self.candidates[0] if len(self.candidates) == 1 else None
