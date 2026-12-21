FROM node:26-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
# --ignore-scripts: nenhuma dependência executa código na instalação.
RUN npm ci --ignore-scripts
COPY . .
ARG VITE_SENSOR_LONLAT=
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.30-alpine

COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
