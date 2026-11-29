# Quality Assurance Report: `trend-labels-20261127`

- **Annotator model:** `gpt-6-luna (Codex agent + OpenAI Batch API)` (single model across full corpus)
- **Total documents labeled:** 68,028 (36,824 in backtest window)
- **Total `unsure: true`:** 538 (0.79%)
- **Total QA corrections (`corrected: true`):** 630

## 1. Label Distribution

| Label | Total | Share | Backtest window | Unsure | Corrected | Top sources |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `organ_donation` | 3,398 | 5.00% | 3,349 | 214 | 53 | threads:2908, youtube:273, tiktok:137 |
| `iphone_duo` | 1,198 | 1.76% | 1,005 | 13 | 8 | tiktok:567, youtube:315, threads:223 |
| `bigbang` | 3,802 | 5.59% | 2,884 | 48 | 51 | threads:2603, tiktok:779, youtube:340 |
| `california_fitness` | 671 | 0.99% | 541 | 30 | 3 | threads:301, tiktok:250, youtube:108 |
| `halloween` | 1,127 | 1.66% | 1,028 | 27 | 23 | tiktok:438, threads:331, youtube:330 |
| `olympia` | 1,371 | 2.02% | 1,252 | 35 | 36 | threads:628, tiktok:361, youtube:262 |
| `a2_prison_escape` | 156 | 0.23% | 142 | 1 | 30 | news:61, tiktok:46, youtube:34 |
| `us_midterms` | 198 | 0.29% | 168 | 13 | 36 | news:89, youtube:67, threads:22 |
| `laos_na_visit` | 65 | 0.10% | 41 | 1 | 10 | news:60, tiktok:4, youtube:1 |
| `shark_binh_trial` | 224 | 0.33% | 195 | 2 | 57 | news:96, tiktok:71, threads:29 |
| `quan_nha_haha` | 399 | 0.59% | 380 | 0 | 0 | tiktok:226, youtube:153, threads:11 |
| `ecco` | 44 | 0.06% | 44 | 4 | 5 | news:17, threads:15, tiktok:11 |
| `binance_hack` | 168 | 0.25% | 164 | 12 | 27 | tiktok:59, news:51, youtube:32 |
| `france_unrest` | 1,102 | 1.62% | 961 | 67 | 28 | threads:629, youtube:242, tiktok:212 |
| `noise` | 54,105 | 79.53% | 24,670 | 71 | 263 | news:28601, threads:13801, tiktok:6311 |

## 2. Regex Cross-Check Discrepancies

| Label | Both (regex & LLM) | Regex only (LLM != X) | LLM only (no regex) | Total LLM |
| --- | ---: | ---: | ---: | ---: |
| `organ_donation` | 2,865 | 70 | 533 | 3,398 |
| `iphone_duo` | 1,030 | 26 | 168 | 1,198 |
| `bigbang` | 3,761 | 143 | 41 | 3,802 |
| `california_fitness` | 394 | 120 | 277 | 671 |
| `halloween` | 1,077 | 235 | 50 | 1,127 |
| `olympia` | 1,323 | 454 | 48 | 1,371 |
| `a2_prison_escape` | 150 | 9 | 6 | 156 |
| `us_midterms` | 155 | 59 | 43 | 198 |
| `laos_na_visit` | 61 | 6 | 4 | 65 |
| `shark_binh_trial` | 213 | 15 | 11 | 224 |
| `quan_nha_haha` | 365 | 3 | 34 | 399 |
| `ecco` | 38 | 2 | 6 | 44 |
| `binance_hack` | 163 | 343 | 5 | 168 |
| `france_unrest` | 842 | 192 | 260 | 1,102 |
| **Total (14 trends)** | **12,437** | **1,677** | **1,486** | **13,923** |

### QA Corrections Applied

- Inspected discrepancies and anomalous-date items; applied **630** corrections (`corrected: true`).

