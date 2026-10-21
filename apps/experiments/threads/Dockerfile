FROM mcr.microsoft.com/playwright/python:v1.55.0-noble

RUN python -m pip install --no-cache-dir playwright==1.55.0

WORKDIR /app

ENTRYPOINT ["python", "threads_experiment.py"]
