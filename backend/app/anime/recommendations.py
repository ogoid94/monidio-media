"""Lightweight hybrid seed + taste profile recommendation engine for Anime."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeEntry, AnimeRecommendation, AnimeRelation, AnimeTag
from app.anime.schemas import AnimeRecommendationItem, AnimeRecommendationsResponse
from app.anime.service import (
    _anibridge_mapped_exists_clause,
    _resolve_hide_unmapped,
    _row_to_card,
    anime_view,
)
from app.core.cache import for_you_recs_cache
from app.tracking.queries import fetch_user_recommendation_profile, pick_lookup_seeds

MIN_REQUIRED_HISTORY = 3
MAX_LOOKUP_SEEDS = 15
TASTE_SUPPLEMENT_LIMIT = 80


async def get_anime_recommendations(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    show_adult: bool = False,
    hide_unmapped: bool | None = None,
    user_preferences: dict[str, Any] | None = None,
    limit: int = 24,
) -> AnimeRecommendationsResponse:
    """Compute hybrid seed + taste profile anime recommendations on the fly."""
    eff_hide_unmapped = _resolve_hide_unmapped(hide_unmapped, user_preferences)
    profile = await fetch_user_recommendation_profile(session, user_id, "anime")

    if profile.eligible_count < MIN_REQUIRED_HISTORY or not profile.positive_seeds:
        return AnimeRecommendationsResponse(
            items=[],
            insufficient_history=True,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )

    cache_key = (
        f"anime:{user_id}:{profile.fingerprint}:{show_adult}:{eff_hide_unmapped}:{limit}"
    )
    cached = for_you_recs_cache.get(cache_key)
    if isinstance(cached, AnimeRecommendationsResponse):
        return cached

    pos_seeds = profile.positive_seeds
    neg_ids = sorted(profile.negative_external_ids)
    seed_weight_by_id: dict[int, float] = {s.external_id: s.weight for s in pos_seeds}
    seed_title_by_id: dict[int, str] = {s.external_id: s.title for s in pos_seeds}
    lookup_ids = [
        s.external_id for s in pick_lookup_seeds(pos_seeds, MAX_LOOKUP_SEEDS, profile.day)
    ]
    profile_ids = list(dict.fromkeys([*seed_weight_by_id, *neg_ids]))

    # 1. Load metadata + tags for seeds and negative entries to build taste profile
    entry_rows = (
        await session.execute(
            select(
                AnimeEntry.anilist_id,
                AnimeEntry.title_english,
                AnimeEntry.title_romaji,
                AnimeEntry.genres,
                AnimeEntry.studios,
            ).where(AnimeEntry.anilist_id.in_(profile_ids))
        )
    ).all()

    genre_weights: dict[str, float] = defaultdict(float)
    studio_weights: dict[str, float] = defaultdict(float)
    tag_weights: dict[str, float] = defaultdict(float)
    neg_id_set = set(neg_ids)

    for aid, t_en, t_ro, genres, studios in entry_rows:
        aid_int = int(aid)
        if aid_int in seed_title_by_id:
            display = t_en or t_ro or seed_title_by_id[aid_int]
            if display:
                seed_title_by_id[aid_int] = str(display)

        delta = seed_weight_by_id.get(aid_int, 0.0)
        if aid_int in neg_id_set and delta == 0.0:
            delta = -0.5

        if delta != 0.0:
            for g in genres or []:
                genre_weights[str(g)] += delta
            for st in studios or []:
                studio_weights[str(st)] += delta

    seed_tag_rows = (
        await session.execute(
            select(AnimeTag.anilist_id, AnimeTag.tag, AnimeTag.rank).where(
                AnimeTag.anilist_id.in_(profile_ids),
                AnimeTag.is_spoiler.is_(False),
                AnimeTag.rank >= 60,
            )
        )
    ).all()
    for aid, tag, rank in seed_tag_rows:
        aid_int = int(aid)
        delta = seed_weight_by_id.get(aid_int, 0.0)
        if aid_int in neg_id_set and delta == 0.0:
            delta = -0.5
        if delta != 0.0:
            rank_factor = min(1.0, max(0.5, float(rank or 60) / 100.0))
            tag_weights[str(tag)] += delta * rank_factor

    # 2. Graph candidates from anime_recommendations
    rec_stmt = select(
        AnimeRecommendation.anilist_id,
        AnimeRecommendation.rec_anilist_id,
        AnimeRecommendation.rating,
    ).where(
        AnimeRecommendation.anilist_id.in_(lookup_ids),
        AnimeRecommendation.rating > 0,
    )
    if profile.all_library_external_ids:
        rec_stmt = rec_stmt.where(
            AnimeRecommendation.rec_anilist_id.notin_(list(profile.all_library_external_ids))
        )
    rec_rows = (await session.execute(rec_stmt)).all()

    graph_scores: dict[int, float] = defaultdict(float)
    seed_contribs: dict[int, dict[int, float]] = defaultdict(dict)
    for src_id, rec_id, rec_rating in rec_rows:
        src_int = int(src_id)
        rec_int = int(rec_id)
        if rec_int in profile.all_library_external_ids:
            continue
        contrib = seed_weight_by_id.get(src_int, 1.0) * math.log1p(int(rec_rating))
        graph_scores[rec_int] += contrib
        seed_contribs[rec_int][src_int] = seed_contribs[rec_int].get(src_int, 0.0) + contrib

    # 3. Taste supplement candidates (top 3 positive genres)
    top_positive_genres = [
        g for g, w in sorted(genre_weights.items(), key=lambda kv: kv[1], reverse=True) if w > 0
    ][:3]

    def _base_candidate_stmt() -> Any:
        stmt = select(anime_view).where(
            anime_view.c.status.is_distinct_from("NOT_YET_RELEASED")
        )
        if not show_adult:
            stmt = stmt.where(anime_view.c.is_adult.is_(False))
        if eff_hide_unmapped:
            stmt = stmt.where(_anibridge_mapped_exists_clause())
        if profile.all_library_external_ids:
            stmt = stmt.where(
                anime_view.c.anilist_id.notin_(list(profile.all_library_external_ids))
            )
        return stmt

    rows_by_id: dict[int, Any] = {}
    graph_candidate_ids = list(graph_scores.keys())
    if graph_candidate_ids:
        graph_rows = (
            await session.execute(
                _base_candidate_stmt().where(anime_view.c.anilist_id.in_(graph_candidate_ids))
            )
        ).all()
        for r in graph_rows:
            rows_by_id[int(r._mapping["anilist_id"])] = r

    if top_positive_genres:
        supp_stmt = (
            _base_candidate_stmt()
            .where(anime_view.c.genres.overlap(top_positive_genres))
            .order_by(
                anime_view.c.anilist_average_score.desc().nullslast(),
                anime_view.c.anilist_popularity.desc().nullslast(),
                anime_view.c.anilist_id.asc(),
            )
            .limit(TASTE_SUPPLEMENT_LIMIT)
        )
        supp_rows = (await session.execute(supp_stmt)).all()
        for r in supp_rows:
            aid_int = int(r._mapping["anilist_id"])
            rows_by_id.setdefault(aid_int, r)

    if not rows_by_id:
        empty_resp = AnimeRecommendationsResponse(
            items=[],
            insufficient_history=False,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )
        for_you_recs_cache.set(cache_key, empty_resp)
        return empty_resp

    # 4. Prequel rule: drop candidates with an unseen prequel
    cand_ids = list(rows_by_id.keys())
    prequel_rows = (
        await session.execute(
            select(AnimeRelation.anilist_id, AnimeRelation.related_anilist_id).where(
                AnimeRelation.anilist_id.in_(cand_ids),
                AnimeRelation.relation_type == "PREQUEL",
            )
        )
    ).all()
    blocked_by_prequel: set[int] = set()
    for cid, pre_id in prequel_rows:
        if int(pre_id) not in profile.all_library_external_ids:
            blocked_by_prequel.add(int(cid))

    surviving_ids = [cid for cid in cand_ids if cid not in blocked_by_prequel]
    if not surviving_ids:
        empty_resp = AnimeRecommendationsResponse(
            items=[],
            insufficient_history=False,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )
        for_you_recs_cache.set(cache_key, empty_resp)
        return empty_resp

    # 5. Load non-spoiler tags for surviving candidates
    cand_tags: dict[int, list[tuple[str, int]]] = defaultdict(list)
    cand_tag_rows = (
        await session.execute(
            select(AnimeTag.anilist_id, AnimeTag.tag, AnimeTag.rank).where(
                AnimeTag.anilist_id.in_(surviving_ids),
                AnimeTag.is_spoiler.is_(False),
                AnimeTag.rank >= 60,
            )
        )
    ).all()
    for cid, tag, rank in cand_tag_rows:
        cand_tags[int(cid)].append((str(tag), int(rank or 60)))

    # 6. Compute raw graph, taste, and quality scores
    raw_graph: dict[int, float] = {}
    raw_taste: dict[int, float] = {}
    matching_labels: dict[int, list[tuple[str, float]]] = {}

    for cid in surviving_ids:
        m = rows_by_id[cid]._mapping
        raw_graph[cid] = graph_scores.get(cid, 0.0)

        t_score = 0.0
        matches: list[tuple[str, float]] = []
        for g in m["genres"] or []:
            g_str = str(g)
            gw = genre_weights.get(g_str, 0.0)
            if gw > 0:
                t_score += gw
                matches.append((g_str, gw))
            elif gw < 0:
                t_score += 0.5 * gw

        for st in m["studios"] or []:
            st_str = str(st)
            sw = studio_weights.get(st_str, 0.0)
            if sw > 0:
                t_score += 0.75 * sw
                matches.append((st_str, 0.75 * sw))

        for tag_str, rank in cand_tags.get(cid, []):
            tw = tag_weights.get(tag_str, 0.0)
            if tw > 0:
                t_score += 0.4 * tw * (rank / 100.0)
            elif tw < 0:
                t_score += 0.2 * tw

        raw_taste[cid] = max(0.0, t_score)
        matches.sort(key=lambda pair: pair[1], reverse=True)
        matching_labels[cid] = matches

    max_graph = max(raw_graph.values(), default=0.0)
    max_taste = max(raw_taste.values(), default=0.0)

    scored: list[tuple[float, int, int, AnimeRecommendationItem]] = []
    for cid in surviving_ids:
        row = rows_by_id[cid]
        m = row._mapping
        norm_graph = (raw_graph[cid] / max_graph) if max_graph > 0 else 0.0
        norm_taste = (raw_taste[cid] / max_taste) if max_taste > 0 else 0.0

        mal_sc = float(m["mal_score"]) if m["mal_score"] is not None else None
        ani_sc = (
            float(m["anilist_average_score"]) / 10.0
            if m["anilist_average_score"] is not None
            else None
        )
        quality = (mal_sc if mal_sc is not None else (ani_sc if ani_sc is not None else 6.5)) / 10.0
        quality = min(1.0, max(0.0, quality))

        final_score = 0.55 * norm_graph + 0.30 * norm_taste + 0.15 * quality

        contribs = seed_contribs.get(cid)
        if contribs:
            top_seeds = sorted(contribs.items(), key=lambda kv: kv[1], reverse=True)[:2]
            seed_names = [
                seed_title_by_id.get(sid) or f"Anime #{sid}" for sid, _ in top_seeds
            ]
            if len(seed_names) == 1:
                reason = f"Because you liked {seed_names[0]}"
            else:
                reason = f"Because you liked {seed_names[0]} & {seed_names[1]}"
        else:
            top_matches = [lbl for lbl, _ in matching_labels.get(cid, [])[:2]]
            if top_matches:
                reason = f"Matches your taste: {', '.join(top_matches)}"
            else:
                reason = "Matches your taste"

        card = _row_to_card(row)
        rec_item = AnimeRecommendationItem(**card.model_dump(), reason=reason)
        pop = int(m["anilist_popularity"] or 0)
        scored.append((final_score, pop, cid, rec_item))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    top_items = [entry[3] for entry in scored[:limit]]

    response = AnimeRecommendationsResponse(
        items=top_items,
        insufficient_history=False,
        min_required=MIN_REQUIRED_HISTORY,
        current_count=profile.eligible_count,
    )
    for_you_recs_cache.set(cache_key, response)
    return response
