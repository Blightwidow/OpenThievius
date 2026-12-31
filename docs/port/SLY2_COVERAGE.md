<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Sly 2 port: what has been seen to work

The unattended loop keeps this list (port/sly2/agent/PROMPT.md says how). States: `not tried`, `loads`, `starts`, `ends`, `broken: WHAT`.
"Moved" means that a script put the player near the place (`place`, `enter`, `restart`, `level`); "input" means buttons alone.

## Levels

The disc has 44 level rows. Eight of them are the places the episodes are played from; the others are interiors and separate levels, and a task
names the row it is played in. "Loads" is `level ROW` and 40 to 58 s without input, with a picture that looked right (2026-12-30).

| Level row | What it is | State | What was seen |
| --- | --- | --- | --- |
| 0 | prologue | ends | see the missions |
| 1 | episode selector | loads | reached from the prologue's end |
| 2 | first episode, hub | loads | to task 1762, `first_paris_level.txt` |
| 3, 4, 6 | first episode, interiors | loads | |
| 5, 7 | first episode | loads | the player stands where the original puts them (compared 2026-12-30) |
| 8 | second episode, hub | loads | the choice of character matches the original |
| 9, 11 | second episode, interiors | loads | |
| 10 | second episode, interior | loads | its crawl space leads to the hub, by input |
| 12 | third episode, hub | loads | |
| 13 | third episode, interior | loads | |
| 14 | fourth episode, hub | loads | |
| 15 | fourth episode, interior | loads | |
| 16 | no task names it | loads | its crawl space was played, by input |
| 17 | fifth episode, hub | loads | |
| 18 | no task names it | loads | black, with the level's number at -1, on the original too: a row the game does not use |
| 19 to 26 | fifth episode, interiors | loads | |
| 27 | sixth episode, hub | loads | |
| 28 | sixth episode, interior | loads | walking out leads to row 27, ends task 2842 and opens 2845 |
| 29, 30, 31 | sixth episode, interiors | loads | |
| 32 | seventh episode, hub | loads | the choice of character matches the original |
| 33, 34, 35, 37 | seventh episode, interiors | loads | in row 33 the player jumped by the pipe without taking hold; pipes work in row 2 (jump, then circle): try again |
| 36 | seventh episode, interior | loads | the entrance (Sly crawls in under a rock) and the first view match the original; its crawl space leads to the hub, `crawl_space.txt` |
| 38 | eighth episode, hub | loads | |
| 39 to 43 | eighth episode | loads | |

## Missions

| Level row | Job, task | State | How, and what was seen |
| --- | --- | --- | --- |
| 0, the prologue | job 1671, to control in the first hall | ends | input, `start_new_game.txt` |
| 0 | first hall to task 1684 | ends | the owner played on to the den in Paris by hand, 2026-12-30; no script does it by input |
| 0 | tasks 1689 to 1711, the escape | ends | moved, `prologue_end.txt`: goes on to row 1 |
| 2 | tasks 1752, 1754 and the briefing | ends | input after `level 2` |
| 2 | task 1756, the beacon | ends | moved, `first_paris_level.txt`: opens 1762 (again 2026-12-31, 75 s) |
| 2 | job 1760, tasks 1761 to 1769 | ends | moved between places, the pipe and the antennas by input, `paris_job_1760.txt` (2026-12-31): opens job 1771. Picture and camera match the original moment by moment |
| 3 | job 1771, tasks 1773 to 1778 | ends | input after `restart 1773`, `paris_job_1771_cellar.txt` (2026-12-31, 118 s): Sly beats the guards of the cellar beside Murray and walks on to 1780 |
| 3 | job 1771, tasks 1780 to 1787 | ends | moved from room to room, the last steps by stick, `paris_job_1771_theatre.txt` (2026-12-31, 110 s): opens 1788 |
| 3 | job 1771, task 1788 | starts | the small guards and one of the two guards with lamps were beaten by script, and his laser wall went out; the other guard was not reached |
| 38 | job 3420, tasks 3422 and 3423 | starts | moved: Bentley's hacking game runs, is lost and starts again (2026-12-31); it stopped the program before |
| 38, 43 | job 3471, tasks 3472, 3473, 3475 | ends | moved: opens 3476 (2026-12-31) |
| all | every job, 85 s each | starts | moved, `level_sweep.py --jobs` (2026-12-31): no stop left. The first task ends in 53 of the 76, and in the jobs 1760, 1836, 1859, 1877, 2000, 2037, 2534, 3090 and 3471 a second one; the others want something a script must do itself |
| 12 | task 2305, the turret | starts | moved: it turns both ways with the stick; the direction was not compared |
| 17 | task 2808 | ends | moved, `restart 2808`: opens 2810 |
| 17 | task 2810, the tank duel | starts | the first view matches the original; the tank drives with the stick, falls, fails and starts again (2026-12-31) |
| 8, 29, 27, 22, 33 | tasks 2065, 2121, 2920, 2925, 2765, 3081, driven things | starts | moved: they run without a stop, 40 s |
| all | the tasks below that name a row | starts | moved, `level HUB` then `restart TASK`, no other input. 2026-12-30: all 304 start and run 5 to 10 s without a stop; only 1587 stops, and only when `restart` cuts the scene that 1819 has just begun |
| all | the tasks below that name no row | not tried | |

