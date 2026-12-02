# Start from the official default Nginx image
FROM nginx:1.27-alpine


RUN sed -i '/^user /d' /etc/nginx/nginx.conf \
 && sed -i 's,^pid .*,pid /tmp/nginx.pid;,' /etc/nginx/nginx.conf \
 && chown -R nginx:nginx /var/cache/nginx \
 && rm /etc/nginx/conf.d/default.conf

COPY default.conf /etc/nginx/conf.d/default.conf

USER nginx

# Non-root cannot bind ports < 1024, so listen on 8080
EXPOSE 8080