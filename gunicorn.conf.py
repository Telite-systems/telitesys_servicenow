"""Production web server settings. Override with the WEB_* variables."""

import os

bind = os.getenv("WEB_BIND", "0.0.0.0:8000")
workers = int(os.getenv("WEB_WORKERS", "3"))
threads = int(os.getenv("WEB_THREADS", "4"))
worker_class = "gthread"
worker_tmp_dir = "/dev/shm"
timeout = 60
graceful_timeout = 30
keepalive = 5
max_requests = 5000
max_requests_jitter = 500
accesslog = None  # the app writes one structured line per request, without query strings
errorlog = "-"
limit_request_line = 4094
control_socket_disable = True