| Original label | Corrected label | Count |
| --- | --- | ---: |
| `noise` | `shark_binh_trial` | 57 |
| `california_fitness` | `noise` | 53 |
| `noise` | `organ_donation` | 51 |
| `organ_donation` | `noise` | 49 |
| `france_unrest` | `noise` | 49 |
| `noise` | `bigbang` | 48 |
| `noise` | `olympia` | 36 |
| `noise` | `us_midterms` | 36 |
| `bigbang` | `noise` | 32 |
| `noise` | `a2_prison_escape` | 29 |
| `noise` | `france_unrest` | 27 |
| `noise` | `binance_hack` | 26 |
| `olympia` | `noise` | 21 |
| `noise` | `halloween` | 21 |
| `us_midterms` | `noise` | 16 |
| `halloween` | `noise` | 14 |
| `noise` | `laos_na_visit` | 10 |
| `quan_nha_haha` | `noise` | 10 |
| `noise` | `iphone_duo` | 8 |
| `ecco` | `noise` | 5 |
| `iphone_duo` | `noise` | 5 |
| `noise` | `ecco` | 5 |
| `binance_hack` | `noise` | 4 |
| `a2_prison_escape` | `noise` | 4 |
| `noise` | `california_fitness` | 3 |
| `iphone_duo` | `bigbang` | 2 |
| `olympia` | `halloween` | 1 |
| `halloween` | `bigbang` | 1 |
| `us_midterms` | `a2_prison_escape` | 1 |
| `laos_na_visit` | `noise` | 1 |
| `iphone_duo` | `binance_hack` | 1 |
| `olympia` | `france_unrest` | 1 |
| `olympia` | `organ_donation` | 1 |
| `france_unrest` | `organ_donation` | 1 |
| `quan_nha_haha` | `halloween` | 1 |

## Annotation process notes

- **Annotator:** every label comes from `gpt-6-luna`. Batches 141-731 (29,450 documents) were labeled through the Codex agent; the remaining 773 batches (38,578 documents) through the OpenAI Batch API with `label_openai.py` (same `prompt.md`, strict JSON schema with the 15-label enum, 50 documents per request). Earlier partial runs with other models (`flash`, Gemini Neon) were discarded.
- **Mistyped IDs:** the model occasionally copied a `content_item_id` with a few wrong characters. An unknown ID was mapped back only when exactly one unreturned planned ID was within 3 edits; 23 IDs were repaired this way and are listed in each checkpoint's `warnings`.
- **Regex mismatch re-labeling:** reading samples of the 3,765 regex/LLM mismatches showed systematic false negatives on small events (for example most `shark_binh_trial` regex hits had been labeled `noise`). All 3,737 mismatched documents were therefore re-labeled by `gpt-6-luna` with the same prompt in batches of 10, and the second label replaced the first: 628 documents changed (378 from the regex-only side, 258 from the LLM-only side). A sample read of the changes showed the second pass mostly right (generic gym, crypto, protest and organ-trafficking posts moved to `noise`; clear trend posts recovered), with a few regressions on thin captions whose context came from a reply thread (for example a Quán Nhà Haha episode post without the show name).
- **Manual corrections:** 2 documents about unrelated sword standoffs (Hà Long, Thanh Hóa) moved from `a2_prison_escape` to `noise` after Kiệt's review of a random sample.
- **Timeline note:** the A2 escape started on 2026-10-21 (four inmates escaped that afternoon), earlier than the "from 29/10" in the brief's label table; labels are unaffected (rule 9), but detection expectations should use 21/10.

## 3. Daily Curves per Trend (UTC+7 Vietnam Time)

