FROM python:3.13-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.9.28 /uv /bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHON_DOTENV_DISABLED=1 \
    BERTREND_BASE_DIR=/workspace/data \
    HF_HOME=/workspace/cache/huggingface \
    NLTK_DATA=/usr/local/share/nltk_data \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    NUMBA_NUM_THREADS=2 \
    TOKENIZERS_PARALLELISM=false

RUN apt-get update \
    && apt-get install --no-install-recommends -y libgomp1 build-essential
COPY requirements.txt /tmp/bertrend-requirements.txt
RUN uv pip install --system --no-cache --index-strategy unsafe-best-match -r /tmp/bertrend-requirements.txt
RUN python -c "import nltk; nltk.download('stopwords', download_dir='/usr/local/share/nltk_data', raise_on_error=True)"

WORKDIR /opt/bertrend
COPY upstream/bertrend /opt/bertrend/bertrend
COPY upstream/LICENSE.md upstream/AUTHORS.txt /opt/bertrend/
COPY config/bertopic.toml /opt/bertrend/bertrend/config/bertopic_default_config.toml
COPY config/bertrend.toml /opt/bertrend/bertrend/config/bertrend_default_config.toml
COPY config/services.toml /opt/bertrend/bertrend/config/services_default_config.toml
COPY app.py /opt/bertrend/app.py
COPY tests /opt/bertrend/tests
COPY fixtures /opt/bertrend/fixtures

EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.fileWatcherType=none", "--browser.gatherUsageStats=false"]
