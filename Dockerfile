# One image with both servers. Only the web server can be reached from outside; the Python agent listens inside the container.
FROM node:22-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build && npm prune --omit=dev

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY . .
COPY --from=web /app/web ./web
# The app runs as a user who can write only to var/, where SQLite goes when DATABASE_URL is not set.
RUN useradd --no-create-home app && mkdir -p var && chown app var
# Read the photos of the specimens now, so that the demo opens them at once. sqlite:// is a database in memory, for this step only.
RUN DATABASE_URL=sqlite:// python -c "from agent import service; service.save_samples()"
USER app
ENV PORT=8080
CMD ["./start.sh"]