- **`organ_donation`** (total 3,398, span 2025-11-06 .. 2026-11-13, peak 2026-11-02 = 768): 11-06:1, 11-13:2, 08-03:1, 09-22:5, 09-23:5, 09-24:10, 09-25:4, 09-26:5, 09-27:7, 10-01:2, 10-02:2, 10-04:1, 10-05:1, 10-06:1, 10-10:1, 10-16:2, 10-17:3, 10-19:1, 10-20:2, 10-21:14, 10-22:365, 10-23:207, 10-24:133, 10-25:131, 10-26:114, 10-27:126, 10-28:298, 10-29:199, 10-30:186, 10-31:235, 11-01:276, 11-02:768, 11-03:286, 11-04:3, 11-13:1
- **`iphone_duo`** (total 1,198, span 2026-08-31 .. 2026-11-21, peak 2026-10-23 = 182): 08-31:1, 09-05:2, 09-06:1, 09-08:2, 09-09:3, 09-10:82, 09-11:25, 09-12:5, 09-13:8, 09-14:1, 09-15:3, 09-16:4, 09-17:3, 09-18:2, 09-19:5, 09-21:2, 09-22:3, 09-23:2, 09-24:1, 09-25:3, 09-26:3, 09-27:2, 09-28:1, 09-30:2, 10-02:2, 10-03:3, 10-04:1, 10-06:2, 10-07:2, 10-09:2, 10-11:4, 10-12:2, 10-13:7, 10-14:3, 10-15:8, 10-16:20, 10-17:8, 10-18:9, 10-19:4, 10-20:8, 10-21:21, 10-22:57, 10-23:182, 10-24:128, 10-25:65, 10-26:81, 10-27:75, 10-28:48, 10-29:56, 10-30:38, 10-31:28, 11-01:32, 11-02:55, 11-03:72, 11-04:7, 11-20:1, 11-21:1
- **`bigbang`** (total 3,802, span 2024-11-25 .. 2026-11-24, peak 2026-10-25 = 599): 11-25:1, 12-20:1, 01-03:1, 05-02:1, 05-03:1, 05-18:1, 05-21:1, 05-24:1, 06-22:1, 06-23:1, 07-21:1, 08-06:1, 08-13:1, 09-19:1, 09-23:1, 09-24:1, 10-14:1, 11-07:1, 11-09:1, 11-10:5, 11-11:1, 11-13:4, 11-14:2, 11-15:1, 11-16:1, 11-17:1, 11-18:1, 11-22:1, 11-23:1, 11-29:2, 12-14:1, 12-21:1, 12-23:1, 12-24:2, 12-25:2, 01-01:1, 01-03:1, 01-05:1, 01-07:1, 01-13:1, 01-23:1, 01-24:1, 02-04:1, 02-15:1, 02-19:1, 02-23:2, 02-25:1, 02-28:2, 03-03:2, 03-04:5, 03-06:2, 03-07:1, 03-08:2, 03-09:1, 03-13:1, 03-15:1, 03-31:1, 04-06:1, 04-10:1, 04-11:3, 04-12:1, 04-13:14, 04-14:9, 04-15:7, 04-16:1, 04-17:1, 04-20:15, 04-21:1, 04-22:4, 04-23:1, 04-25:2, 05-05:1, 05-11:1, 05-14:2, 05-18:1, 06-04:1, 06-07:1, 06-09:2, 06-10:1, 06-11:84, 06-12:19, 06-13:12, 06-15:9, 06-16:5, 06-17:8, 06-18:3, 06-20:4, 06-21:4, 06-22:2, 06-24:2, 06-25:5, 06-26:3, 06-27:2, 06-28:3, 06-29:1, 07-02:1, 07-03:3, 07-04:2, 07-05:1, 07-06:1, 07-07:4, 07-11:3, 07-12:4, 07-13:1, 07-14:2, 07-16:1, 07-17:5, 07-18:1, 07-20:1, 07-21:1, 07-22:3, 07-23:1, 07-24:1, 07-29:14, 07-30:5, 07-31:1, 08-02:2, 08-03:18, 08-04:11, 08-05:1, 08-06:2, 08-07:5, 08-08:5, 08-09:3, 08-10:1, 08-11:5, 08-12:4, 08-13:28, 08-14:43, 08-15:9, 08-16:6, 08-17:30, 08-18:7, 08-19:15, 08-20:8, 08-21:18, 08-22:13, 08-23:9, 08-24:6, 08-25:6, 08-26:4, 08-27:4, 08-28:2, 08-29:1, 08-30:4, 08-31:2, 09-01:3, 09-02:3, 09-04:2, 09-05:6, 09-06:3, 09-07:2, 09-08:1, 09-10:1, 09-12:7, 09-13:6, 09-14:1, 09-15:2, 09-16:4, 09-17:11, 09-18:4, 09-19:3, 09-20:4, 09-21:6, 09-22:7, 09-23:13, 09-24:7, 09-25:3, 09-26:3, 09-27:3, 09-28:4, 09-29:7, 09-30:5, 10-01:9, 10-02:8, 10-03:5, 10-04:5, 10-05:15, 10-06:6, 10-07:11, 10-08:9, 10-09:13, 10-10:18, 10-11:20, 10-12:17, 10-13:7, 10-14:16, 10-15:25, 10-16:32, 10-17:20, 10-18:31, 10-19:43, 10-20:34, 10-21:38, 10-22:87, 10-23:156, 10-24:557, 10-25:599, 10-26:336, 10-27:167, 10-28:156, 10-29:112, 10-30:107, 10-31:77, 11-01:94, 11-02:64, 11-03:122, 11-04:11, 11-08:1, 11-09:1, 11-19:1, 11-20:1, 11-21:4, 11-22:3, 11-24:1
- **`california_fitness`** (total 671, span 2024-09-12 .. 2026-11-04, peak 2026-10-26 = 93): 09-12:1, 01-18:1, 03-11:1, 03-18:1, 03-31:1, 04-28:2, 04-30:1, 05-01:1, 05-07:1, 05-15:1, 05-17:1, 05-28:1, 07-14:1, 07-17:7, 07-18:2, 07-19:2, 07-21:1, 07-22:2, 07-24:1, 07-26:1, 07-28:4, 08-07:1, 08-08:1, 08-09:2, 08-11:1, 08-12:1, 08-14:1, 08-20:1, 08-22:1, 08-30:1, 09-04:1, 09-07:2, 09-09:2, 09-12:1, 09-15:2, 09-16:2, 09-17:2, 09-18:1, 09-23:1, 09-25:1, 09-26:1, 09-28:2, 09-29:6, 09-30:5, 10-01:12, 10-02:8, 10-03:3, 10-06:1, 10-07:4, 10-08:5, 10-09:2, 10-10:6, 10-11:4, 10-12:4, 10-13:7, 10-14:4, 10-15:7, 10-16:8, 10-17:2, 10-18:3, 10-19:12, 10-20:8, 10-21:10, 10-22:4, 10-23:9, 10-24:51, 10-25:43, 10-26:93, 10-27:56, 10-28:43, 10-29:35, 10-30:31, 10-31:45, 11-01:25, 11-02:18, 11-03:33, 11-04:2
- **`halloween`** (total 1,127, span 2019-10-12 .. 2026-11-04, peak 2026-10-31 = 282): 10-12:1, 10-04:1, 10-18:1, 10-23:2, 10-26:2, 10-29:1, 10-30:1, 10-31:3, 11-01:2, 11-02:2, 11-06:1, 11-10:1, 11-30:1, 06-16:1, 09-28:1, 10-01:1, 10-03:1, 10-18:1, 10-21:1, 10-24:1, 10-25:1, 10-27:4, 10-28:2, 10-29:1, 10-30:3, 10-31:16, 11-01:3, 11-03:3, 06-27:1, 07-22:1, 08-06:1, 08-12:1, 09-18:1, 09-20:1, 09-22:1, 09-27:1, 09-30:1, 10-01:2, 10-02:5, 10-03:2, 10-04:1, 10-05:2, 10-06:4, 10-07:2, 10-09:3, 10-10:3, 10-11:3, 10-12:4, 10-14:1, 10-15:6, 10-16:3, 10-17:14, 10-18:2, 10-20:4, 10-21:11, 10-22:13, 10-23:11, 10-24:18, 10-25:18, 10-26:23, 10-27:43, 10-28:28, 10-29:37, 10-30:137, 10-31:282, 11-01:245, 11-02:88, 11-03:42, 11-04:2
- **`olympia`** (total 1,371, span 2024-10-16 .. 2026-11-04, peak 2026-11-01 = 739): 10-16:1, 04-21:1, 06-15:1, 07-20:1, 07-22:1, 10-19:1, 10-25:2, 10-26:19, 10-27:4, 10-28:1, 10-29:2, 11-04:2, 11-08:1, 11-16:1, 11-23:1, 12-07:1, 12-08:1, 12-14:1, 01-25:2, 01-29:1, 02-01:1, 02-05:1, 02-12:1, 03-14:1, 04-07:2, 04-09:2, 04-26:5, 04-27:1, 04-30:1, 05-26:1, 06-01:1, 06-08:3, 06-13:1, 06-15:2, 07-02:1, 07-05:1, 07-16:1, 07-24:1, 07-26:7, 07-27:3, 07-28:1, 07-29:1, 07-31:1, 08-06:1, 08-10:1, 08-14:3, 08-19:2, 08-21:1, 08-27:1, 08-30:1, 09-02:1, 09-05:2, 09-06:1, 09-07:1, 09-10:1, 09-13:1, 09-15:1, 09-17:1, 09-18:1, 09-24:1, 09-29:2, 10-01:1, 10-05:1, 10-06:2, 10-09:1, 10-10:1, 10-11:4, 10-14:1, 10-15:1, 10-18:3, 10-19:2, 10-20:2, 10-21:2, 10-22:6, 10-23:4, 10-24:2, 10-25:19, 10-26:19, 10-27:13, 10-28:13, 10-29:23, 10-30:44, 10-31:50, 11-01:739, 11-02:203, 11-03:100, 11-04:6, unknown:1
- **`a2_prison_escape`** (total 156, span 2026-10-22 .. 2026-11-10, peak 2026-11-03 = 62): 10-22:3, 10-23:1, 10-24:4, 10-25:4, 10-26:1, 10-27:1, 10-28:5, 10-29:20, 10-30:9, 10-31:4, 11-01:9, 11-02:13, 11-03:62, 11-04:10, 11-06:1, 11-07:3, 11-09:1, 11-10:1, unknown:4
- **`us_midterms`** (total 198, span 2026-06-01 .. 2026-11-09, peak 2026-11-03 = 85): 06-01:1, 06-03:1, 06-05:1, 10-12:1, 10-13:2, 10-14:1, 10-20:2, 10-22:3, 10-24:1, 10-26:1, 10-27:2, 10-28:5, 10-31:3, 11-01:9, 11-02:30, 11-03:85, 11-04:42, 11-06:1, 11-09:2, unknown:5
- **`laos_na_visit`** (total 65, span 2026-10-29 .. 2026-11-04, peak 2026-11-03 = 32): 10-29:1, 10-30:1, 11-02:7, 11-03:32, 11-04:1, unknown:23
- **`shark_binh_trial`** (total 224, span 2024-12-10 .. 2026-11-09, peak 2026-11-04 = 42): 12-10:1, 03-20:1, 07-15:1, 10-21:1, 10-26:21, 10-27:11, 10-28:15, 10-29:16, 10-30:40, 10-31:24, 11-01:7, 11-02:27, 11-03:9, 11-04:42, 11-07:3, 11-08:4, 11-09:1
- **`quan_nha_haha`** (total 399, span 2025-05-18 .. 2026-11-25, peak 2026-11-01 = 50): 05-18:1, 07-21:1, 04-10:1, 10-06:1, 10-07:3, 10-08:1, 10-16:1, 10-17:1, 10-18:1, 10-19:1, 10-20:5, 10-21:8, 10-22:14, 10-23:9, 10-24:10, 10-25:10, 10-26:33, 10-27:26, 10-28:19, 10-29:23, 10-30:49, 10-31:30, 11-01:50, 11-02:34, 11-03:48, 11-04:12, 11-08:1, 11-18:2, 11-20:1, 11-24:2, 11-25:1
- **`ecco`** (total 44, span 2026-11-02 .. 2026-11-04, peak 2026-11-03 = 39): 11-02:4, 11-03:39, 11-04:1
- **`binance_hack`** (total 168, span 2026-10-30 .. 2026-11-26, peak 2026-10-30 = 62): 10-30:62, 10-31:29, 11-01:31, 11-02:21, 11-03:18, 11-04:5, 11-26:2
- **`france_unrest`** (total 1,102, span 2019-12-09 .. 2026-11-04, peak 2026-10-18 = 148): 12-09:1, 10-15:1, 03-30:1, 04-14:1, 07-08:1, 07-15:1, 02-22:1, 07-28:1, 12-06:1, 12-13:1, 06-02:1, 08-28:1, 09-10:1, 09-11:3, 09-12:2, 09-13:2, 09-14:4, 09-15:3, 09-16:1, 09-17:3, 09-18:2, 09-19:1, 09-20:1, 10-16:1, 11-14:1, 11-24:1, 12-09:1, 12-19:1, 12-20:1, 05-10:1, 06-01:1, 06-04:3, 06-23:1, 07-05:1, 07-15:1, 07-20:1, 08-25:1, 08-26:1, 08-28:2, 09-19:1, 09-30:3, 10-01:2, 10-02:10, 10-03:4, 10-04:6, 10-05:8, 10-06:7, 10-07:12, 10-08:5, 10-09:10, 10-10:10, 10-11:4, 10-13:5, 10-14:1, 10-15:2, 10-16:8, 10-17:10, 10-18:148, 10-19:120, 10-20:82, 10-21:56, 10-22:36, 10-23:32, 10-24:42, 10-25:46, 10-26:28, 10-27:62, 10-28:47, 10-29:27, 10-30:24, 10-31:35, 11-01:55, 11-02:59, 11-03:40, 11-04:1

