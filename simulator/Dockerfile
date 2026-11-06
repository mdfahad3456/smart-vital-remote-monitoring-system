# Build context: repository root
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

COPY simulator/requirements.txt simulator/requirements.txt
RUN pip install -r simulator/requirements.txt

COPY shared shared
RUN pip install ./shared

COPY simulator simulator
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown -R app /srv /data
USER app

WORKDIR /srv/simulator
EXPOSE 8100
CMD ["python", "run_simulator.py"]
