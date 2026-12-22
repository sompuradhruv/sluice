# Optional: the API and the site in one small container, for any host that runs containers.
# The documented free deployment (docs/DEPLOY.md) does not need this file.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements-serve.txt .
RUN pip install -r requirements-serve.txt
COPY sluice ./sluice
COPY web ./web
COPY artifacts/sluice.db ./artifacts/
RUN useradd -m -u 1000 user && chown -R user /app
USER user
ENV PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "uvicorn sluice.api:app --host 0.0.0.0 --port ${PORT}"]
