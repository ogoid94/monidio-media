/** What is new in each version, newest first (R129). Every version with a new feature gets an entry,
 * in words that say what the user can see or do. Versions with only fixes are left out. */
export interface Change {
  version: string;
  /** Day of the release, as YYYY-MM-DD. */
  date: string;
  title: string;
  points: string[];
}

export const CHANGES: Change[] = [
  {
    version: '1.14.0',
    date: '2027-01-01',
    title: 'For You knows more about you',
    points: [
      'Everything you liked, scored low or dropped counts, not only your top titles',
      'Scores of seasons and shows you are still watching count too',
      'What you watched recently weighs more',
      'New suggestions every day'
    ]
  },
  {
    version: '1.13.0',
    date: '2027-01-01',
    title: 'Weekly refresh',
    points: [
      'Admins can have AniList, AniBridge, MyAnimeList and IMDb refreshed every Sunday at 03:00, in Settings'
    ]
  },
  {
    version: '1.12.0',
    date: '2027-01-01',
    title: 'A new menu on computers',
    points: [
      'A narrow bar with the sections, and their pages as tabs on top',
      'Your own pages are in the menu of your initial',
      'More on phones shows what waits for you',
      'One line per setting, saved at once',
      'Administration starts with what needs you'
    ]
  },
  {
    version: '1.11.0',
    date: '2027-01-01',
    title: 'Library by status',
    points: ['Tiles with the number of titles', 'Filters and Random Pick in one place']
  },
  {
    version: '1.10.0',
    date: '2027-01-01',
    title: 'Larger text on computers',
    points: ['Text is easier to read', 'Bigger covers on Home']
  },
  {
    version: '1.9.0',
    date: '2027-01-01',
    title: 'Covers first',
    points: ['New Continue Watching, Lists, History and Calendar pages']
  },
  {
    version: '1.8.0',
    date: '2027-01-01',
    title: 'Scores with one tap',
    points: [
      'Give a score with ten numbers',
      'One row per season',
      'Board games have the same filters as movies'
    ]
  },
  {
    version: '1.7.0',
    date: '2027-01-01',
    title: 'Account menu',
    points: [
      'Your initial at the top opens Settings, appearance and sign out',
      'Cleaner covers, filters and season pages on computers'
    ]
  },
  {
    version: '1.6.0',
    date: '2027-01-01',
    title: 'Episodes as a checklist',
    points: [
      'Tick off episodes in a list',
      'This week at a glance on Home',
      'Filters float above the bottom bar on phones'
    ]
  },
  {
    version: '1.5.0',
    date: '2027-01-01',
    title: 'Simpler title pages',
    points: [
      'The corner of a cover shows your status',
      'All scores in one small grid',
      'Softer corners everywhere'
    ]
  },
  {
    version: '1.4.0',
    date: '2027-01-01',
    title: 'More room',
    points: ['Pages use the full width', 'Rows slide freely to the side']
  },
  {
    version: '1.3.0',
    date: '2027-01-01',
    title: 'Menu on the left',
    points: ['Main menu at the side on computers', 'Large pictures that change on Home']
  },
  {
    version: '1.2.0',
    date: '2027-01-01',
    title: 'Made for phones',
    points: ['Menus slide up from the bottom', 'Lists load more as you scroll']
  },
  {
    version: '1.1.0',
    date: '2026-12-31',
    title: 'Reel theme',
    points: ['New colours, light and dark', 'A featured title on Home']
  }
];