## 4. Stability Re-labeling (2% Random Sample, Fresh Session)

- **Sample size:** 1,361 documents (2%, seed `20261127`)
- **Exact label agreement:** 1,340 / 1,361 (**98.46%**)
- **Cohen's kappa:** **0.9551**
- **`unsure` flag flips:** 21

| Label (pass 1) | Count | Agreed | Agreement |
| --- | ---: | ---: | ---: |
| `organ_donation` | 59 | 57 | 96.61% |
| `iphone_duo` | 20 | 19 | 95.00% |
| `bigbang` | 75 | 75 | 100.00% |
| `california_fitness` | 19 | 18 | 94.74% |
| `halloween` | 13 | 13 | 100.00% |
| `olympia` | 25 | 23 | 92.00% |
| `a2_prison_escape` | 1 | 1 | 100.00% |
| `us_midterms` | 2 | 2 | 100.00% |
| `laos_na_visit` | 3 | 3 | 100.00% |
| `shark_binh_trial` | 4 | 4 | 100.00% |
| `quan_nha_haha` | 7 | 7 | 100.00% |
| `ecco` | 3 | 2 | 66.67% |
| `binance_hack` | 5 | 5 | 100.00% |
| `france_unrest` | 27 | 24 | 88.89% |
| `noise` | 1,098 | 1,087 | 99.00% |

