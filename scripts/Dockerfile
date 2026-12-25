FROM public.ecr.aws/docker/library/python@sha256:aa5ab83cf9518ddccd2f1c3d793c87867c7e1981d6166ada95efdda67eef52f6
COPY --chown=65534:65534 deps/ /opt/libs/
ENV PYTHONPATH=/job/src:/job:/opt/libs HOME=/tmp TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 TZ=UTC
WORKDIR /job
USER 65534:65534
