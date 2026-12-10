FROM node:22-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

ARG VITE_APP_VERSION=
ENV VITE_APP_VERSION=${VITE_APP_VERSION}
ARG VITE_UPDATE_CHECK_ENABLED=true
ENV VITE_UPDATE_CHECK_ENABLED=${VITE_UPDATE_CHECK_ENABLED}

RUN npm run build

FROM nginx:1.27-alpine

COPY --from=builder /app/dist /usr/share/nginx/html
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY docker-entrypoint.d/ /docker-entrypoint.d/

RUN sed -i 's/\r$//' /etc/nginx/templates/default.conf.template /docker-entrypoint.d/*.envsh \
    && chmod +x /docker-entrypoint.d/*.envsh

EXPOSE 8080
