
### Corpus `full` (34131 documents, 59 runs, seeds [42, 43, 44])

| min_topic_size | % expectations | labels all met | ARI | NMI | trends | FP flags | clusters/run | clustered docs/run | small-label purity met |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 18 | 78.18 | 6.00 | 0.8837 | 0.8551 | 37.00 | 20.00 | 38.6 | 7394 | 3.67 |
| 30 | 77.58 | 6.00 | 0.8784 | 0.8499 | 36.33 | 19.33 | 33.0 | 7264 | 3.67 |
| 40 | 75.76 | 6.00 | 0.8698 | 0.8427 | 33.00 | 16.00 | 28.7 | 7117 | 3.67 |
| 50 | 72.73 | 6.00 | 0.8658 | 0.8368 | 31.00 | 15.00 | 26.1 | 7003 | 3.67 |

Cluster sizes over all runs (sum of three seeds / 3):

| min_topic_size | 0-29 | 30-49 | 50-99 | 100+ |
|---:|---:|---:|---:|---:|
| 18 | 331 | 407 | 479 | 1060 |
| 30 | 0 | 407 | 479 | 1060 |
| 40 | 0 | 154 | 479 | 1060 |
| 50 | 0 | 0 | 479 | 1060 |

Labels whose result changes against min_topic_size=18 (seeds where it happens):

| min_topic_size | label | detected → not detected | all met → not all met | not all met → all met |
|---:|---|---:|---:|---:|

Trends present at min_topic_size=18 but not at the higher gate, as tracked label/labeled majority (count over seeds; topic size when the trend opened):

| min_topic_size | trend | lost (seeds) | topic sizes at open |
|---:|---|---:|---|
| 30 | -/noise | 2 | 912, 735 |
| 40 | -/noise | 12 | 271, 319, 364, 771, 506, 579, 599, 912, 271, 364, 505, 735 |
| 50 | -/noise | 15 | 224, 271, 319, 364, 771, 366, 495, 506, 579, 599, 912, 271, 364, 505, 735 |
| 50 | halloween/halloween | 3 | 318, 318, 318 |

### Corpus `flat` (24670 documents, 59 runs, seeds [42, 43, 44])

| min_topic_size | % expectations | labels all met | ARI | NMI | trends | FP flags | clusters/run | clustered docs/run | small-label purity met |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 18 | 84.24 | 7.33 | 0.8782 | 0.8560 | 17.00 | 2.67 | 30.9 | 5861 | 6.00 |
| 30 | 82.43 | 6.33 | 0.8710 | 0.8485 | 17.00 | 2.67 | 27.5 | 5783 | 6.00 |
| 40 | 80.61 | 6.00 | 0.8631 | 0.8429 | 16.00 | 2.67 | 24.1 | 5666 | 6.00 |
| 50 | 75.15 | 6.00 | 0.8580 | 0.8355 | 15.67 | 2.33 | 22.2 | 5579 | 5.00 |

Cluster sizes over all runs (sum of three seeds / 3):

| min_topic_size | 0-29 | 30-49 | 50-99 | 100+ |
|---:|---:|---:|---:|---:|
| 18 | 197 | 320 | 416 | 890 |
| 30 | 0 | 320 | 416 | 890 |
| 40 | 0 | 116 | 416 | 890 |
| 50 | 0 | 0 | 416 | 890 |

Labels whose result changes against min_topic_size=18 (seeds where it happens):

| min_topic_size | label | detected → not detected | all met → not all met | not all met → all met |
|---:|---|---:|---:|---:|
| 30 | laos_na_visit | 0 | 3 | 0 |
| 40 | binance_hack | 0 | 1 | 0 |
| 40 | laos_na_visit | 0 | 3 | 0 |
| 50 | binance_hack | 0 | 1 | 0 |
| 50 | laos_na_visit | 0 | 3 | 0 |

Trends present at min_topic_size=18 but not at the higher gate, as tracked label/labeled majority (count over seeds; topic size when the trend opened):

| min_topic_size | trend | lost (seeds) | topic sizes at open |
|---:|---|---:|---|
| 40 | ecco/ecco | 3 | 22, 22, 22 |
| 40 | -/noise | 1 | 195 |
| 50 | ecco/ecco | 3 | 22, 22, 22 |
| 50 | -/noise | 1 | 195 |
