FROM python:3.11-slim

# Give the dev compose's runtime user (user: DOCKER_UID:DOCKER_GID) a passwd
# entry. Without one, `id -un` fails inside the container, and tools that look
# up the login shell, such as lazydocker's exec (E), get nothing to run and exit.
ARG UID=1000
ARG GID=1000
RUN groupadd -g "$GID" app && useradd -u "$UID" -g "$GID" -m -s /bin/bash app

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
