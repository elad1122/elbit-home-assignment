# Start from the official default Nginx image
FROM nginx:1.27-alpine

# Replace the default site config with our reverse-proxy config
RUN rm /etc/nginx/conf.d/default.conf
COPY default.conf /etc/nginx/conf.d/default.conf

EXPOSE 80