Top pass-1 vs pass-2 disagreements:

| Pass 1 | Pass 2 | Count |
| --- | --- | ---: |
| `noise` | `bigbang` | 3 |
| `noise` | `organ_donation` | 3 |
| `france_unrest` | `noise` | 3 |
| `organ_donation` | `noise` | 2 |
| `noise` | `france_unrest` | 2 |
| `olympia` | `noise` | 2 |
| `ecco` | `noise` | 1 |
| `california_fitness` | `noise` | 1 |
| `iphone_duo` | `bigbang` | 1 |
| `noise` | `binance_hack` | 1 |
| `noise` | `olympia` | 1 |
| `noise` | `laos_na_visit` | 1 |

## 5. Blind Human Review Sample (`review.csv`)

- **Sample size:** 300 documents (seed `20261127`), exported without LLM labels to `review.csv` (matching key stored separately in gitignored `review-key.csv`).
- **Priority mix:** `regular`: 113, `unsure`: 76, `unsure+regex_mismatch`: 73, `regex_mismatch`: 29, `unsure+regex_hit`: 9
- **Per-stratum counts:** `organ_donation`: 15, `iphone_duo`: 15, `bigbang`: 15, `california_fitness`: 15, `halloween`: 15, `olympia`: 15, `a2_prison_escape`: 15, `us_midterms`: 15, `laos_na_visit`: 15, `shark_binh_trial`: 15, `quan_nha_haha`: 15, `ecco`: 15, `binance_hack`: 15, `france_unrest`: 15, `noise`: 90
