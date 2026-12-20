"""care-api service layer: onboarding, care-plan capture, caregivers, consent,
and the ON-06 activation gate.

Every function here takes a plain SQLAlchemy ``Session`` and does not commit —
the caller (a FastAPI dependency in production, a test fixture in tests) owns
the transaction boundary. This is what makes the business rules testable
without a running server.
"""
