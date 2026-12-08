FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY --from=build /src/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/templates/default.conf.tpl
COPY --chmod=755 docker-entrypoint.sh /docker-entrypoint-app.sh
USER root
RUN rm -f /etc/nginx/conf.d/default.conf && chown -R 101:101 /usr/share/nginx/html /etc/nginx/conf.d
USER 101
EXPOSE 8080
ENTRYPOINT ["/docker-entrypoint-app.sh"]
