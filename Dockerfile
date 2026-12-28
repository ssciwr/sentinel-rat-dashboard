# R 4.4 like in CI; 4.4.1 is the last 4.4 image on Ubuntu 22.04 (jammy), which the
# package snapshot below is built for
FROM rocker/shiny:4.4.1

ENV DEBIAN_FRONTEND=noninteractive
# src/ is copied to /srv/shiny-server/, so the `dashboard` package lives there.
# The package is not pip-installed (pyproject pins requires-python >=3.13, newer
# than the base image's Python), so put it on the path explicitly.
ENV PYTHONPATH=/srv/shiny-server
ENV POSTGRES_DB=sentinel_db
ENV POSTGRES_HOST=db
ENV POSTGRES_PORT=5432
ENV POSTGRES_USER=sentinel_user
ENV POSTGRES_PASSWORD=sentinel_pass

# Only runtime libraries: the R packages come as pre-built binaries (CRAN snapshot
# below), and the database driver psycopg[binary] bundles its own libpq. curl is
# for the compose healthcheck; libxml2 is the library the xml2 R package links to.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    libxml2 \
    && rm -rf /var/lib/apt/lists/*

# The base image pins R packages to a snapshot of 2024-10-30, whose shiny (1.9.1) rejects
# the SVG icons of the UI; they need shiny >= 1.12. Use a newer, also fixed, snapshot.
ENV CRAN=https://p3m.dev/cran/__linux__/jammy/2025-12-15
RUN echo "options(repos = c(CRAN = '${CRAN}'))" >> /usr/local/lib/R/etc/Rprofile.site

COPY install.R /tmp/install.R
# without the test-only packages (testthat, covr)
RUN INSTALL_DEV_PACKAGES=false Rscript /tmp/install.R

WORKDIR /srv/shiny-server
COPY pyproject.toml README.md LICENSE ./
COPY src/dashboard/ /srv/shiny-server/dashboard/

# The dashboard ORM package uses Python 3.13-only syntax (PEP 695 generics),
# newer than the base image's system Python. Provide a real 3.13 interpreter
# (via uv) in a fixed-path venv and install the package's runtime deps into it.
# reticulate (used by the R app) and init_db both run against this interpreter.
# Versions are pinned and installs are restricted to pre-built wheels
# (--only-binary=:all:) so no source-distribution setup scripts run at build.
# uv is mounted from its official image for this step only, so it does not stay
# in the image; the interpreter it downloads goes to a fixed path next to the venv.
ENV UV_PYTHON_INSTALL_DIR=/opt/python
RUN --mount=from=ghcr.io/astral-sh/uv:0.12.23,source=/uv,target=/bin/uv \
    UV_NO_CACHE=1 uv venv --python 3.13 --managed-python /opt/py313 \
    && UV_NO_CACHE=1 uv pip install --python /opt/py313/bin/python --only-binary=:all: \
    "psycopg[binary]==3.3.4" "sqlalchemy==2.0.51" "geoalchemy2==0.20.0" "tzdata==2025.2" "pandas==3.1.2"
ENV RETICULATE_PYTHON=/opt/py313/bin/python
RUN /opt/py313/bin/python -c "import dashboard.init_db"

EXPOSE 3838

# db-init creates the schema in the compose stack; running init_db here too is
# idempotent and keeps the image usable standalone. Use the 3.13 interpreter.
CMD ["sh", "-c", "/opt/py313/bin/python -m dashboard.init_db && R -e 'shiny::runApp(\"/srv/shiny-server/dashboard\", host=\"0.0.0.0\", port=3838)'"]
