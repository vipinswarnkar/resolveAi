"""Opt-in pagination for list endpoints.

Backward compatible: without ``limit`` a list endpoint returns everything, as before. With ``limit`` (and
optionally ``offset``) it returns that slice. Every list response carries ``X-Total-Count`` (the number of rows
matching the filters, before slicing) so a client can render pages without a second request.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, TypeVar

from fastapi import Depends, Query, Response

T = TypeVar("T")
MAX_LIMIT = 500


@dataclass(frozen=True)
class Paging:
    limit: int | None = None
    offset: int = 0


def get_paging(
    limit: Annotated[int | None, Query(ge=1, le=MAX_LIMIT, description="Maximum rows to return (omit for all)")] = None,
    offset: Annotated[int, Query(ge=0, le=1_000_000, description="Rows to skip")] = 0,
) -> Paging:
    return Paging(limit=limit, offset=offset)


PagingParams = Annotated[Paging, Depends(get_paging)]


def set_total(response: Response, total: int) -> None:
    response.headers["X-Total-Count"] = str(total)


def paginate(items: Sequence[T], paging: Paging, response: Response) -> list[T]:
    """Slice an already-loaded, already-ordered, already-owner-scoped list and report the total."""
    set_total(response, len(items))
    end = None if paging.limit is None else paging.offset + paging.limit
    return list(items[paging.offset:end])
