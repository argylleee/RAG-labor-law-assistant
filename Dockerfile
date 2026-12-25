FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# Model first, so a code change does not download it again.
COPY src/laborlaw/settings.py src/laborlaw/settings.py
COPY scripts/fetch_model.py scripts/fetch_model.py
RUN PYTHONPATH=src python scripts/fetch_model.py

COPY pyproject.toml README.md LICENSE ./
COPY src src
RUN pip install -e .

# The search index is built once, here, as root. The app user only reads it.
COPY data/provisions.json data/provisions.json
COPY scripts/build_index.py scripts/build_index.py
RUN python scripts/build_index.py

RUN useradd --no-create-home app
USER app

CMD ["sh", "-c", "exec uvicorn laborlaw.web:app --host 0.0.0.0 --port ${PORT:-8000}"]
