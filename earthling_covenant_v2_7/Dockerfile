# Earthling Covenant Technical Alignment Specification (EC-TAS v1.5)
# Reproducible Reference Server & V2.7 Commons Simulation Container
# LOCAL DEMO ONLY: the server has no access control. Publish the port to this computer only:
#   docker build -t ec-tas . && docker run --rm -p 127.0.0.1:8000:8000 ec-tas
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY covenant_commons_v2_7.py .
COPY ec_tas_server.py .
COPY test_ec_tas_server.py .

RUN python covenant_commons_v2_7.py && pytest -v test_ec_tas_server.py

RUN useradd --create-home --shell /bin/bash ectas && chown -R ectas:ectas /app
USER ectas

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/v1/telemetry/status', timeout=3)" || exit 1

CMD ["uvicorn", "ec_tas_server:app", "--host", "0.0.0.0", "--port", "8000"]
