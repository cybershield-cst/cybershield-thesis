# Stage 1: build the static export (next.config.mjs: output "export" -> out/)
FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Same origin as the page: nginx proxies /api to the backend, so no CORS is needed
ARG NEXT_PUBLIC_API_URL=/api
ARG NEXT_PUBLIC_TURNSTILE_SITE_KEY
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_TURNSTILE_SITE_KEY=$NEXT_PUBLIC_TURNSTILE_SITE_KEY \
    NEXT_TELEMETRY_DISABLED=1
# The commit this image was built from (CI passes --build-arg GIT_SHA), served as
# /version.txt so the deploy gate can prove which build it scanned (deploy.yml)
ARG GIT_SHA=unknown
RUN npm run build && echo "$GIT_SHA" > out/version.txt

# Stage 2: nginx serves the files and proxies the API (frontend/nginx/)
FROM nginxinc/nginx-unprivileged:1.27-alpine

USER 0
RUN apk update && apk upgrade --no-cache \
    && apk del --no-cache curl \
    && rm -rf /var/cache/apk
USER 101

# default.conf is a template: the entrypoint puts the container's own DNS server
# (from /etc/resolv.conf) into its resolver line, so the API proxy works under both
# Docker and Podman (frontend/nginx/default.conf)
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
COPY nginx/default.conf /etc/nginx/templates/default.conf.template
COPY nginx/api_proxy.conf nginx/security_headers.conf /etc/nginx/snippets/
COPY --from=build /src/out /usr/share/nginx/html

ARG GIT_SHA=unknown
LABEL org.opencontainers.image.revision=$GIT_SHA

EXPOSE 8080
