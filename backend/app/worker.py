import redis
from rq import Queue, Worker
from app.config import settings

# Connect to your existing Redis
redis_conn = redis.from_url(settings.redis_url)

# Create queue
task_queue = Queue("saleslens", connection=redis_conn)

def get_queue():
    return task_queue