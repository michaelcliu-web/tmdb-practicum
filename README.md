# TMDB Practicum

Given a year, finds that year's best movies on [TMDB](https://www.themoviedb.org/) and,
for each, similar movies, and saves the results to CSV.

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
  low-vote movies that were only included to fill a sparse year. This allows users to see when a movie's rating is less trustworthy. 
- **Trade-off:** each movie's details repeat three times. 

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

All weights and limits are in `config.py`. Weights are validated and normalized, so they
don't need to add up to 1. A new feature is one entry in `similarity.FEATURES` plus a
weight, and it gets its own CSV columns automatically. This allow sfuture developers to set their own similarity weights. 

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

## Assumptions

**About the request**
- **"A given year" means the primary release year** (TMDB's `primary_release_year`), not
  the year a film reached a particular country.
- **"Sorted by votes" means number of votes**, highest first, not average rating. The
  rating already drives the "best" ranking, so vote count gives a different, useful view.
- **"Best" means best-liked by TMDB's general audience,** using TMDB's own ratings, not
  critics or box office.
- **The 30 similar movies should be new:** the movie itself and the other top-10 movies
  are excluded. Similar movies can come from any year.

**About the data**
- **Most requested years have well over 10 rated movies.** That's where a ranking means
  the most. Sparse years (mostly before 1920) still work: the list is topped up with
  flagged low-vote movies, or holds fewer than 10 if fewer exist (see Edge cases).
- **Titles come back in English** (`language=en-US`), so English articles are the right
  ones to ignore. I assume no title starts with a word that's an English article but means
  something else in its own language. An untranslated title like the Italian *A ciascuno il
  suo* ("A" means "to") would wrongly be sorted under C.
- **Nearly every movie shares its genres, or a keyword, with at least 3 other well-known
  movies.** That's what makes 3 similar movies findable. If not, the search falls back to
  any of its genres, and reports when fewer than 3 were found.
- **TMDB's tags are good enough to compare.** Keywords are user-added, so coverage is
  uneven, especially for older and non-English films.

## Trade-offs

**Calling the API**
- **Ranking uses list data only.** Each discover page returns 20 movies with everything
  ranking needs (rating, vote count, title, date, genres), so ranking 200 movies takes 10
  calls instead of 210. Detail calls (keywords, cast, director) are only made for the top
  10 and their similarity candidates.
- **Calls run in parallel** (8 workers) **with a client-side rate limit** of 40 requests
  per second, under TMDB's limit. The rate limit, not TMDB's response time, sets the run
  time: about 25 ms per call, so a full 2023 run, including similar movies, takes about 14 s.
- **Detail calls are bundled** (`append_to_response=keywords,credits`, one call instead of
  three) **and cached in memory,** so a movie found by several searches is fetched once.
  Trade-off: the cache doesn't survive between runs (see improvements).
- **Failures are retried** (rate limits, server errors, timeouts) with backoff; a bad token
  fails at once with a clear message. A failure after CSV 1 is written keeps CSV 1.

**Finding the best 10**
- **Bayesian average instead of raw rating.** Each score is a weighted average of the
  movie's own rating and the year's mean rating; the more votes a movie has, the more its
  own rating counts. This stops a niche film rated 9.0 by 60 people from beating a classic
  rated 8.5 by 3,000. Costs:
  - **Scores only compare within a year,** because the mean and the vote threshold `m`
    come from that year. Ranking across decades would mean computing them over the whole
    range instead, a small change to the ranker.
  - **The amount of doubt is a judgment call.** I set `m` to the median vote count
    (`BAYES_PRIOR_PERCENTILE = 50`); stricter or looser is one config value.
- **Only the year's 200 most-voted movies are ranked,** with at least 50 votes. That keeps
  calls low and avoids films too obscure to judge, but a well-rated film with fewer votes
  than the 200th movie is never considered.
- **No fixed vote threshold.** A floor like "200 votes" works for 2023 but leaves 1950 only
  20 movies, so the floor is low and the Bayesian `m` adapts to each year.

**Sorting**
- **Numbers are ignored in titles that also have letters** (*3 Idiots* sorts under I).
  More natural for a reader, but not strictly what the brief asked; number-only titles
  go last.
- **Article lists are data in `config.py`,** so adding an article or a language needs no
  code change. Only English is active, since that's the language titles are requested in.

**Similarity scoring**
- **A weighted, explainable score instead of a black box.** Rare shared keywords (IDF
  weighted), genre and cast overlap (Jaccard), director and release year, each 0–1 with
  its own CSV column. Anyone can see why a match was picked and re-weight it.
  - I chose a weighted share of the source's keywords over cosine similarity, which would
    need keyword counts for every candidate's keywords too (about 1,500 more calls).
  - It misses meaning: "atomic bomb" and "nuclear weapon" are different tags. Embeddings
    or an LLM would catch that, at more cost and less explainability.
- **Every candidate found is fully compared.** A cheaper shortlist was measured and
  removed (see "What testing on real data changed"). The tradeoff here is that the program now takes more time 
- **Candidates come from two searches** of 20 movies each (rarest shared keywords, and
  matching genres), so lesser-known films that would score well can be missed.
- **Similar movies need 100+ votes,** so they're recognizable and have fuller data.

**Output**
- **One long-format CSV** instead of three tables (see CSV layout): real table, easy to
  filter, trade-off is repeated details.
- **`below_vote_floor` column:** a movie with few votes is a less reliable "best", so
  readers should see when one was only included to fill a sparse year.
- **Problems are reported, not hidden.** Each run writes a JSON report with a status,
  issue codes, the ranking and similarity parameters, and timing. Files are written
  atomically, so a crash never leaves a half-written CSV.

## What I'd improve with more time
- **Meaning-based keyword matching which I think is most Important** (embeddings), so related tags count as shared.
- **Command-line options for weights and languages** (e.g. `--weights keywords=0.6,genres=0.4`),
  so changing them doesn't mean editing `config.py`.
- **Match articles per movie** using TMDB's `original_language`, instead of one global
  list, fixing titles like *A ciascuno il suo*.
- **More search pages** for candidates, to find well-matched but less-voted films.
- **A persistent cache** (SQLite) so repeat runs and nearby years reuse API results.
- **Async requests** (httpx) instead of threads, if the rate limit were ever raised.
- **Continuous integration:** run the tests on every push with GitHub Actions.
- **A cross-year ranking mode** with a global mean and vote threshold, so scores compare
  between decades.

## How I used AI


I used Claude Code (Anthropic), primarily to help implement decisions I made and explain unfamiliar methods to me. I made core design decisions myself, such as how to rank the 10 best movies and how to measure similarity between movies. However, I guided Claude in coding and implementing these solutions. Afterwards, I reviewed Claude's code and told it to cut off unnecessary features it added. In one instance, it tried creating a shortlist of similar movies first through cruder estimates, before narrowing it down to the three most similar movies. However, through testing the time the code took as well as the outputs, I realized this harmed accuracy far more than it saved time so I cut out this feature Claude tried to add. Additionally, I had Claude write test cases that I thought of so I could test for edge cases. 

Also, I used Claude to explain unfamiliar concepts to me. For example, it explained the TMDB API's data model and the idea of IDF for similarity scores to me. 

Decisions I made:
- Primary release year, and a pool of the 200 most-voted movies with a 50-vote floor.
- Warn and continue on edge cases.
- Bayesian average, with limitations recorded.
- English-only articles kept extensible.
- The numbers rule in title sorting.
- No CSV when there are no results.
- Flagging low-vote movies.
- Removing the similarity shortlist after measuring that it changed 20 of 30 results.

I checked results against real data and pushed back where they looked wrong. That's how
the similarity search went through three versions (see "What testing on real data changed").
