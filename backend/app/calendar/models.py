"""Calendar database models and view references (DATA_MODEL §7, PRD §8).

Calendar reads from existing tables and views:
- library_entries (tracking.models.LibraryEntry)
- movies (screen.models.Movie)
- shows (screen.models.Show)
- episodes (screen.models.Episode)
- anime_view (anime SQL view)
- user_settings (users.models.UserSettings)
"""

# Calendar domain does not declare its own tables; it aggregates followed titles
# across movies, shows/episodes, and the anime_view SQL view.
