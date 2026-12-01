# TMDB Practicum

Given a year, finds that year's best movies on [TMDB](https://www.themoviedb.org/) and,
for each, similar movies, and saves the results to CSV.

> Work in progress. Sections marked _TODO_ are filled in as the project is built.

## How to run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then paste your TMDB "API Read Access Token" into .env
python -m tmdb_practicum 2023
pytest                      # run the tests (no network or token needed)
```

Output goes to `output/`. Every run writes `run_report_<year>.json`, which records the
status, any edge cases, the ranking parameters, API call count and timing.

## What "best" means

1. **Candidates:** the year's 200 most-voted movies with at least 50 votes
   (`primary_release_year`, sorted by `vote_count.desc`). A fixed high threshold breaks
   for older years: 1950 has only 20 movies with 200+ votes.
2. **Ranking:** a **Bayesian average**, the same idea as IMDb's Top 250:

   ```
   score = (v / (v + m)) * R + (m / (v + m)) * C
   ```

   Every movie starts with `m` imaginary votes at the pool's average rating `C`; its
   real votes (`v`, averaging `R`) pull it away from there. A high rating needs enough
   votes behind it to count.
   - `C` = simple mean rating of the pool (each movie counts once).
   - `m` = the **median** vote count of the pool (`BAYES_PRIOR_PERCENTILE` in
     `config.py`), so the bar adapts to each year: ~1,329 votes for 2023, ~93 for 1950.
     A fixed `m` would either let low-vote films dominate old years or bury them.
   - Why not raw average: in 1950 it puts a 64-vote film at #1, above *Sunset Boulevard*
     (3,119 votes).

## The three sort orders

The same top 10 movies, in three orders:

| Order | Sorted by | Tie-break |
|---|---|---|
| `by_votes` | `vote_count`, highest first ("votes" read as number of votes, not rating) | title, then ID |
| `by_title` | full title including "A"/"The", case-insensitive | full title, then ID |
| `by_title_ignoring_articles` | same, after removing one leading article | full title, then ID |

Title rules (both title orders):
- **Articles** come from `ARTICLES` in `config.py` (English for now: the, a, an). Adding
  an article or a language is a data change, not a code change. Only a whole leading word
  followed by a space is removed, so *Theory of Everything* and *A.I.* are left alone.
- **Numbers are ignored when a title also has letters**, so *3 Idiots* sorts under I
  and *10 Cloverfield Lane* under C. Ties fall back to the full title, so sequels stay
  in order. This is my addition beyond the brief, for more natural alphabetical order.
- **Number-only titles** (*1917*, *300*) go last, ordered by value.
- The CSV's `title_sort_key` column shows exactly what was compared for each row.

## CSV layout: `top_movies_<year>.csv`

**Long format:** one row per movie per sort order (3 × 10 = 30 rows), grouped by order,
with `sort_order` and `position` columns.

```
sort_order,position,best_rank,title,title_sort_key,vote_count,vote_average,bayesian_score,release_date,below_vote_floor,tmdb_id
by_votes,1,2,Oppenheimer,,13023,8.0,7.8948,2023-07-19,False,872585
...
by_title_ignoring_articles,9,9,The Super Mario Bros. Movie,super mario bros. movie,11369,7.581,7.506,2023-04-05,False,502356
```

Why this layout:
- **It's a real table.** It opens directly in Excel or pandas; filter on `sort_order` to see
  one list. The alternatives break that: three tables stacked with header lines in
  between aren't valid CSV, and three blocks side by side need 3× the columns.
- **It's extensible.** A fourth sort order adds rows, not columns.
- **It's self-explanatory.** `best_rank` keeps the "best" ranking visible in every order,
  `title_sort_key` shows what each title order compared, and `below_vote_floor` marks
  low-vote movies that were only included to fill a sparse year.
- **Trade-off:** each movie's details repeat three times. At 30 rows that's negligible.

## What "similar" means: `similar_movies_<year>.csv`

TMDB's similar/recommendations endpoints are not used. For each top movie, 3 similar
movies from any year are chosen by a weighted score of what they share (each part 0–1):

| Feature | How it's compared | Weight |
|---|---|---|
| Keywords | IDF-weighted share of the source's keywords the candidate also has: a rare tag like "atomic bomb test" counts far more than "biography" | 0.45 |
| Genres | Jaccard overlap (shared ÷ combined) | 0.25 |
| Cast | Jaccard overlap of the top 5 billed actors | 0.15 |
| Director | Same director(s) | 0.10 |
| Year | 1 for the same year, falling to 0 at 20 years apart | 0.05 |

**Why this definition:** keywords capture what a film is *about*, which genres alone are
too broad for (thousands of films are "Drama"). Weighting rare keywords stops generic tags
from dominating. Cast and director capture "same creative team". Every part is explainable,
and each one has its own column in the CSV with the shared items listed (e.g.
`shared_keywords = alternate universe|superhero`), so a match can be checked by eye and
re-weighted in a spreadsheet without rerunning.

**How candidates are found** (about 560 API calls, ~14 s for 2023, parallel and cached):
1. Fetch each top movie's details (genres, keywords, cast, director) in one bundled call.
2. Look up how many movies (with 100+ votes) carry each of its keywords, which gives the IDF weights.
3. Search all years for movies with any of its **6 rarest keywords that other movies share**,
   and for movies with all of its genres. If that finds fewer than 3 candidates (no shared
   keywords and an unusual genre mix), search again for movies with *any* of its genres.
4. Fetch full details for every movie found (up to 20 per search, about 35 per top movie
   after removing duplicates; each movie fetched once even if several top movies find it).
5. Score them all and keep the top 3.

Excluded: the movie itself and the other top-10 movies (the brief asks for 30 *additional*
movies). Sequels are allowed, because they genuinely are similar. Similar movies need 100+
votes so they're recognizable and have fuller data.

**What testing on real data changed:** the first version searched with *all* of a movie's
keywords, and the most-voted results were *The Shawshank Redemption* and *Titanic*, matched
on generic tags like "husband wife relationship". Switching to the rarest keywords fixed that,
but then the rarest tags (e.g. "undercover mission" on *Sound of Freedom*) turned out to be
on no other movie at all, so searches came back empty. Now only keywords shared by at least
one other movie are searched and scored.

A shortcut was also measured and removed. To save detail calls, the first version
pre-scored candidates from list data (a flat bonus for any keyword match, plus genre
overlap) and fully compared only the best 12 per movie. On 2023 that saved 232 of 561
calls (~6 s), but 20 of the 30 picks differed from comparing everything, and it missed
obvious matches: *Guardians of the Galaxy Vol. 3* lost Vol. 1 and Vol. 2, because they
share common franchise tags rather than the rarest ones, so they were found only by genre
and every keyword match outranked them. Results were worth more than 6 seconds.
Run time is set by the client's rate limit (40 requests/second), so it grows by about
25 ms per extra call.

All weights and limits are in `config.py`. Weights are validated and normalized, so they
don't need to add up to 1. A new feature is one entry in `similarity.FEATURES` plus a
weight, and it gets its own CSV columns automatically.

## Edge cases

| Situation | Behaviour | Issue code |
|---|---|---|
| Fewer than 10 movies have 50+ votes (mostly pre-1920) | Top up with the next most-voted movies that have 1+ vote; those rows are marked `below_vote_floor` | `FALLBACK_USED` |
| Fewer than 10 rated movies exist at all (e.g. 1888) | Use what exists | `FEWER_THAN_TOP_N` |
| No rated movies (e.g. 2027) | No CSVs; the run report explains | `NO_RATED_MOVIES` |
| A top movie has no keywords that other movies share (common before 1920) | Found by genre; scored on genres, cast, director and year | `NO_KEYWORDS` |
| No shared keywords *and* no other movie has its exact genre mix | Search again for movies with any of its genres; partial overlap shows in `genres_score`; the run report lists these under `relaxed_genre_search` | (none: logged) |
| Fewer than 3 similar movies found | Write what was found | `FEWER_SIMILAR_THAN_K` |
| Invalid year, bad token, API failure | No CSVs; report written; exit code 1 | `INVALID_YEAR`, `AUTH_FAILED`, `API_ERROR` |
| A file can't be written | Report written; exit code 1 | `OUTPUT_ERROR` |

The fallback floor is 1, not 0, because future years list hundreds of announced films
with zero votes.

## Limitations

- **Scores can't be compared across years.** Each year is ranked against its own `C` and
  `m`, so a score of 7.9 in 1950 and 7.9 in 2023 don't mean the same thing. Rankings are
  only meaningful within a year.
- **The candidate pool decides eligibility.** A highly rated film with fewer votes than
  the year's 200th most-voted movie is never considered.
- **"Best" means best-liked by TMDB's general audience,** not critics.
- **Results drift over time** as TMDB ratings change daily. The run report records `C`
  and `m` so any score can be recomputed by hand.
- **Sparse years** (mostly before 1920) may include flagged low-vote movies or fewer than
  10 results.
- **Keywords are matched by ID, not meaning.** "atomic bomb" and "nuclear weapons" are
  different tags, so related films tagged differently don't count as sharing them. Genres,
  cast, director and year soften this. Unusual films whose tags few others share
  (e.g. *Poor Things*) get weaker matches.
- **Keyword rarity is approximate.** TMDB caps `total_results` at about 20,000, so the
  movie total used for IDF is a lower bound. That shifts every keyword's weight by the
  same amount on the log scale, without changing which keywords count as rarer.
- **Candidates are limited to what the searches return.** Each search returns one page:
  the 20 most-voted matches. A lesser-known film that would score higher is never seen.
  Fetching more pages would find it, at about 5 seconds per extra page per run.

## Assumptions and trade-offs

_TODO_

## What I'd improve with more time

_TODO_

## How I used AI

_TODO_