The jobs, read from the disc (2026-12-30). A task that names a row can be started with `restart`; the others follow from the one before.

| Hub | Job | Tasks by the row they name | Tasks that name none |
| --- | --- | --- | --- |
| 2 | 1760 | 2: 1761 | 1762 1764 1766 1769 |
| 2 | 1771 | 3: 1773 1780 1784 | 1772 1776 1778 1781 1782 1783 1785 1786 1787 1788 1789 1790 1793 1794 1795 1796 |
| 2 | 1802 | 2: 1585 | 1804 1805 1806 1807 |
| 2 | 1809 | 2: 1810; 4: 1811 | 1812 1813 1814 1815 |
| 2 | 1818 | 2: 1584 1819 | 1821 1822 |
| 2 | 1836 | 6: 1587 1839 1840 1841 1842 1843 1844 | 1837 1845 1846 1848 |
| 2 | 1851 | 2: 1852 | 1857 1858 |
| 2 | 1859 | 4: 1586 | 1860 1861 1862 1863 1864 1865 1866 1868 1870 1872 1875 |
| 2 | 1877 | 7: 1878 | 1879 1880 1881 1882 1884 1885 |
| 2 | 1889 | 2: 1890 1900 1906 1909 | 1893 1895 1896 1898 1902 1904 1911 |
| 2 | 1915 | 5: 1918 1920 | 1929 1931 |
| 8 | 1981 | 8: 1984; 11: 1985 | 1986 1987 1988 1989 1990 1991 1992 1993 1994 1995 1996 |
| 8 | 2000 | 8: 2002 2004 2005 2006 2007 2008 | 2003 2009 2010 |
| 8 | 2012 | 8: 2013 2016 | 2014 2018 |
| 8 | 2020 | 10: 1588 1589 1590 1591 | 2022 2024 2032 |
| 8 | 2034 |  | 2035 |
| 8 | 2037 | 9: 2038 2041 2043 2045 2047 2049 | 2039 2040 2053 |
| 8 | 2055 | 11: 2059 | 2057 2058 2060 |
| 8 | 2063 | 8: 2065 | 2067 2068 |
| 8 | 2070 | 8: 2072 2075 | 2073 2076 2077 2078 2079 2080 2081 2083 |
| 8 | 2089 | 8: 1592 2104 | 2091 2092 2093 2094 2095 2096 2097 2098 2099 2100 2102 2105 2106 2107 2108 2109 2110 2111 2112 2114 |
| 8 | 2116 | 11: 1593 | 2117 2118 |
| 8 | 2119 | 8: 2121 | 2127 |
| 12 | 2170 | 12: 2171; 13: 2174 | 2172 2175 2176 2178 2179 2180 2181 2182 2183 |
| 12 | 2187 | 12: 2188 | 2189 2190 |
| 12 | 2192 | 12: 2195 2197 2199 2201 2203 2205 2207 | 2209 2210 2211 |
| 12 | 2213 | 12: 2214; 13: 2224 2225 2226 | 2219 2220 2228 2230 |
| 12 | 2232 | 12: 2239 2245 2251 2257 | 2240 2243 2246 2249 2252 2255 2258 |
| 12 | 2264 | 13: 2265 | 2266 2267 2268 2269 2270 2271 2272 2273 |
| 12 | 2280 | 12: 2283 | 2284 |
| 12 | 2286 | 12: 2287 2288 2289 2291 | 2290 2292 2293 |
| 12 | 2296 | 12: 2298 2305 2312 2319 | 2297 2302 2303 2308 2317 2321 |
| 12 | 2324 | 12: 2327 2332 2342 | 2331 2339 |
| 14 | 2390 | 14: 2399 | 2400 2401 2402 2403 2404 2405 |
| 14 | 2406 | 14: 2412 2415 2417 2419 2421 2423 | 2414 2416 2418 2420 2422 2424 2425 |
| 14 | 2427 | 14: 2430 2440 | 2431 2432 2433 2434 2435 2436 2437 2438 2441 |
| 14 | 2444 | 14: 2445; 15: 2446 2451 | 2449 |
| 14 | 2453 | 14: 2455 2458 2461 2464 2467 2470 | 2456 2459 2462 2465 2468 2471 |
| 14 | 2474 | 14: 2475 2480 2483 | 2476 2478 |
| 14 | 2485 | 14: 2487 2492 2497 2502 2507 | 2488 2489 2493 2494 2498 2499 2503 2504 2508 |
| 14 | 2510 | 14: 2517 2526 2528 | 2524 2525 2527 2529 2530 |
| 14 | 2534 | 14: 2537 2540 2597 2601; 15: 2543 2546 2551 2553 2577 2583 2590 | 2536 2538 2549 2558 2560 2561 2563 2565 2566 2568 2570 2571 2576 2579 2580 2581 2582 2592 2593 2594 2600 |
| 17 | 2626 | 17: 2627 2628 2629 2630 2631 2632; 22: 2633 | 2634 2635 2636 2637 2638 2639 2640 |
| 17 | 2643 | 17: 2644 2649 2650 2651 2652 2653 2654 2655 2656 2657 2658; 21: 2645 | 2646 2660 2661 2662 |
| 17 | 2664 | 17: 2672 2675 2678; 23: 2669; 24: 2676; 25: 2673; 26: 2679 | 2670 2681 |
| 17 | 2682 | 17: 2683 | 2684 2685 2686 |
| 17 | 2692 | 17: 2693 2694 2695 2700 2701 2702 2707 2708 2709; 19: 2712; 20: 2698 2705 | 2697 2704 2711 2714 |
| 17 | 2715 | 17: 2716 | 2717 2718 2719 2720 2721 2722 2723 |
| 17 | 2727 | 22: 2729 2734 2738 | 2730 2732 2736 2740 2742 |
| 17 | 2746 | 17: 2747 2748 2773 2776 2780 2790 2798 2808 2815 2819; 22: 2755 2761 2765 2771 | 2775 2784 2786 2795 2810 2812 2818 |
| 27 | 2844 | 27: 2845 2853 2855 2858; 28: 2846 2852 2854 2856 | 2847 2848 2849 2850 2859 2860 2861 |
| 27 | 2867 | 27: 2868 2872 2873 2874 | 2869 2870 2871 2875 |
| 27 | 2888 | 27: 2889; 31: 2890 | 2891 |
| 27 | 2893 | 27: 2896 2900 2902 2907 2910 | 2897 2905 2906 2908 2909 2911 2912 2913 2914 |
| 27 | 2918 | 27: 2919; 29: 2920 | 2922 2923 |
| 27 | 2924 | 27: 2925; 29: 2926 | 2927 |
| 27 | 2930 | 27: 2931 2936 | 2932 2933 2937 2938 2939 2940 |
| 27 | 2948 | 27: 2951; 30: 2953 2957 2963 2965 2968 | 2955 2960 2961 2964 2967 |
| 32 | 3025 | 32: 3026 3027 3028 3029 3030 3031; 35: 3033 | 3034 3035 3036 3037 3039 3040 3041 |
| 32 | 3044 | 32: 3045 3055; 36: 3046 | 3047 3048 3049 3050 3051 3052 3054 3056 3058 3060 3062 3064 3066 3069 |
| 32 | 3071 | 32: 3075; 33: 3076 3078 3081 | 3077 3083 |
| 32 | 3090 | 32: 3096 3099 3103 3105 3107 3109 3113; 34: 3091 | 3092 3093 3094 3101 3111 3115 |
| 32 | 3119 | 32: 3121; 35: 3124 3127 | 3122 3125 3131 3133 |
| 32 | 3135 | 32: 3138 3139 3140 3141 3142 | 3143 |
| 32 | 3145 | 32: 3147 3157 3165 3173 | 3148 3152 3153 3159 3161 3162 3167 3169 3170 3175 |
| 32 | 3177 | 32: 3179 3185 | 3180 3181 3183 3186 |
| 32 | 3191 | 32: 3197 3204 3213 3229 3234 3250 3255 | 3200 3202 3205 3211 3216 3227 3230 3233 3236 3249 3251 3254 3256 3258 3271 |
| 32 | 3274 | 32: 3287; 37: 3278 3280 | 3282 3283 3284 3285 3290 3291 |
| 38 | 3341 | 38: 3343; 39: 3345 3350 3353 3357 3359 3360 3361 3362 3363 3366 3368 3370 3372 | 3344 3346 3347 3348 3349 3355 3356 3374 |
| 38 | 3375 | 39: 3376 |  |
| 38 | 3379 | 38: 3380 3382 3383 3384 | 3385 3386 |
| 38 | 3390 | 38: 3392 3393 3394 3395 3396 3397 3398; 42: 3399 3402 | 3401 3403 |
| 38 | 3405 | 38: 3408 3409 3410 3411 3412 3413; 41: 3414 3417 | 3416 3418 |
| 38 | 3420 | 38: 3422 3424 3426; 40: 3428 3439 | 3423 3425 3427 3430 3431 3432 3433 3434 3435 3436 3437 3438 3440 3441 3442 3443 3444 3445 3446 3447 3448 3449 |
| 38 | 3453 | 38: 3455 | 3456 3458 3460 3462 3464 |
| 38 | 3466 | 38: 3468 | 3469 3470 |
| 38 | 3471 | 43: 3472 3475 3481 | 3473 3476 3477 3484 3488 3492 |

