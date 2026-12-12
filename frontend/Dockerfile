# Frontend: build the React app with Node, then serve it with nginx.

# Stage 1: build the static files (dist/)
FROM node:26-alpine AS build
WORKDIR /app
# Install the exact versions from package-lock.json; cached as long as these two files do not change
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Stage 2: a small nginx image with only the built files (no Node, no node_modules)
FROM nginx:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
