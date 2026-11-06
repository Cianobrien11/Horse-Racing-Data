# Handicap hurdle data plan (6 Nov 2026)

Status key: DONE = collected for both seasons | CRAWL = being added by rp_results_crawl.py |
CALC = worked out from collected data (pre-race only) | HAND = one-off table built by hand |
FWD = only from now on (daily freeze) | PAID = optional paid source | NO = not available

## 1. Form
| Data point | Source | Status |
|---|---|---|
| Last 4-6 runs, position, date, beaten distance, class, race type, field size | Racing TV results/form | DONE |
| Days since last run, career hurdle runs/wins/places, trend | Racing TV | CALC |
| RPR at every run; avg RPR last 3/5; best RPR 12 months; RPR progression | Racing Post | CRAWL -> CALC |
| OR at every run; Performance vs OR = RPR - OR | Racing Post | CRAWL -> CALC |
| Top speed (Race IQ) / Topspeed (RP) | RTV / RP | DONE / CRAWL |
| % of runs within 5 lengths, average beaten distance | RTV | CALC |

## 2. Handicap mark and weight
| Today's OR, OR last 5 runs, highest/lowest winning OR, highest placed OR, OR movement, lbs above last winning mark, lbs below career peak | RP | CRAWL -> CALC |
| Weight carried, weight change | RTV / RP | DONE |
| Jockey claim, effective weight | RP | CRAWL -> CALC |

## 3. Course, distance, going
| Course / distance / going / C&D records, exact distance, performance by going | RTV + RP | DONE -> CALC |
| Average RPR on today's going, Course Performance Differential | RP | CRAWL -> CALC |
| Number of hurdles | RP | CRAWL |
| Course type, direction, run-in, uphill finish | Course guides | HAND (63 courses) |
| How the ground actually rode (winning time vs standard) | RP | CRAWL |

## 4. Jumping
| Jump Index, jumping gain/loss per race | RTV Race IQ | DONE |
| Falls, unseats, pull-ups | RTV form | DONE |
| Jumping errors per race (mistake, not fluent, blundered) | RP in-running comments | CRAWL (if on page) -> CALC |
| Error-by-hurdle, hurdles missed, slow jumps | TPD only | PAID / NO |

## 5. Pace and race shape
| Running style, early position, front-runner count, pace pressure, lead competition, pace collapse, position change, fast/even/slow record | RTV sectionals (2 seasons) | DONE -> CALC |
| Racing TV predicted position | RTV Pace and Draw tab | FWD |

## 6. Speed and sectionals
| Speed figures, averages, best, by going/distance, entry speed, finishing speed %, late sectional, mid-race speed, speed vs par | RTV + RP Topspeed | DONE / CRAWL -> CALC |
| Exit speed, recovery after each hurdle | TPD only | PAID / NO |

## 7. Trainer and jockey
| Trainer, jockey per run | RP | CRAWL |
| 14/30-day form, hurdle and handicap-hurdle strike rate, course/distance records, combos, jockey experience | from RP results, dates before the race | CALC |

## 8. Class and opposition
| Class, class movement, prize money | RTV | DONE |
| Average OR of opponents, winner's rating | RP | CRAWL -> CALC |
| Horses re-opposed, beaten horses' next runs (race strength) | 2 seasons joined | CALC |

## 9. Improvement indicators
| Age, hurdle starts, runs in 90 days, run of season, chase/Flat background | RTV form | CALC |
| Trainer change | RP trainers by run | CALC |
| Headgear / first-time headgear | RP page text | CRAWL (to confirm) |
| Sex, sire, dam | RTV profiles | DONE (profiles) |
| Wind operations | not published historically | NO |

## 10. Market (kept separate from the ability score)
| SP, favourite, market rank, market %, total SP % | RTV / RP | DONE / CRAWL |
| Morning price | daily freeze | FWD |
| Betfair BSP | Betfair historical data | PAID (free basic files with account) |
| Opening odds, price movement (historical) | not on free sites | NO |

## Cannot get
At The Races (CAPTCHA) - wind operations - historical opening prices/moves - hurdle-by-hurdle speed/errors (TPD paid) - reliable vet history.

## Scope added 6 Nov
Racing Post crawl now saves HURDLES and CHASES, the full table cells and page text (comments, headgear,
owners, breeders) so new fields can be parsed later without re-crawling.
