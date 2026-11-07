FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2

RUN apt-get update \
    && apt-get install --no-install-recommends -y libglib2.0-0 libgl1 libgomp1 \
    && apt-get clean

WORKDIR /work
COPY requirements.txt /tmp/ocr-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/ocr-requirements.txt

ENTRYPOINT ["python", "main.py"]
