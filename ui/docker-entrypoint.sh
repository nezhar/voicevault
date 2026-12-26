#!/bin/sh
set -e

# Default values
API_URL=${API_URL:-http://api:8000}
NGINX_RESOLVER=${NGINX_RESOLVER:-127.0.0.11}
NGINX_LISTEN=${NGINX_LISTEN:-80}
# Same setting and default (2 GB) as the API and the workers
MAX_UPLOAD_SIZE=${MAX_UPLOAD_SIZE:-2147483648}

case "$MAX_UPLOAD_SIZE" in
    '' | *[!0-9]*)
        echo "MAX_UPLOAD_SIZE must be a number of bytes, got '${MAX_UPLOAD_SIZE}'" >&2
        exit 1
        ;;
esac
# The request body is the file plus the multipart boundaries and form fields around
# it: 1 MiB of room, so the API, not nginx, answers a file just over the limit.
NGINX_MAX_BODY_SIZE=$((MAX_UPLOAD_SIZE + 1048576))

export API_URL
export NGINX_RESOLVER
export NGINX_LISTEN
export NGINX_MAX_BODY_SIZE

# Substitute environment variables in nginx config template
# Only substitute specific variables, leaving nginx variables ($uri, $host, etc.) intact
envsubst '${API_URL} ${NGINX_RESOLVER} ${NGINX_LISTEN} ${NGINX_MAX_BODY_SIZE}' < /etc/nginx/conf.d/default.conf.template > /etc/nginx/conf.d/default.conf

echo "Nginx configured with:"
echo "  NGINX_LISTEN: ${NGINX_LISTEN}"
echo "  API_URL: ${API_URL}"
echo "  NGINX_RESOLVER: ${NGINX_RESOLVER}"
echo "  client_max_body_size: ${NGINX_MAX_BODY_SIZE} (MAX_UPLOAD_SIZE ${MAX_UPLOAD_SIZE} + 1 MiB)"

# Execute the main command (nginx)
exec "$@"
