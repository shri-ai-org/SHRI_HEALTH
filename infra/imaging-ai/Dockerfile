# shri-imaging-ai: stroke CT models on CPU, research use only (D133). Built from the repository
# root:  docker build -f infra/imaging-ai/Dockerfile -t shri-health/imaging-ai:dev .
# Same pinned base as the API. Packages come only from the hashed lock (wheels only, CPU-only
# torch); the D75 licence check and the runner's tests run during the build; the weights are
# downloaded here, each checked against its sha256, because the running container has no network.
FROM python:3.13.17-slim-trixie@sha256:d98cc29d3266e535dd9da1099688d9cb3ca4753813571e071763d17725460962

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

COPY infra/imaging-ai/requirements.lock /tmp/requirements.lock
# Debian packages up to date first, as in the API image; pip goes after the licence check below.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
    && pip install --require-hashes --no-deps --only-binary=:all: -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock

COPY .github/licences/check_python.py .github/licences/allowed.json /tmp/licences/
RUN python -I /tmp/licences/check_python.py && rm -r /tmp/licences \
    && python -m pip uninstall -y pip && rm -rf /usr/local/lib/python3.13/ensurepip

WORKDIR /opt/imaging-ai
COPY infra/imaging-ai/weights.json infra/imaging-ai/fetch_weights.py ./
RUN python -I fetch_weights.py weights.json /opt/weights && chmod -R a=rX /opt/weights

COPY infra/imaging-ai/runner.py ./
# Our own CT perfusion maps (AGPL-3.0, D75), imported by the runner from its own folder.
COPY ai/perfusion/shri_perfusion ./shri_perfusion
COPY infra/imaging-ai/tests ./tests
RUN python -I -m unittest discover -s tests && rm -r tests \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin imaging \
    && install -d -o 10001 -g 10001 -m 0700 /jobs

# The weights are read-only in the image; TotalSegmentator's own config goes to the tmpfs.
ENV TOTALSEG_WEIGHTS_PATH=/opt/weights/totalseg TOTALSEG_HOME_DIR=/tmp/totalseg \
    BLAST_CT_CACHE_DIR=/opt/weights/blast_ct HOME=/tmp MPLCONFIGDIR=/tmp/mpl \
    OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 IMAGING_AI_JOBS_DIR=/jobs \
    IMAGING_AI_RESEARCH_DEMO=false
# /jobs is owned by uid 10001, the API's user too, so the shared volume takes that owner.
USER 10001
ENTRYPOINT ["python", "-I", "/opt/imaging-ai/runner.py"]
