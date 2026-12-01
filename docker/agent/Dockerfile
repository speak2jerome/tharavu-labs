# The agent's sandbox: the harness LLMDyno selected, plus a data-analyst's Python stack and the `da` client.
#
#   docker build -f docker/agent/Dockerfile --build-arg BASE=llmdyno-harness-pi:1.4.0 -t tharavu-agent:pi .
#
# BASE is one of LLMDyno's harness images (llmdyno-harness-<id>:<version>), which already hold Python 3.12, Node,
# git, ripgrep, sqlite3, pandas, numpy, pyarrow, scikit-learn, scipy, matplotlib and the harness itself. The image
# is built with network access; the container it becomes has none.
ARG BASE=llmdyno-harness-pi:1.4.0
FROM ${BASE}
USER root

# LLMDyno's base sets PIP_NO_INDEX=1 so agents fail fast offline; lift it for this one build step only.
RUN env -u PIP_NO_INDEX pip install --no-cache-dir \
      duckdb seaborn statsmodels openpyxl xlrd python-pptx pypdf python-docx tabulate lxml \
 && pip freeze > /opt/pip-freeze.txt

# The client is one standard-library file. The copy baked in here is the fallback; at run time the project's
# da_client folder is mounted over /opt/da, so client changes need no rebuild.
COPY da_client/da.py /opt/da/da.py
RUN printf '#!/bin/sh\nexec python3 /opt/da/da.py "$@"\n' > /usr/local/bin/da && chmod +x /usr/local/bin/da

ENV PYTHONPATH=/opt/da \
    MPLBACKEND=Agg \
    DA_WORKSPACE=/workspace \
    DA_URL=http://tharavu-edge:8081 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Kolkata
LABEL org.tharavu.role=agent
WORKDIR /workspace
