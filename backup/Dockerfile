FROM alpine:3.20

RUN apk add --no-cache \
    bash \
    postgresql16-client \
    tzdata \
    coreutils \
    util-linux

ENV TZ=Europe/Zurich
ENV BACKUP_DIR=/backups

WORKDIR /backup

COPY backup.sh /usr/local/bin/backup.sh
COPY restore_test.sh /usr/local/bin/restore_test.sh

RUN chmod +x /usr/local/bin/backup.sh /usr/local/bin/restore_test.sh && \
    ln -s /usr/local/bin/backup.sh /backup/backup.sh && \
    ln -s /usr/local/bin/restore_test.sh /backup/restore_test.sh

ENTRYPOINT ["/usr/local/bin/backup.sh"]
