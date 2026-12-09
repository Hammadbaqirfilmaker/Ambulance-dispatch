# RapidResponse EMS — Ambulance Dispatch (port 5001)
# Owner: Hammad. Flask + SQLite. Gunicorn entrypoint: app:app
FROM python:3.12-slim


WORKDIR /app

COPY requirements.txt .
# Dependencies install OFFLINE from a vendored wheelhouse (vendor/*.whl),
# built on the host with `python3 -m pip wheel -w vendor -r requirements.txt`.
# Why offline: this VM cannot give build containers a network — dockerd
# runs --bridge=none (the VM has no NET_ADMIN, so no bridge and no
# --network host), so pip inside a build cannot reach PyPI. The wheelhouse
# is built by the Jenkins Test stage (and by hand before `docker build`);
# it is git-ignored and never committed. Same packages, same versions —
# only the download step moves out of the image build.
COPY vendor/ /tmp/vendor/
RUN pip install --no-cache-dir --no-index --find-links=/tmp/vendor -r requirements.txt

COPY app.py schema.sql seed.py README.md ./
COPY templates/ ./templates/
COPY static/ ./static/

ENV PYTHONUNBUFFERED=1

EXPOSE 5001

# NOTE — database is NOT baked into the image.
# The live database file is committed to the repository as a record, but the
# container starts empty. The app does NOT auto-create its tables under
# gunicorn: init_db() in app.py only runs
# inside `if __name__ == "__main__":`, which gunicorn never executes.
# So on first start, seed the DB exactly as the EC2 deploy does:
#   docker exec <container> python3 seed.py
# seed.py builds ambulance.db from schema.sql + demo data (6 users,
# 4 hospitals, 6 ambulances, 8 crew, 12 incidents). WARNING: seed.py
# deletes any existing ambulance.db first — never run it against a
# container holding live data. The app creates uploads/ itself on start.
CMD ["gunicorn", "--bind", "0.0.0.0:5001", "--workers", "1", "app:app"]
