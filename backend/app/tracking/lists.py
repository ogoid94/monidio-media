"""Tracking custom lists and built-in Favourites operations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.tracking.episodes import (
    decode_tracking_cursor,
    encode_tracking_cursor,
    resolve_and_ensure_stored,
)
from app.tracking.exceptions import ImmutableListError, TrackingNotFoundError
from app.tracking.library import fetch_media_metadata_map
from app.tracking.models import ListItem
from app.tracking.schemas import (
    BulkActionResponse,
    ListCreateRequest,
    ListItemAddRequest,
    ListItemResponse,
    ListItemsPageResponse,
    ListReorderRequest,
    ListSummaryResponse,
    ListUpdateRequest,
)
from app.users.models import List


async def get_or_create_favourites_list(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> List:
    """Retrieve the user's built-in Favourites list."""
    stmt = select(List).where(List.user_id == user_id, List.kind == "favourites")
    fav = (await session.execute(stmt)).scalar_one_or_none()
    if fav is None:
        now = datetime.now(UTC)
        await session.execute(
            pg_insert(List)
            .values(
                user_id=user_id,
                name="Favourites",
                description="Built-in favourites list",
                kind="favourites",
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing()  # two requests at once
        )
        fav = (await session.execute(stmt)).scalar_one()
    return fav


async def list_user_lists(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> list[ListSummaryResponse]:
    """Return all lists for user_id (Favourites first, then custom lists by created_at ASC)."""
    await get_or_create_favourites_list(session, user_id)

    count_subq = (
        select(ListItem.list_id, func.count(ListItem.media_id).label("cnt"))
        .group_by(ListItem.list_id)
        .subquery()
    )
    stmt = (
        select(List, func.coalesce(count_subq.c.cnt, 0))
        .outerjoin(count_subq, count_subq.c.list_id == List.id)
        .where(List.user_id == user_id)
        .order_by((List.kind == "favourites").desc(), List.created_at.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        ListSummaryResponse(
            id=lst.id,
            user_id=lst.user_id,
            name=lst.name,
            description=lst.description,
            kind=lst.kind,
            item_count=int(cnt),
            created_at=lst.created_at,
            updated_at=lst.updated_at,
        )
        for lst, cnt in rows
    ]


async def create_custom_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: ListCreateRequest,
) -> ListSummaryResponse:
    """Create a custom list for user_id."""
    now = datetime.now(UTC)
    lst = List(
        user_id=user_id,
        name=req.name.strip(),
        description=req.description,
        kind="custom",
        created_at=now,
        updated_at=now,
    )
    session.add(lst)
    await session.flush()
    return ListSummaryResponse(
        id=lst.id,
        user_id=lst.user_id,
        name=lst.name,
        description=lst.description,
        kind="custom",
        item_count=0,
        created_at=lst.created_at,
        updated_at=lst.updated_at,
    )


async def update_custom_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    req: ListUpdateRequest,
) -> ListSummaryResponse:
    """Update custom list name/description; built-in Favourites cannot be renamed (PRD T-8)."""
    stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")
    if lst.kind == "favourites":
        raise ImmutableListError("Built-in Favourites list cannot be renamed or modified.")

    if req.name is not None:
        lst.name = req.name.strip()
    if "description" in req.model_fields_set:
        lst.description = req.description
    lst.updated_at = datetime.now(UTC)
    await session.flush()

    cnt = int(
        (
            await session.execute(
                select(func.count(ListItem.media_id)).where(ListItem.list_id == lst.id)
            )
        ).scalar_one()
        or 0
    )
    return ListSummaryResponse(
        id=lst.id,
        user_id=lst.user_id,
        name=lst.name,
        description=lst.description,
        kind="custom",
        item_count=cnt,
        created_at=lst.created_at,
        updated_at=lst.updated_at,
    )


async def delete_custom_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
) -> None:
    """Delete a custom list; built-in Favourites cannot be deleted (PRD T-8)."""
    stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")
    if lst.kind == "favourites":
        raise ImmutableListError("Built-in Favourites list cannot be deleted.")

    await session.delete(lst)
    await session.flush()


def _item_response(item: ListItem, meta: dict[str, Any]) -> ListItemResponse:
    return ListItemResponse(
        list_id=item.list_id,
        media_id=item.media_id,
        kind=meta.get("kind", "movie"),
        tmdb_id=meta.get("tmdb_id"),
        anilist_id=meta.get("anilist_id"),
        external_id=meta.get("external_id"),
        title=meta.get("title", "Untitled"),
        release_year=meta.get("release_year"),
        poster_path=meta.get("poster_path"),
        is_adult=bool(meta.get("is_adult", False)),
        position=item.position,
        added_at=item.added_at,
    )


