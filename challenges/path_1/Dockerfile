# Preserve the uploaded image before building this repair:
# docker tag path_1:latest path_1:before-permissions-fix
# docker build -t path_1:latest challenges/path_1
FROM path_1:before-permissions-fix

USER 0:0
RUN mkdir -p /app/reports && chown 10001:10001 /app/reports && chmod 750 /app/reports
USER 10001:10001
