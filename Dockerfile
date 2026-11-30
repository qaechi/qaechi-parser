FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY qaechi ./qaechi
RUN pip install --no-cache-dir ".[parse,server,otel,kafka,postgres,mysql,mongodb]" && useradd --create-home qaechi
USER qaechi

EXPOSE 3100
# 0.0.0.0 is needed inside the container. Publish it on loopback only:
#   docker run -p 127.0.0.1:3100:3100 --env-file .env qaechi-parser
CMD ["uvicorn", "qaechi.parser.api:app", "--host", "0.0.0.0", "--port", "3100"]
