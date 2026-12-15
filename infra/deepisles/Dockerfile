# shri-deepisles: DeepISLES's SEALS model (ischemic stroke lesions on MRI) on CPU, research use only
# (D137). Built from the repository root. The weights (1.25 GB) come from a local folder, given as a
# named build context, so a build doesn't download them again:
#   docker build -f infra/deepisles/Dockerfile --build-context weights=<folder> \
#     -t shri-health/deepisles:dev .
# Same pinned base and package versions as shri-imaging-ai. Packages come only from the hashed lock
# (wheels only, CPU-only torch); the D75 licence check and the tests run during the build. The
# source must equal the pinned content (fetch_source.py) and every weight file its SHA-256
# (weights.json). The published DeepISLES image is never used: it needs a GPU and carries software
# outside D75's list.
FROM python:3.13.17-slim-trixie@sha256:fe14fd57a4c0361110eaa0c284112b189750bcb43fb04bb5d1ee7b7744027ccf

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

COPY infra/deepisles/requirements.lock /tmp/requirements.lock
RUN pip install --require-hashes --no-deps --only-binary=:all: -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock

COPY .github/licences/check_python.py .github/licences/allowed.json /tmp/licences/
RUN python -I /tmp/licences/check_python.py && rm -r /tmp/licences

WORKDIR /opt/runner
COPY infra/deepisles/fetch_source.py ./
RUN python -I fetch_source.py /opt/deepisles && rm fetch_source.py && chmod -R a=rX /opt/deepisles

COPY infra/deepisles/run_case.py infra/deepisles/weights.json ./
COPY --from=weights nnUNet /opt/weights/nnUNet

# nnU-Net v1 wants its three folder names set; nothing is written there.
ENV DEEPISLES_WEIGHTS=/opt/weights DEEPISLES_SOURCE=/opt/deepisles/src/SEALS HOME=/tmp \
    MPLCONFIGDIR=/tmp/mpl OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 \
    nnUNet_raw_data_base=/tmp/nnunet nnUNet_preprocessed=/tmp/nnunet RESULTS_FOLDER=/tmp/nnunet

RUN chmod -R a=rX /opt/weights && python -I run_case.py --check-weights
COPY infra/deepisles/tests ./tests
RUN python -I -m unittest discover -s tests && rm -r tests \
    && useradd --system --uid 10002 --no-create-home --shell /usr/sbin/nologin deepisles

USER 10002
ENTRYPOINT ["python", "-I", "/opt/runner/run_case.py"]
