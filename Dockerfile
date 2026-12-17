# One image: API, harness runner and UI (static files served by the same app).
# Plugin binaries (glab, kubectl, ...) are NOT baked in. To add one, extend this image:
#   FROM constellation:local
#   USER root
#   COPY --from=<tool-image> /usr/local/bin/kubectl /usr/local/bin/kubectl
#   USER constellation
# or mount the binary into /usr/local/bin at run time.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CONSTELLATION_HOST=0.0.0.0 \
    CONSTELLATION_PORT=8000

# tree-sitter language packages ship prebuilt wheels; no compiler needed.
# curl: HEALTHCHECK and the radar plugin (`curl --negotiate -u :`; Debian's curl is built with GSS-API/SPNEGO,
#   libgssapi-krb5 comes in as its dependency). krb5-user provides `klist`, which the radar plugin uses to
#   detect a missing or expired ticket. The ticket itself is mounted read-only by the human (KRB5CCNAME=FILE:...).
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl krb5-user \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 constellation

# Kerberos client config: realm from DNS (no secrets); mount your own file over it to pin KDCs.
RUN printf '[libdefaults]\n    default_realm = CORP.WIN.IA55.NET\n    dns_lookup_realm = false\n    dns_lookup_kdc = true\n    rdns = false\n    forwardable = true\n' > /etc/krb5.conf

WORKDIR /app
COPY pyproject.toml ./
COPY constellation ./constellation

# Package index: leave unset for public PyPI, or point at an internal mirror, e.g.
#   docker build --build-arg PIP_INDEX_URL=http://mirror.example/simple --build-arg PIP_TRUSTED_HOST=mirror.example .
# If the network intercepts TLS instead, pass the host CA bundle as a build secret (verification stays ON,
# and the bundle is not stored in the image):  docker build --secret id=cabundle,src=/etc/pki/tls/certs/ca-bundle.crt .
ARG PIP_INDEX_URL=
ARG PIP_TRUSTED_HOST=
RUN --mount=type=secret,id=cabundle,required=false \
    if [ -s /run/secrets/cabundle ]; then export PIP_CERT=/run/secrets/cabundle; fi; \
    pip install ${PIP_INDEX_URL:+--index-url "$PIP_INDEX_URL"} ${PIP_TRUSTED_HOST:+--trusted-host "$PIP_TRUSTED_HOST"} .

USER constellation
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
    CMD curl -fs "http://localhost:${CONSTELLATION_PORT}/api/health" || exit 1

# Migrations run at app start (migration runner owned by T10), not in a separate process.
CMD ["python", "-m", "constellation"]
