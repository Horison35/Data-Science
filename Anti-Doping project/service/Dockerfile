FROM python:3.13-alpine@sha256:b47659d21a60135f52f162f9a9234784dcef99bdbaf6cd57c8486bfd0eddb29d
WORKDIR /app
COPY server.lock /wheels/
RUN pip install --no-cache-dir --require-hashes -r /wheels/server.lock
COPY service.py ./
COPY models/*.json ./models/
ENV PYTHONDONTWRITEBYTECODE=1 PLAN_MODE=demo
LABEL org.opencontainers.image.description="Three trained CatBoost models. API examples use synthetic data only."
USER 65534:65534
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2)"
CMD ["gunicorn","--no-control-socket","--preload","--bind","0.0.0.0:8000","--workers","1","--threads","4","--timeout","15","--worker-tmp-dir","/tmp","--limit-request-line","4096","service:application"]
