# Hurdle sample audit (28 Oct 2026)

Single source of truth for which races every result uses: `hurdle_data/_core_sample.json`
(race IDs, split index/date, exclusion counts). All future results should load this file.

## Stage-by-stage counts
| Stage | Races | Change | Reason |
|---|---|---|---|
| Crawled UK/IRE hurdle races | 3,125 | | 361 days, unique race IDs, no duplicates |
| Foreign races removed | 3,110 | -15 | La Teste (14, France) and Saratoga (1, USA) leaked past the course filter; `la-teste` added to FOREIGN_HINTS |
| Country filled from course name | 3,110 | 206 filled (142 ENG, 64 IRE) | Country was blank; filled from the same course in other races (`country_source = course_name`) |
| Abandoned meetings (never run) | 2,907 | -203 | **Corrected 28 Oct:** these are cards for meetings that were abandoned (mostly frost/waterlogging, Nov-Feb). Zero of the 203 appear in any other horse's form history, and re-crawling recovered 0 runners. Not recoverable; excluded permanently. |
| Fewer than 4 runners with an SP | **2,858** | -49 | Scorecard needs 4+ priced runners |
| Earlier 60% (to 12 Apr 2026) | 1,714 | | Mostly winter |
| Recent 40% (13 Apr 2026 on) | 1,144 | | Mostly summer |

## Core sample by type (2,858 races)
| Type | Races | UK | Ireland |
|---|---|---|---|
| Handicap | 1,627 | | |
| Novice / maiden / other | 1,106 | | |
| Graded + Listed (non-handicap) | 125 | | |
| Total | 2,858 | 1,988 | 870 |

Graded/Listed (non-handicap): G1 36, G2 42, G3 16, Listed 31 = 125.
A further 19 races are **graded or Listed handicaps** - counted as handicaps, not graded. This explains the earlier 140 vs 161 mismatch (the summary added grades across both buckets).

## Why earlier counts differed
- Formula tests (1,644-1,648 handicaps) used "ALL" groups that included races with a blank country; the scorecard (1,626) excluded them and needed 4 priced runners.
- From now on every result is computed on the 2,858-race core sample above (or a stated subset of it).

## Data checks
- Duplicate race IDs: 0.
- Non-runners: excluded at parse time (NR not stored).
- Pre-race availability: form sliced to dates before the race; Race IQ only from earlier runs; OR excluded (scraped value is current, not race-day).
- Still open: 203 empty races (re-crawl), 2026-06-24 not crawled, 8 days with no enrichment, race-day OR unavailable historically.