async def add_item_to_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    req: ListItemAddRequest,
) -> ListItemResponse:
    """Add a media item to a list (idempotent)."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    media = await resolve_and_ensure_stored(session, req.media_id)

    item_stmt = select(ListItem).where(
        ListItem.list_id == list_id,
        ListItem.media_id == media.id,
    )
    item = (await session.execute(item_stmt)).scalar_one_or_none()
    if item is None:
        now = datetime.now(UTC)
        if req.position is not None:
            pos = req.position
        else:
            max_pos = (
                await session.execute(
                    select(func.coalesce(func.max(ListItem.position), 0)).where(
                        ListItem.list_id == list_id
                    )
                )
            ).scalar_one()
            pos = int(max_pos or 0) + 1

        item = ListItem(
            list_id=list_id,
            media_id=media.id,
            position=pos,
            added_at=now,
        )
        lst.updated_at = now
        session.add(item)
        await session.flush()

    meta_map = await fetch_media_metadata_map(session, [media.id])
    return _item_response(item, meta_map.get(item.media_id, {}))


async def remove_item_from_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    media_id: uuid.UUID,
) -> None:
    """Remove a media item from a user list."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    res = await session.execute(
        delete(ListItem).where(
            ListItem.list_id == list_id,
            ListItem.media_id == media_id,
        )
    )
    if getattr(res, "rowcount", 0) == 0:
        raise TrackingNotFoundError(f"Media {media_id} not found in list {list_id}.")

    lst.updated_at = datetime.now(UTC)
    await session.flush()


async def reorder_list_items(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    req: ListReorderRequest,
) -> ListItemsPageResponse:
    """Update explicit item positions in a user list (PRD T-8).

    Returns as many items as were sent, so a list that was loaded in pages stays complete.
    """
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    # Titles that aren't loaded on the page yet keep their order after the sent ones
    items_stmt = (
        select(ListItem)
        .where(ListItem.list_id == list_id)
        .order_by(ListItem.position, ListItem.media_id)
    )
    existing_items = {
        it.media_id: it for it in (await session.execute(items_stmt)).scalars().all()
    }

    pos = 1
    for mid in req.media_ids:
        if mid in existing_items:
            existing_items[mid].position = pos
            pos += 1

    for mid, it in existing_items.items():
        if mid not in req.media_ids:
            it.position = pos
            pos += 1

    lst.updated_at = datetime.now(UTC)
    await session.flush()
    return await list_items_in_list(session, user_id, list_id, limit=len(req.media_ids))


async def list_items_in_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    *,
    limit: int = 24,
    cursor: str | None = None,
) -> ListItemsPageResponse:
    """Keyset-paginated items in a list ordered by (position ASC, media_id ASC)."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    if (await session.execute(lst_stmt)).scalar_one_or_none() is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    stmt = select(ListItem).where(ListItem.list_id == list_id)
    if cursor:
        try:
            raw_pos, raw_id = decode_tracking_cursor(cursor)
            cursor_pos = int(raw_pos)
            cursor_mid = uuid.UUID(raw_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "Malformed pagination cursor.", status_code=status.HTTP_400_BAD_REQUEST
            ) from exc
        stmt = stmt.where(
            or_(
                ListItem.position > cursor_pos,
                and_(ListItem.position == cursor_pos, ListItem.media_id > cursor_mid),
            )
        )

    stmt = stmt.order_by(ListItem.position.asc(), ListItem.media_id.asc()).limit(
        limit + 1
    )
    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    kept = rows[:limit]

    meta_map = await fetch_media_metadata_map(session, [it.media_id for it in kept])
    items = [_item_response(it, meta_map.get(it.media_id, {})) for it in kept]

    next_cursor = (
        encode_tracking_cursor(kept[-1].position, str(kept[-1].media_id))
        if has_more and kept
        else None
    )
    return ListItemsPageResponse(items=items, next_cursor=next_cursor)


async def bulk_remove_list_items(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    media_ids: list[uuid.UUID],
) -> BulkActionResponse:
    """Remove multiple media items from a user list in one operation."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    unique_ids = list(dict.fromkeys(media_ids))
    if not unique_ids:
        return BulkActionResponse(updated=0)

    res = await session.execute(
        delete(ListItem).where(
            ListItem.list_id == list_id,
            ListItem.media_id.in_(unique_ids),
        )
    )
    removed = int(getattr(res, "rowcount", 0) or 0)
    if removed > 0:
        lst.updated_at = datetime.now(UTC)
    await session.flush()
    return BulkActionResponse(updated=removed)
