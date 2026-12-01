"""Every tunable value in one place, so behaviour changes don't require code changes."""

# --- TMDB API ---
BASE_URL = "https://api.themoviedb.org/3"
LANGUAGE = "en-US"  # English titles, so English article rules apply when sorting
REQUEST_TIMEOUT_SECONDS = 15
MAX_RETRIES = 3  # for rate limits (429), server errors (5xx) and network failures
TMDB_PAGE_SIZE = 20  # results per discover page (fixed by TMDB)
TMDB_MAX_PAGE = 500  # discover refuses pages beyond this

# --- Concurrency ---
MAX_WORKERS = 8  # parallel requests; well under TMDB's ~50 requests/second limit

# --- Candidate pool (step 1) ---
POOL_SIZE = 200  # rank the year's N most-voted movies
MIN_VOTES = 50  # drop movies with too few votes to judge
# Sparse years (mostly pre-1920) can't fill TOP_N at MIN_VOTES, so the pool is topped
# up with the next most-voted movies that have at least this many votes. 1, not 0:
# future years list hundreds of announced films with zero votes and no rating at all.
FALLBACK_MIN_VOTES = 1
POOL_SORT = "vote_count.desc"  # most-voted first; unlike popularity, not biased toward current hype

# --- Ranking: what "best" means (step 2) ---
# Bayesian average: every movie starts with m imaginary votes at the pool's mean
# rating C; its real votes pull it away from there. m is this percentile of the
# pool's vote counts (50 = median), so the bar adapts to each year's voting levels
# (2023 median ~1,329 votes, 1950 ~93). Raise it for a stricter ranking.
BAYES_PRIOR_PERCENTILE = 50

# --- Sorting by title (step 2b) ---
# Leading articles ignored by the "by_title_ignoring_articles" order, by language.
# To add an article: add it to a list. To add a language: add a key, then list it in
# ACTIVE_ARTICLE_LANGUAGES. No code changes needed. Example for later:
#   "fr": ["le", "la", "les", "l'"],
ARTICLES = {
    "en": ["the", "a", "an"],
}
ACTIVE_ARTICLE_LANGUAGES = ["en"]  # titles come from TMDB in English (LANGUAGE = en-US)

# --- Output ---
TOP_N = 10

# --- Input validation ---
MIN_YEAR = 1874  # earliest year with any film on TMDB that has 50+ votes
