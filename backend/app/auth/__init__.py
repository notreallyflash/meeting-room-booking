"""Authentication.

Layout, and where a future sign-in method such as Microsoft Entra ID plugs in:

- sessions.py        Provider-independent. Issues, checks and revokes sessions
                     for an Employee, however that employee was identified.
- dependencies.py    Provider-independent. Resolves the current employee from
                     the session cookie; use CurrentEmployee to protect a route.
- password_login.py  One sign-in method: work email and password.
- passwords.py       Password hashing used by password_login and the seed script.

A new sign-in method only needs its own module that turns its proof of
identity into an Employee, then calls sessions.create_session.
"""
