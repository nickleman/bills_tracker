import multiprocessing

bind = "unix:/run/bills_tracker/gunicorn.sock"
workers = multiprocessing.cpu_count() * 2 + 1
worker_class = "uvicorn.workers.UvicornWorker"
timeout = 60
keepalive = 5
accesslog = "/var/log/bills_tracker/access.log"
errorlog = "/var/log/bills_tracker/error.log"
loglevel = "info"
