"""Statistics database models and table references (DATA_MODEL §7, PRD §9).

Statistics reads from existing tables and views:
- watch_events (tracking.models.WatchEvent)
- library_entries (tracking.models.LibraryEntry)
- ratings (tracking.models.Rating)
- media (catalog.models.Media)
- movies (screen.models.Movie)
- shows (screen.models.Show)
- episodes (screen.models.Episode)
- anime_entries (anime.models.AnimeEntry)
- mal_stats (anime.models.MalStat)
- imdb_ratings (screen.models.ImdbRating)
- imdb_episodes (screen.models.ImdbEpisode)
- user_settings (users.models.UserSettings)
"""

# The stats domain does not declare its own tables; it aggregates user watch events,
# library statuses, and ratings across movies, TV shows/episodes, and anime entries.
