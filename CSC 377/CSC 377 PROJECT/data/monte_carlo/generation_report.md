# Monte Carlo generation report

Written automatically by `build_dataset.py`; re-running the build rewrites it.

- Vehicles: **1,000,000** (random seed 377)
- Simulated time span: 2019-10-07 00:00:01.064 to 2019-10-21 06:40:36.954 (14.3 days)
- Emergency vehicles: 1,951 (0.20%)
- Real days sampled from: 3rd Avenue 106 weekdays + 76 weekend days; cross streets 214 weekdays + 152 weekend days

## Vehicles per entry point

| intersection_id | approach | direction | vehicles |
|---:|---:|---:|---:|
| 0 | cross | EB | 129,134 |
| 0 | main | NB | 376,320 |
| 1 | cross | WB | 128,880 |
| 2 | cross | EB | 137,543 |
| 3 | cross | WB | 117,803 |
| 4 | cross | EB | 110,320 |

## Traffic regimes

| regime | vehicles | share | mean_speed_mph |
|---:|---:|---:|---:|
| off_peak | 245,810 | 24.6% | 26.0 |
| am_peak | 129,749 | 13.0% | 22.0 |
| midday | 176,521 | 17.7% | 23.0 |
| pm_peak | 153,422 | 15.3% | 21.0 |
| evening | 111,324 | 11.1% | 24.0 |
| weekend | 183,174 | 18.3% | 23.0 |

## Real vs Monte Carlo demand

Average weekday vehicles per hour at one entry point, over 10 full simulated weekdays.
Correlation with the real hourly pattern: avenue **0.987**, cross streets **0.997**. Daily totals: avenue 25,425 real vs 26,951 simulated; cross street 8,962 real vs 8,892 simulated.

| hour | real_main | sim_main | real_cross | sim_cross |
|---:|---:|---:|---:|---:|
| 00:00 | 811 | 870 | 274 | 257 |
| 01:00 | 581 | 632 | 186 | 176 |
| 02:00 | 411 | 447 | 131 | 127 |
| 03:00 | 349 | 368 | 111 | 103 |
| 04:00 | 391 | 403 | 124 | 114 |
| 05:00 | 554 | 573 | 191 | 173 |
| 06:00 | 939 | 965 | 325 | 306 |
| 07:00 | 1,263 | 1,262 | 418 | 403 |
| 08:00 | 1,290 | 1,310 | 458 | 454 |
| 09:00 | 1,212 | 1,168 | 465 | 457 |
| 10:00 | 1,182 | 1,206 | 453 | 443 |
| 11:00 | 1,172 | 1,149 | 455 | 451 |
| 12:00 | 1,179 | 1,260 | 462 | 450 |
| 13:00 | 1,226 | 1,333 | 455 | 456 |
| 14:00 | 1,287 | 1,387 | 464 | 464 |
| 15:00 | 1,325 | 1,439 | 477 | 476 |
| 16:00 | 1,321 | 1,407 | 463 | 472 |
| 17:00 | 1,362 | 1,417 | 456 | 479 |
| 18:00 | 1,387 | 1,493 | 473 | 491 |
| 19:00 | 1,361 | 1,388 | 465 | 479 |
| 20:00 | 1,321 | 1,452 | 450 | 455 |
| 21:00 | 1,253 | 1,420 | 430 | 441 |
| 22:00 | 1,178 | 1,349 | 407 | 408 |
| 23:00 | 1,070 | 1,252 | 368 | 362 |