## Minigames, moves, skills and gadgets

| Thing | State | How, and what was seen |
| --- | --- | --- |
| Sly: run, jump, climb, cane, rope from a jump | ends | input |
| Sly: crawl under and through things | ends | input after `level`, `crawl_space.txt` (row 36), also rows 10 and 16: in, along, out |
| Sly: ledge, pipe, attach point | ends | input, in job 1760 |
| Sly: pole, hook | not tried | they are built with the right classes in every level; the ways to reach them were not played |
| Murray, Bentley: moves | not tried | Murray stands, carries and is drawn (rows 14 and 32, moved) |
| The arc shown before a throw | starts | moved, `restart 1906` and `restart 3139` |
| Binocucom: raise, zoom in to seven times and out, lower | ends | input after `level`, `binocucom.txt`; reticle, arrows and gauges as on the original (2026-12-30) |
| Sly: crawl under a table | ends | input, in task 1780 |
| Sly: fight with the cane, the guards' blows, the health arc, death and the return to the safe point | ends | input, in job 1771 (2026-12-31) |
| Lasers burn, throw back and kill | ends | input, in job 1771 |
| Bentley's hacking game | starts | in job 3420; not won |
| Pots and cases break and give coins | ends | |
| Carmelita shoots in the chase | ends | moved |
| Everything else | not tried | to be listed from the disc |

