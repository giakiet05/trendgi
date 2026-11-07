# YouTube seed experiment

The first seed set covers news (VTV24, Báo Tuổi Trẻ), culture (Vietcetera), technology (Tinh tế), and sports (On Sports Plus). Channel IDs and recent uploads were checked through the YouTube Data API. This is a small, editable experiment set, not a representative sample of YouTube or proof that a topic spread beyond the seeds. Channels from the same publisher must be assessed for editorial independence during trend processing.

Edit `seeds.json` to change the set. The collector calls `channels.list` to find the uploads playlist, paginates through `playlistItems.list`, and batches `videos.list` for content and current metrics. It does not use keyword search. `--max-videos` is the maximum retrieved per seed, not a publication-age filter. Each run writes a separate JSONL file per channel; reruns preserve distinct metrics snapshots for the same video. Missing API fields remain `null`.

Test from the repository root:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/apps/experiments/youtube:/app" -w /app python:3.12-slim python -m unittest discover -s tests -v
```

Run with `YOUTUBE_API_KEY` in the shell environment:

```bash
docker run --rm --user "$(id -u):$(id -g)" -e YOUTUBE_API_KEY -v "$PWD/apps/experiments/youtube:/app" -w /app python:3.12-slim python youtube_experiment.py --max-videos 50
```

The output is written to `output/<run-time>-<channel-id>.jsonl`. Keep the output local; do not commit collected data or credentials.
