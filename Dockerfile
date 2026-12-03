# Pulse in a container: the Rust engine plus the Python front end, serving a program's api
# functions. Build:  docker build -t pulse .
# Run:   docker run -p 8080:8080 -v $PWD/app:/app -e PULSE_STAFF=/app/staff.csv \
#            -e PULSE_AUDIT=/data/trail.jsonl -v pulse-data:/data pulse /app/main.pulse
# Settings come from the environment: PULSE_PORT, PULSE_WORKERS, PULSE_STAFF, PULSE_AUDIT,
# PULSE_AUDIT_KEY, PULSE_TLS_CERT, PULSE_TLS_KEY, PULSE_LOG (see docs/PRODUCTION.md).
FROM rust:1-slim AS engine
WORKDIR /src
COPY engine ./engine
RUN cd engine && cargo build --release

FROM python:3.12-slim
WORKDIR /opt/pulse
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY pulse ./pulse
COPY registry ./registry
COPY --from=engine /src/engine/target/release/pulse-engine ./engine/target/release/pulse-engine
RUN pip install --no-cache-dir . && useradd --system --create-home pulse && mkdir -p /data && chown pulse /data
USER pulse
ENV PULSE_HOST=0.0.0.0 PULSE_PORT=8080 PULSE_WORKERS=4 PULSE_LOG=json
EXPOSE 8080
HEALTHCHECK CMD python -c "import os,ssl,urllib.request as u; s='https' if os.environ.get('PULSE_TLS_CERT') else 'http'; u.urlopen(s+'://127.0.0.1:'+os.environ['PULSE_PORT']+'/health', timeout=3, context=ssl._create_unverified_context() if s=='https' else None)"
ENTRYPOINT ["pulse", "serve"]
