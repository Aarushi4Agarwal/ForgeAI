"""Data-access layer: the only place that builds SQLAlchemy queries.

Services call repositories instead of writing queries inline, which keeps
business logic readable and the persistence details in one place.
"""
