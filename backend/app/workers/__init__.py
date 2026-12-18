"""Background workers (Day 20).

The Celery application, its tasks, and the runner that executes one queued
agent-loop job. The API process imports nothing from here at module load time; it
only sends a job id to the queue.
"""
