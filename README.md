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

## Edge cases

| Situation | Behaviour | Issue code |
|---|---|---|
| Fewer than 10 movies have 50+ votes (mostly pre-1920) | Top up with the next most-voted movies that have 1+ vote; those rows are marked `below_vote_floor` | `FALLBACK_USED` |
| Fewer than 10 rated movies exist at all (e.g. 1888) | Use what exists | `FEWER_THAN_TOP_N` |
| No rated movies (e.g. 2027) | No CSVs; the run report explains | `NO_RATED_MOVIES` |
| Invalid year, bad token, API failure | No CSVs; report written; exit code 1 | `INVALID_YEAR`, `AUTH_FAILED`, `API_ERROR` |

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

## Assumptions and trade-offs

_TODO_

## What I'd improve with more time

_TODO_

## How I used AI

_TODO_
