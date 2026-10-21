# Vietnamese news RSS experiment

This experiment collects the active Vietnamese news RSS sources accepted for the trend-detection study. It supports both official RSS index pages and official direct feeds, and uses only the Python standard library.

| Publisher key | Official RSS entry point | Output file |
| --- | --- | --- |
| `vnexpress` | https://vnexpress.net/rss | `output/vnexpress.jsonl` |
| `tuoitre` | https://tuoitre.vn/rss.htm | `output/tuoitre.jsonl` |
| `thanhnien` | https://thanhnien.vn/rss.html | `output/thanhnien.jsonl` |
| `dantri` | https://dantri.com.vn/rss.htm | `output/dantri.jsonl` |
| `tienphong` | https://tienphong.vn/rss/home.rss | `output/tienphong.jsonl` |
| `nhandan` | https://nhandan.vn/rss/home.rss | `output/nhandan.jsonl` |
| `qdnd` | https://www.qdnd.vn/rss | `output/qdnd.jsonl` |
| `vietnamplus` | https://www.vietnamplus.vn/rss/home.rss | `output/vietnamplus.jsonl` |
| `vietnamnet` | https://vietnamnet.vn/home.rss | `output/vietnamnet.jsonl` |
| `infonet` | https://infonet.vietnamnet.vn/rss | `output/infonet.jsonl` |
| `bnews` | https://bnews.vn/rss.html | `output/bnews.jsonl` |
| `vneconomy` | https://vneconomy.vn/rss.html | `output/vneconomy.jsonl` |
| `vov` | https://vov.vn/rss/ | `output/vov.jsonl` |
| `vtv` | https://vtv.vn/rss.htm | `output/vtv.jsonl` |
| `suckhoedoisong` | https://suckhoedoisong.vn/rss | `output/suckhoedoisong.jsonl` |
| `congthuong` | https://congthuong.vn/rss | `output/congthuong.jsonl` |
| `hanoimoi` | https://hanoimoi.vn/rss | `output/hanoimoi.jsonl` |
| `sggp` | https://www.sggp.org.vn/rss/home.rss | `output/sggp.jsonl` |
| `cand` | https://cand.vn/rss/home.rss | `output/cand.jsonl` |
| `giaoducthoidai` | https://giaoducthoidai.vn/rss/home.rss | `output/giaoducthoidai.jsonl` |
| `baodautu` | https://baodautu.vn/rssMain.html | `output/baodautu.jsonl` |
| `cafef` | https://cafef.vn/index.rss | `output/cafef.jsonl` |
| `soha` | https://soha.vn/index.rss | `output/soha.jsonl` |
| `kenh14` | https://kenh14.vn/rss/home.rss | `output/kenh14.jsonl` |
| `nguoiduatin` | https://www.nguoiduatin.vn/rss.html | `output/nguoiduatin.jsonl` |
| `vietnamnews` | https://vietnamnews.vn/rss | `output/vietnamnews.jsonl` |

The migrated archives of Người Lao Động and Pháp Luật TP.HCM under the Tuổi Trẻ domain are intentionally excluded. They stopped being active independent sources on 1 July 2026 and their historical articles cannot contribute to a current observation window.

The number of feeds is discovered again on every run because publishers can add, remove, or rename categories. Every item is mapped to the shared schema in `docs/trend-data.md`. Articles present in several category feeds are emitted once. Their feed URLs and original RSS values are retained in `source_specific.rss.feed_urls` and `source_specific.rss.observations`.

`author` identifies the publisher. RSS bylines remain in the corresponding observation. RSS does not provide an engagement snapshot, so `metrics` is `null`. Missing fields remain `null` rather than becoming zero or an empty list.

The experiment uses the RSS summary as `content.text`; it does not fetch the full article body. A publication time is accepted when the feed states a timezone or when the publisher has an explicitly confirmed source timezone. Tuổi Trẻ uses the configured `Asia/Ho_Chi_Minh` timezone for its timezone-free RSS dates. Other unknown timezone values remain `null`. Pass `--enrich-article-time` to open affected article pages and read explicit publication metadata. That option causes many additional requests during a full crawl.

## Test

Run the unit tests inside Docker from the repository root:

```bash
docker run --rm --user 1000:1000 -v "$PWD/apps/experiments/news:/app" -w /app python:3.12-slim python -m unittest discover -s tests -v
```

## Collect

Collect all feeds and all entries currently exposed by every configured publisher:

```bash
docker run --rm --user 1000:1000 -v "$PWD/apps/experiments/news:/app" -w /app python:3.12-slim python news_experiment.py
```

Collect only Tuổi Trẻ:

```bash
docker run --rm --user 1000:1000 -v "$PWD/apps/experiments/news:/app" -w /app python:3.12-slim python news_experiment.py --publisher tuoitre
```

Limit a diagnostic run to 10 entries from each discovered feed:

```bash
docker run --rm --user 1000:1000 -v "$PWD/apps/experiments/news:/app" -w /app python:3.12-slim python news_experiment.py --limit-per-feed 10
```

Each successful publisher crawl atomically replaces its stable output file. Structured logs report discovered feeds, successful feeds, failed feeds, entry occurrences, unique articles, and duplicates removed. A publisher with any inaccessible feed still writes its successfully collected articles but returns exit status 1 so incomplete coverage is visible.
