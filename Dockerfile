FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    X402_MODE=facilitator \
    X402_NETWORK=base

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt && \
    python -c "import httpx, pathlib; p = pathlib.Path('/opt/de440s.bsp'); r = httpx.get('https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440s.bsp', follow_redirects=True, timeout=120.0); r.raise_for_status(); p.write_bytes(r.content); assert p.stat().st_size == 32726016"

COPY . /app/x402_ephemeris_prototype/
RUN cp /opt/de440s.bsp /app/x402_ephemeris_prototype/data/de440s.bsp

EXPOSE 8080
CMD ["sh", "-c", "uvicorn x402_ephemeris_prototype.server:app --host 0.0.0.0 --port ${PORT:-8080}"]
