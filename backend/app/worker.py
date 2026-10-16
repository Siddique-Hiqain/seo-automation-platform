from celery import Celery

celery_app = Celery("seo", broker="redis://localhost:6379/0", backend="redis://localhost:6379/0")

@celery_app.task
def add(x, y):
    return x + y
