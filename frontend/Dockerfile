FROM nginx:1.27-alpine

COPY dist /usr/share/nginx/html
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY docker-entrypoint.d/ /docker-entrypoint.d/

RUN sed -i 's/\r$//' /etc/nginx/templates/default.conf.template /docker-entrypoint.d/*.envsh \
    && chmod +x /docker-entrypoint.d/*.envsh

EXPOSE 8080
