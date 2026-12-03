# 社内ポータルの api のイメージ。
# bookworm に固定（土台のイメージは Debian の版名まで固定する）。DB を持たないので DB の道具は入れない。
#
# ステージ:
# - runtime（既定。最後のステージ）: 本番のイメージ。tests と pytest は入れない。
# - test: base に pytest と tests を足したもの（`docker build --target test` で別に作る）。
FROM python:3.12-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Tokyo

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app

# /data は compose の volume（委任の鍵 delegate.json とアイコンのキャッシュ）。
# 名前付き volume は初めて作るときにこの持ち主と権限を写すので、app（uid 10001）だけが読み書きできるようにしておく。
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data \
 && chown -R app:app /app /data \
 && chmod 700 /data

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --retries=5 CMD curl -fs http://localhost:8000/healthz || exit 1

# X-Forwarded-* を信じるのは FORWARDED_ALLOW_IPS（compose で web コンテナの固定 IP）からだけ。
CMD ["sh", "-c", "exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]


# ---- テスト用（本番には使わない） ----
FROM base AS test
COPY requirements-dev.txt ./
RUN pip install -r requirements-dev.txt
COPY tests ./tests
COPY pytest.ini ./
RUN chown -R app:app /app
USER app
CMD ["python", "-m", "pytest", "-q"]


# ---- 本番（既定） ----
FROM base AS runtime
USER app
