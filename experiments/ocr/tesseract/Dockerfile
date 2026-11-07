FROM thesis-ocr:ppocrv6-tiny-cpu

RUN apt-get update \
    && apt-get install --no-install-recommends -y tesseract-ocr \
    && apt-get clean

ENV OMP_THREAD_LIMIT=2 PYTHONPATH=/work
WORKDIR /work/tesseract
ENTRYPOINT ["python", "experiment.py"]
