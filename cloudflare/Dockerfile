FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SHINY_WEBSOCKET_CHECK_ORIGIN=warn

WORKDIR /app

RUN pip install --no-cache-dir "shiny==1.11.0" "pandas==3.1.2"

COPY app ./app
COPY src ./src
COPY fixtures ./fixtures
COPY pyproject.toml ./pyproject.toml

EXPOSE 8080

CMD ["shiny", "run", "app/app.py", "--host", "0.0.0.0", "--port", "8080"]