## Menus and saves

| Thing | State | How, and what was seen |
| --- | --- | --- |
| Save from the pause menu, resume from the title | ends | input |
| Load Game, autosave, New Game over a used slot | not tried | |
| Options: Invert Camera Left/Right | ends | input |
| Options: the other rows | not tried | |

## Textures and sound, by level

For each level: the places looked at, what is wrong in the picture, the sound commands not handled. Levels not in the table have not been gone through.

| Level row | Place | Picture | Sound |
| --- | --- | --- | --- |
| all 44 | the entrance, 42 s, `level_sweep.py` | no texture or palette is read from memory that was never written, was overwritten or was cut short; five pictures of each looked right (2026-12-31) | not compared |
| all | the first task of every job, 85 s, and nearly all of the 304 tasks that name a row, some seconds each | the same check names nothing (2026-12-31) | not compared |
| 7, 36 | the entrance | matches the original (2026-12-31) | not compared |
| 2, 14 | the start of tasks 1852 and 2487 | match the original (2026-12-31); the red and gold scarf and the black panel are right | not compared |
| 0 | task 1680, `task_1680.txt` | not gone through | compared with the original (2026-12-31): every line whole, speech within 3 %, the same bank commands at the opening, levels over 5 s 3 to 15 % above the original's; two or three bank sounds differ more (`SLY2_PROGRESS.md`, Sound); the highs of speech and the wavering of sounds are now as there |
| 2 | the briefing on the roof | looked right, not compared (2026-12-31) | not compared |
| 2 | job 1760 | matches the original (2026-12-31): brightness, arrows, camera after each scene | not compared |
| 17 | the start of task 2810 | matches the original (2026-12-31) | not compared |
