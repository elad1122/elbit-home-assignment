# Start from the official default Nginx image
# nginx:1.30-alpine (current stable), pinned by digest for reproducible builds
FROM nginx:1.30-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3

# Modify the default image so it runs as non-root:
#  - drop the "user" directive (only valid when the master runs as root)
#  - move the pid file to /tmp (writable by the nginx user)
#  - replace the default site with our reverse-proxy config
RUN sed -i '/^user /d' /etc/nginx/nginx.conf \
 && sed -i 's,^pid .*,pid /tmp/nginx.pid;,' /etc/nginx/nginx.conf \
 && chown -R nginx:nginx /var/cache/nginx \
 && rm /etc/nginx/conf.d/default.conf

COPY default.conf /etc/nginx/conf.d/default.conf

USER nginx

# Non-root cannot bind ports < 1024, so listen on 8080
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/nginx-health || exit 1
