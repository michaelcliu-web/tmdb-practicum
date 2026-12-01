"""Every tunable value in one place, so behaviour changes don't require code changes."""

# --- TMDB API ---
BASE_URL = "https://api.themoviedb.org/3"
LANGUAGE = "en-US"  # English titles, so English article rules apply when sorting
REQUEST_TIMEOUT_SECONDS = 15
MAX_RETRIES = 3  # for rate limits (429), server errors (5xx) and network failures
TMDB_PAGE_SIZE = 20  # results per discover page (fixed by TMDB)
TMDB_MAX_PAGE = 500  # discover refuses pages beyond this

# --- Concurrency ---
MAX_WORKERS = 8  # parallel requests
MAX_REQUESTS_PER_SECOND = 40  # client-side throttle, under TMDB's ~50/second limit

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

# --- Similar movies (step 3) ---
# Our own definition, not TMDB's similar/recommendations endpoints. Final score is a
# weighted sum of feature scores (each 0-1). Weights are normalized, so they don't
# need to add up to 1. Add a feature in similarity.FEATURES, then give it a weight.
SIMILARITY_WEIGHTS = {
    "keywords": 0.45,  # share of the source's keywords the candidate has, rare ones weighted more
    "genres": 0.25,  # Jaccard overlap of genres
    "cast": 0.15,  # Jaccard overlap of top-billed actors
    "director": 0.10,  # same director(s)
    "year": 0.05,  # release years close together
}
SIMILAR_PER_MOVIE = 3
CANDIDATE_MIN_VOTES = 100  # similar movies must be reasonably known (and have fuller data)
SEARCH_KEYWORDS = 6  # search with each source's N rarest *shared* keywords
# A keyword must appear on at least this many movies (with CANDIDATE_MIN_VOTES+) to be
# searched or scored. Tags found only on the source itself ("undercover mission" on
# Sound of Freedom) can never be shared, so searching them finds nothing. 2 = the
# source plus at least one other; a tag on exactly two movies is the strongest link.
MIN_KEYWORD_MOVIES = 2
SHORTLIST_SIZE = 12  # candidates per source that get a full (details) comparison
KEYWORD_HIT_BONUS = 1.0  # pre-score: sharing a rare keyword beats any genre-only match
TOP_CAST = 5  # billed actors compared
YEAR_WINDOW = 20  # years apart at which year closeness reaches 0
# Tags too generic, or not about the film itself, to signal similarity
IGNORED_KEYWORDS = [
    "based on novel or book",
    "duringcreditsstinger",
    "aftercreditsstinger",
    "woman director",
]

# --- Output ---
TOP_N = 10

# --- Input validation ---
MIN_YEAR = 1874  # earliest year with any film on TMDB that has 50+ votes
