FROM node:24-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.15-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-client git \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --no-create-home --home-dir /tmp app \
 && install -d -o app -g app -m 700 /data
WORKDIR /app
COPY backend backend
RUN pip install --no-cache-dir -c backend/constraints.txt -e backend
COPY playbooks playbooks
RUN LC_ALL=C.UTF-8 HOME=/tmp/galaxy ansible-galaxy collection install -r playbooks/requirements.yml \
      -p "$(python -c 'import site; print(site.getsitepackages()[0])')" \
 && rm -rf /tmp/galaxy
COPY LICENSE .
COPY --from=frontend /src/dist frontend/dist
USER app
ENV HOME=/tmp DATA_DIR=/data HOST=0.0.0.0 PORT=8080 LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/session', timeout=4)"]
ENTRYPOINT ["ronda"]
CMD ["serve"]
