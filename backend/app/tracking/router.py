"""FastAPI router for user tracking: library, watch events, ratings, lists, and Favourites."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.kinds import MediaKind
from app.core.db import get_db_session
from app.tracking.dependencies import get_change_session
from app.tracking.exceptions import (
    ImmutableListError,
    InvalidPositionError,
    TrackingNotFoundError,
)
from app.tracking.schemas import (
    BulkActionResponse,
    LibraryBulkActionRequest,
    LibraryEntryResponse,
    LibraryEntryUpsertRequest,
    LibraryPageResponse,
    LibraryQuickUpsertRequest,
    LibrarySortBy,
    LibraryStatus,
    LibraryStatusSummary,
    LibraryTimeLeftResponse,
    ListBulkRemoveRequest,
    ListCreateRequest,
    ListItemAddRequest,
    ListItemResponse,
    ListItemsPageResponse,
    ListReorderRequest,
    ListSummaryResponse,
    ListUpdateRequest,
    MediaTrackingStateResponse,
    Ownership,
    RatingResponse,
    RatingUpsertRequest,
    SortDir,
    WatchEventBulkCreateRequest,
    WatchEventCreateRequest,
    WatchEventPassRequest,
    WatchEventResponse,
    WatchEventsPageResponse,
    WatchEventUnwatchRequest,
    WatchEventUpdateRequest,
)
from app.tracking.service import (
    add_item_to_list,
    bulk_library_action,
    bulk_record_watch_events,
    bulk_remove_list_items,
    create_custom_list,
    delete_custom_list,
    delete_library_entry,
    delete_rating,
    delete_watch_event,
    export_user_data,
    export_user_library_csv,
    get_library_time_left,
    get_media_tracking_state,
    list_items_in_list,
    list_library_entries,
    list_user_lists,
    list_watch_events,
    pick_random_library_entry,
    quick_upsert_library_entry,
    record_full_title_watch,
    record_watch_event,
    remove_item_from_list,
    reorder_list_items,
    summarize_library,
    unwatch_media_positions,
    update_custom_list,
    update_watch_event_date,
    upsert_library_entry,
    upsert_rating,
)
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(tags=["tracking"])


@router.get("/library", response_model=LibraryPageResponse)
async def get_library(
    kind: list[MediaKind] = Query(default=[], max_length=6),
    status_filter: LibraryStatus | None = Query(default=None, alias="status"),
    is_followed: bool | None = Query(default=None),
    forgotten: bool = Query(default=False),
    unrated: bool = Query(default=False),
    ownership: Ownership | None = Query(default=None),
    q: str | None = Query(default=None),
    sort_by: LibrarySortBy = Query(default="updated_at"),
    sort_dir: SortDir = Query(default="desc"),
    limit: int = Query(default=24, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> LibraryPageResponse:
    """List current user's library entries with pagination and sorting."""
    try:
        return await list_library_entries(
            session,
            current_user.id,
            kinds=kind,
            status=status_filter,
            is_followed=is_followed,
            forgotten=forgotten,
            unrated=unrated,
            ownership=ownership,
            q=q,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.get("/library/random", response_model=LibraryEntryResponse | None)
async def get_random_library_entry(
    kind: list[MediaKind] = Query(default=[], max_length=6),
    status_filter: LibraryStatus | None = Query(default=None, alias="status"),
    is_followed: bool | None = Query(default=None),
    unrated: bool = Query(default=False),
    ownership: Ownership | None = Query(default=None),
    q: str | None = Query(default=None),
    exclude: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> LibraryEntryResponse | None:
    """Pick one title from all that match the filters, without the wishlist unless asked for."""
    return await pick_random_library_entry(
        session,
        current_user.id,
        kinds=kind,
        status=status_filter,
        is_followed=is_followed,
        unrated=unrated,
        ownership=ownership,
        q=q,
        exclude=exclude,
    )


@router.get("/library/summary", response_model=list[LibraryStatusSummary])
async def get_library_summary(
    kind: list[MediaKind] = Query(default=[], max_length=6),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[LibraryStatusSummary]:
    """Count the current user's titles per status, each with its latest covers."""
    return await summarize_library(session, current_user.id, kinds=kind)


@router.get("/library/time-left", response_model=LibraryTimeLeftResponse)
async def get_time_left(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> LibraryTimeLeftResponse:
    """Return released episodes and minutes left on Watching and Plan to watch titles."""
    return await get_library_time_left(session, current_user.id)


@router.post("/library/quick", response_model=LibraryEntryResponse)
async def quick_add_library_entry(
    payload: LibraryQuickUpsertRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> LibraryEntryResponse:
    """Quick-add or update a library entry by media_id or provider ID."""
    try:
        res = await quick_upsert_library_entry(session, current_user.id, payload)
        await session.commit()
        return res
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except InvalidPositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post("/library/bulk", response_model=BulkActionResponse)
async def apply_library_bulk_action(
    payload: LibraryBulkActionRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> BulkActionResponse:
    """Apply a batch action (set_status, delete, add_to_list) across multiple library entries."""
    try:
        res = await bulk_library_action(session, current_user.id, payload)
        await session.commit()
        return res
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.put("/library", response_model=LibraryEntryResponse)
async def put_library_entry(
    payload: LibraryEntryUpsertRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> LibraryEntryResponse:
    """Create or update a library entry for a media_id."""
    try:
        res = await upsert_library_entry(session, current_user.id, payload)
        await session.commit()
        return res
    except InvalidPositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.delete("/library/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_library_entry(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> Response:
    """Remove a media item from the current user's library."""
    try:
        await delete_library_entry(session, current_user.id, media_id)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/tracking/{media_id}", response_model=MediaTrackingStateResponse)
async def get_tracking_state(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MediaTrackingStateResponse:
    """Return full user tracking state for a single media_id."""
    try:
        return await get_media_tracking_state(session, current_user.id, media_id)
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/watch-events", response_model=WatchEventsPageResponse)
async def get_watch_events(
    media_id: uuid.UUID | None = Query(default=None),
    kind: MediaKind | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> WatchEventsPageResponse:
    """List current user's watch history with keyset pagination."""
    try:
        return await list_watch_events(
            session,
            current_user.id,
            media_id=media_id,
            kind=kind,
            q=q,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post(
    "/watch-events",
    response_model=WatchEventResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_watch_event(
    payload: WatchEventCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> WatchEventResponse:
    """Log a new watch event (creates library entry if untracked)."""
    try:
        res = await record_watch_event(session, current_user.id, payload)
        await session.commit()
        return res
    except InvalidPositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post("/watch-events/bulk", status_code=status.HTTP_201_CREATED)
async def post_watch_events_bulk(
    payload: WatchEventBulkCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> dict[str, int]:
    """Log multiple episode watch events atomically."""
    try:
        created = await bulk_record_watch_events(session, current_user.id, payload)
        await session.commit()
        return {"created": created}
    except InvalidPositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post("/watch-events/unwatch", status_code=status.HTTP_200_OK)
async def post_unwatch_events(
    payload: WatchEventUnwatchRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> dict[str, int]:
    """Remove watch events for an episode or season."""
    try:
        removed = await unwatch_media_positions(session, current_user.id, payload)
        await session.commit()
        return {"removed": removed}
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post("/watch-events/pass", status_code=status.HTTP_200_OK)
async def post_watch_event_pass(
    payload: WatchEventPassRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> dict[str, int]:
    """Complete all unwatched aired episodes for a TV show or Anime, or log a full rewatch pass."""
    try:
        created = await record_full_title_watch(session, current_user.id, payload.media_id)
        await session.commit()
        return {"created": created}
    except InvalidPositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.patch("/watch-events/{event_id}", response_model=WatchEventResponse)
async def patch_watch_event(
    event_id: uuid.UUID,
    payload: WatchEventUpdateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> WatchEventResponse:
    """Edit the watched_at timestamp on a watch event (PRD T-6)."""
    try:
        res = await update_watch_event_date(
            session, current_user.id, event_id, payload
        )
        await session.commit()
        return res
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.delete("/watch-events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_watch_event(
    event_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> Response:
    """Delete a watch event owned by the current user."""
    try:
        await delete_watch_event(session, current_user.id, event_id)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.put("/ratings", response_model=RatingResponse)
async def put_rating(
    payload: RatingUpsertRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> RatingResponse:
    """Upsert a 1..10 rating at title, season (TV), or episode level."""
    try:
        res = await upsert_rating(session, current_user.id, payload)
        await session.commit()
        return res
    except InvalidPositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.delete("/ratings/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_rating(
    media_id: uuid.UUID,
    season_number: int | None = Query(default=None, ge=0),
    episode_number: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> Response:
    """Delete a rating at the specified position."""
    try:
        await delete_rating(
            session,
            current_user.id,
            media_id,
            season_number=season_number,
            episode_number=episode_number,
        )
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/lists", response_model=list[ListSummaryResponse])
async def get_lists(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[ListSummaryResponse]:
    """Return all lists owned by the current user (Favourites first)."""
    res = await list_user_lists(session, current_user.id)
    await session.commit()
    return res


@router.post(
    "/lists",
    response_model=ListSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_list(
    payload: ListCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> ListSummaryResponse:
    """Create a custom list."""
    res = await create_custom_list(session, current_user.id, payload)
    await session.commit()
    return res


@router.patch("/lists/{list_id}", response_model=ListSummaryResponse)
async def patch_list(
    list_id: uuid.UUID,
    payload: ListUpdateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> ListSummaryResponse:
    """Rename or update description of a custom list."""
    try:
        res = await update_custom_list(session, current_user.id, list_id, payload)
        await session.commit()
        return res
    except ImmutableListError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.delete("/lists/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_list(
    list_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> Response:
    """Delete a custom list."""
    try:
        await delete_custom_list(session, current_user.id, list_id)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except ImmutableListError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/lists/{list_id}/items", response_model=ListItemsPageResponse)
async def get_list_items(
    list_id: uuid.UUID,
    limit: int = Query(default=24, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ListItemsPageResponse:
    """Return keyset-paginated items in a user list."""
    try:
        return await list_items_in_list(
            session, current_user.id, list_id, limit=limit, cursor=cursor
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post(
    "/lists/{list_id}/items",
    response_model=ListItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_list_item(
    list_id: uuid.UUID,
    payload: ListItemAddRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> ListItemResponse:
    """Add a media item to a list."""
    try:
        res = await add_item_to_list(session, current_user.id, list_id, payload)
        await session.commit()
        return res
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.put("/lists/{list_id}/order", response_model=ListItemsPageResponse)
async def put_list_order(
    list_id: uuid.UUID,
    payload: ListReorderRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> ListItemsPageResponse:
    """Reorder items in a custom list."""
    try:
        res = await reorder_list_items(session, current_user.id, list_id, payload)
        await session.commit()
        return res
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.delete(
    "/lists/{list_id}/items/{media_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_list_item(
    list_id: uuid.UUID,
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> Response:
    """Remove a media item from a list."""
    try:
        await remove_item_from_list(session, current_user.id, list_id, media_id)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post("/lists/{list_id}/items/bulk-remove", response_model=BulkActionResponse)
async def bulk_remove_from_list(
    list_id: uuid.UUID,
    payload: ListBulkRemoveRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_change_session),
) -> BulkActionResponse:
    """Remove multiple media items from a list in one request."""
    try:
        res = await bulk_remove_list_items(session, current_user.id, list_id, payload.media_ids)
        await session.commit()
        return res
    except TrackingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/me/export")
async def export_my_tracking_data(
    format: Literal["json", "csv"] = Query(default="json"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Download the current user's tracking data as JSON or library CSV."""
    date_tag = datetime.now(UTC).strftime("%Y-%m-%d")
    if format == "csv":
        csv_body = await export_user_library_csv(session, current_user.id)
        filename = f"monidio-media-library-{date_tag}.csv"
        return Response(
            content=csv_body,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    data = await export_user_data(session, current_user.id)
    return Response(
        content=json.dumps(data, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="monidio-media-export-{date_tag}.json"'
        },
    )
