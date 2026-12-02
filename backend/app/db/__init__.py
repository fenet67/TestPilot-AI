"""Database layer: engine, session factory and the declarative base.

Only this package knows how persistence is configured. Services receive a session
factory and stay free of FastAPI and of connection details.
"""
